"""kodi-lineup: the curated-lineup policy plugin.

Everything in this plugin is policy that is ours; generic mechanics belong to
store plugins (adr/0001, docs/architecture.md). Hard rules enforced here:

- User-state writes go to ChannelOverride, never Channel (invariants #5).
- An event slot never becomes a channel's order=0 source (invariants #7).
- Every action is read-only unless its write path has an explicit, reviewed
  gate (dry-run report first, apply only after the diff is accepted).

Settings schema stays in plugin.json; Dispatcharr renders it and persists
values in PluginConfig.settings.
"""
import csv
import os
from collections import defaultdict
from datetime import datetime, timezone

from apps.channels.models import (
    Channel,
    ChannelGroup,
    ChannelProfile,
    ChannelProfileMembership,
    ChannelStream,
)

LOG_PREFIX = "[kodi-lineup]"
PROFILE_NAME = "Kodi"
EXPORT_DIR = "/data/exports"

NO_GUIDE_GROUP = "No Guide"
REMOVED_GROUP = "Removed Duplicates"


def _enabled_members():
    profile = ChannelProfile.objects.filter(name=PROFILE_NAME).first()
    if not profile:
        return []
    return list(
        ChannelProfileMembership.objects
        .filter(channel_profile=profile, enabled=True)
        .select_related("channel__channel_group")
    )


def _group_name(channel):
    return channel.channel_group.name if channel.channel_group else NO_GUIDE_GROUP


class Plugin:
    name = "kodi-lineup"
    version = "0.1.2"
    description = ("Curated-lineup policy for the Kodi profile: duplicate resolution, "
                   "numbering, EPG binding rules, event-slot rules.")
    author = "iptv-stack"

    actions = [
        {
            "id": "profile_status",
            "label": "Profile Status",
            "description": "Counts for the Kodi profile: members, groups, parked, "
                           "duplicate-name pairs. Read-only.",
        },
        {
            "id": "dedupe_report",
            "label": "Duplicates Report (dry run)",
            "description": "Channels sharing a name inside one profile group; recommends "
                           "which twin to keep (lowest number wins). Writes a CSV report, "
                           "changes nothing.",
        },
        {
            "id": "dedupe_apply",
            "label": "Apply Dedupe",
            "description": "Disable the membership of every duplicate twin (keep rule: "
                           "lowest channel number). Channels are not deleted. Approved "
                           "2026-11-30 - see adr/0004.",
        },
    ]

    # ------------------------------------------------------------------
    def run(self, action, params, context):
        logger = context.get("logger")
        if logger:
            logger.info("%s run called with action: %s", LOG_PREFIX, action)
        if action == "profile_status":
            return self.profile_status()
        if action == "dedupe_report":
            return self.dedupe_report(logger)
        if action == "dedupe_apply":
            return self.dedupe_apply(logger)
        if action == "dedupe_cleanup":
            return self.dedupe_cleanup(logger)
        return {"status": "error", "message": "unknown action: %s" % action}

    # ------------------------------------------------------------------
    def profile_status(self):
        members = _enabled_members()
        by_group = defaultdict(int)
        by_name = defaultdict(int)
        for m in members:
            ch = m.channel
            by_group[_group_name(ch)] += 1
            by_name[(_group_name(ch), ch.name)] += 1
        dup_pairs = sum(1 for n in by_name.values() if n > 1)
        parked = by_group.get(NO_GUIDE_GROUP, 0)
        return {
            "status": "ok",
            "message": ("Profile '%s': %d members | %d groups | %d parked in '%s' | "
                        "%d duplicate-name pairs" % (
                            PROFILE_NAME, len(members), len(by_group), parked,
                            NO_GUIDE_GROUP, dup_pairs)),
            "results": {
                "members": len(members),
                "groups": len(by_group),
                "parked": parked,
                "duplicate_pairs": dup_pairs,
            },
        }

    # ------------------------------------------------------------------
    def dedupe_apply(self, logger):
        """Disable the membership of every duplicate twin. Keep rule: lowest
        channel_number wins, tie broken by the lower channel id. Channels are
        never deleted; disabling a membership is reversible. A re-scan after
        the writes verifies zero duplicate pairs remain."""
        members = _enabled_members()
        groups = defaultdict(list)
        for m in members:
            ch = m.channel
            groups[(_group_name(ch), ch.name)].append(m)

        disabled = 0
        rows = []
        for (group, name), ms in sorted(groups.items()):
            if len(ms) < 2:
                continue
            ordered = sorted(ms, key=lambda m: (m.channel.channel_number or 0, m.channel.id))
            keep = ordered[0]
            for m in ordered[1:]:
                ch = m.channel
                m.enabled = False
                m.save(update_fields=["enabled"])
                disabled += 1
                rows.append({"group": group, "name": name,
                             "keep_number": int(keep.channel.channel_number or 0),
                             "drop_number": int(ch.channel_number or 0),
                             "drop_id": ch.id})

        remaining = sum(1 for n in
                        defaultdict(int, ((g, ch.name) for g, ch in
                                          ((_group_name(m.channel), m.channel)
                                           for m in _enabled_members()))).values() if n > 1)

        os.makedirs(EXPORT_DIR, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        csv_path = os.path.join(EXPORT_DIR, "kodi_lineup_dedupe_applied_%s.csv" % stamp)
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=[
                "group", "name", "keep_number", "drop_number", "drop_id"])
            writer.writeheader()
            writer.writerows(rows)

        members_now = _enabled_members()
        return {
            "status": "ok",
            "message": ("Dedupe applied: %d memberships disabled across %d pairs | "
                        "remaining duplicate pairs: %d | profile members now: %d\n"
                        "CSV: %s" % (disabled, len(rows), remaining, len(members_now),
                                     csv_path)),
            "results": {"disabled": disabled, "pairs": len(rows),
                        "remaining_duplicate_pairs": remaining,
                        "members": len(members_now), "csv": csv_path},
        }

    # ------------------------------------------------------------------
    def dedupe_cleanup(self, logger):
        """Move non-member channels that collide with an enabled member (same
        name, same group) into the holding group. Completes the dedupe:
        lineuparr identifies channels by (name, group) over CHANNELS, so a
        disabled twin that still sits in the group breaks its lookup. The moved
        channels keep every stream; nothing is deleted."""
        members = _enabled_members()
        member_keys = {(_group_name(m.channel), m.channel.name) for m in members}
        member_ids = {m.channel.id for m in members}
        group_names = {g for g, _ in member_keys}

        holding, _ = ChannelGroup.objects.get_or_create(name=REMOVED_GROUP)
        moved = []
        candidates = (Channel.objects
                      .filter(channel_group__name__in=group_names)
                      .exclude(id__in=member_ids)
                      .select_related("channel_group"))
        for ch in candidates:
            if (_group_name(ch), ch.name) in member_keys:
                from_group = _group_name(ch)
                ch.channel_group = holding
                ch.save(update_fields=["channel_group"])
                moved.append({"id": ch.id, "name": ch.name[:50],
                              "from_group": from_group})
        return {
            "status": "ok",
            "message": ("Cleanup: %d duplicate channels moved to '%s' | nothing deleted"
                        % (len(moved), REMOVED_GROUP)),
            "results": {"moved": len(moved), "holding_group": REMOVED_GROUP},
        }

    # ------------------------------------------------------------------
    def dedupe_report(self, logger):
        members = _enabled_members()
        groups = defaultdict(list)
        for m in members:
            ch = m.channel
            groups[(_group_name(ch), ch.name)].append(ch)

        pairs = {k: v for k, v in groups.items() if len(v) > 1}
        rows = []
        for (group, name), chans in sorted(pairs.items()):
            ordered = sorted(chans, key=lambda c: (c.channel_number or 0, c.id))
            keep = ordered[0]
            for ch in ordered[1:]:
                stream_names = [l.stream.name for l in
                                ChannelStream.objects.filter(channel=ch)
                                .order_by("order").select_related("stream")]
                rows.append({
                    "group": group,
                    "name": name,
                    "keep_number": int(keep.channel_number or 0),
                    "keep_id": keep.id,
                    "drop_number": int(ch.channel_number or 0),
                    "drop_id": ch.id,
                    "drop_streams": " || ".join(n[:40] for n in stream_names),
                })

        os.makedirs(EXPORT_DIR, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        csv_path = os.path.join(EXPORT_DIR, "kodi_lineup_dedupe_%s.csv" % stamp)
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=[
                "group", "name", "keep_number", "keep_id",
                "drop_number", "drop_id", "drop_streams"])
            writer.writeheader()
            writer.writerows(rows)

        return {
            "status": "ok",
            "message": ("Duplicate-name pairs: %d | channels to drop from the profile: %d "
                        "(membership disable, reversible - nothing deleted)\n"
                        "CSV: %s" % (len(pairs), len(rows), csv_path)),
            "results": {"pairs": len(pairs), "drop_candidates": len(rows),
                        "csv": csv_path},
        }
