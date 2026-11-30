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
import json
import os
from collections import defaultdict
from datetime import datetime, timezone

import yaml
from celery import shared_task

from apps.channels.models import (
    Channel,
    ChannelGroup,
    ChannelOverride,
    ChannelProfile,
    ChannelProfileMembership,
    ChannelStream,
)

from . import epg_policy as epg_policy
from . import names as names_mod
from . import policy as policy_mod

LOG_PREFIX = "[kodi-lineup]"
PROFILE_NAME = "Kodi"
EXPORT_DIR = "/data/exports"

NO_GUIDE_GROUP = "No Guide"
REMOVED_GROUP = "Removed Duplicates"

EVENT_WIRE_TASK_NAME = "kodi_lineup_event_wire"
EVENT_WIRE_TASK_PATH = "_dispatcharr_plugin_kodi_lineup.plugin.kodi_lineup_event_wire"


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


def _load_plugin_settings():
    """Settings straight from the DB so a Beat run always uses current values."""
    from apps.plugins.models import PluginConfig
    try:
        return PluginConfig.objects.get(key="kodi-lineup").settings or {}
    except Exception:
        return {}


def event_wire_sync_schedule(settings):
    """Arm/disarm the Beat row from settings. Opt-in: creates the row only when
    event_wire_schedule_enabled is True; otherwise removes it. Never called at
    import/ready time."""
    from core.scheduling import create_or_update_periodic_task, delete_periodic_task
    if (settings.get("event_wire_schedule_enabled") is True):
        create_or_update_periodic_task(
            EVENT_WIRE_TASK_NAME, EVENT_WIRE_TASK_PATH,
            interval_hours=int(settings.get("event_wire_interval_hours", 12) or 12),
            enabled=True)
    else:
        delete_periodic_task(EVENT_WIRE_TASK_NAME)


@shared_task
def kodi_lineup_event_wire():
    """Celery entry point for the daily slot relabel (PREFORK queue - a real
    process, so ORM writes cannot wedge a uWSGI worker)."""
    from django.db import close_old_connections
    try:
        close_old_connections()
        plugin = Plugin()
        return plugin.event_wire_apply(None)
    except Exception as exc:
        print("%s kodi_lineup_event_wire failed: %s" % (LOG_PREFIX, exc), flush=True)
        raise



class Plugin:
    name = "kodi-lineup"
    version = "0.1.8"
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
        {
            "id": "update_schedule",
            "label": "Save Schedule",
            "description": "Arm/disarm the daily event-slot relabel from settings.",
        },
        {
            "id": "dedupe_cleanup",
            "label": "Cleanup Removed Twins",
            "description": "Move channels that duplicate an enabled member (same name, "
                           "same group) but are not profile members into the Removed "
                           "Duplicates group.",
        },
        {
            "id": "lineup_preview",
            "label": "Lineup Preview (dry run)",
            "description": "Resolve lineup.yml's picks and event slots against the live "
                           "catalog via the scoring policy, and diff the result against "
                           "the profile's current occupants. Read-only.",
        },
        {
            "id": "lineup_generate",
            "label": "Generate Lineup JSON",
            "description": "Write US_Kodi_lineup.json from the resolved policy: curated "
                           "slots from the rules, remaining members as-is. Refuses on "
                           "duplicate names. Read-only on Dispatcharr except the JSON file.",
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
        if action == "lineup_preview":
            return self.lineup_preview(logger)
        if action == "update_schedule":
            return self.update_schedule()
        if action == "event_wire_report":
            return self.event_wire_report(logger)
        if action == "event_wire_apply":
            return self.event_wire_apply(logger)
        if action == "epg_rebind_apply":
            return self.epg_rebind_apply(logger)
        if action == "epg_rebind_report":
            return self.epg_rebind_report(logger)
        if action == "lineup_generate":
            return self.lineup_generate(logger)
        return {"status": "error", "message": "unknown action: %s" % action}

    # ------------------------------------------------------------------
    def update_schedule(self):
        """Arm/disarm the daily event-slot relabel from the stored settings."""
        from core.scheduling import create_or_update_periodic_task, delete_periodic_task
        settings = _load_plugin_settings()
        if settings.get("event_wire_schedule_enabled") is True:
            create_or_update_periodic_task(
                EVENT_WIRE_TASK_NAME, EVENT_WIRE_TASK_PATH,
                interval_hours=int(settings.get("event_wire_interval_hours", 12) or 12),
                enabled=True)
            msg = "armed: event_wire_apply every %s h" % settings.get(
                "event_wire_interval_hours", 12)
        else:
            delete_periodic_task(EVENT_WIRE_TASK_NAME)
            msg = "disarmed"
        return {"status": "ok", "message": "Schedule %s" % msg}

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
    def lineup_preview(self, logger):
        """Resolve lineup.yml against the live catalog and diff it against the
        profile's current occupants. Read-only; the Phase 4 gate report.

        Picks resolve through policy.pick_best (the scoring that
        build-kodi-profile.py converged on); event slots resolve by their
        curated name, falling back to the provider slot name. The bulk imports
        are not re-derived here: their channels are adopted from the profile
        (the builder's idempotent path) and the duplicate policy owns their
        health.
        """
        yml_path = os.path.join(os.path.dirname(__file__), "lineup.yml")
        with open(yml_path, encoding="utf-8") as fh:
            lineup = yaml.safe_load(fh)

        pool = [c.name for c in
                Channel.objects.filter(hidden_from_output=False).only("name")]
        by_number = {}
        for m in _enabled_members():
            num = int(m.channel.channel_number or 0)
            by_number[num] = m.channel

        ok, drift, missing = 0, [], []
        used_ids = set()
        for pick in lineup["picks"]:
            number = int(pick["number"])
            best = policy_mod.pick_best(pool, pick.get("aliases") or [],
                                        pick.get("prefer") or [],
                                        pick.get("exclude_extra") or ())
            current = by_number.get(number)
            if best is None:
                missing.append({"number": number, "group": pick["group"],
                                "aliases": pick.get("aliases")})
                continue
            resolved = Channel.objects.filter(name=best).first()
            if resolved is None:
                missing.append({"number": number, "group": pick["group"],
                                "resolved_name": best})
                continue
            if resolved.id in used_ids:
                missing.append({"number": number, "group": pick["group"],
                                "resolved_name": best, "reason": "duplicate-pick"})
                continue
            used_ids.add(resolved.id)
            if current is not None and current.id == resolved.id:
                ok += 1
            else:
                drift.append({"number": number, "group": pick["group"],
                              "current": (current.name[:44] if current else "(empty)"),
                              "resolved": best[:44]})

        for ev in lineup["events"]:
            number = int(ev["number"])
            resolved = (Channel.objects.filter(name=ev["name"],
                                               hidden_from_output=False).first()
                        or Channel.objects.filter(name=ev["provider"],
                                                  hidden_from_output=False).first())
            current = by_number.get(number)
            if resolved is None:
                missing.append({"number": number, "group": ev["group"],
                                "provider": ev["provider"]})
                continue
            if current is not None and current.id == resolved.id:
                ok += 1
            else:
                drift.append({"number": number, "group": ev["group"],
                              "current": (current.name[:44] if current else "(empty)"),
                              "resolved": resolved.name[:44]})

        return {
            "status": "ok",
            "message": ("Lineup preview: %d slots reproduced, %d drifted, %d unresolved "
                        "of %d curated slots\n%s" % (
                            ok, len(drift), len(missing),
                            len(lineup["picks"]) + len(lineup["events"]),
                            "\n".join("%s #%s: %s -> %s" % (d["group"], d["number"],
                                                            d["current"], d["resolved"])
                                      for d in drift[:20]) or "no drift")),
            "results": {"ok": ok, "drift": len(drift), "missing": len(missing),
                        "drift_rows": drift[:40], "missing_rows": missing[:40]},
        }

    # ------------------------------------------------------------------
    def lineup_generate(self, logger):
        """Write US_Kodi_lineup.json from the resolved policy.

        The curated slots (picks + events) come from the rules' resolution;
        every other enabled member (bulk imports, parked channels) is carried
        as-is. Refuses to write when the result contains a duplicate (group,
        name) pair - the tripwire that guards name-keyed tooling (adr/0004).
        """
        yml_path = os.path.join(os.path.dirname(__file__), "lineup.yml")
        with open(yml_path, encoding="utf-8") as fh:
            lineup = yaml.safe_load(fh)

        pool = [c.name for c in
                Channel.objects.filter(hidden_from_output=False).only("name")]
        by_number = {}
        for m in _enabled_members():
            by_number[int(m.channel.channel_number or 0)] = m.channel

        entries_by_group = defaultdict(list)
        used_ids = set()
        drift, missing = [], []

        for pick in lineup["picks"]:
            number = int(pick["number"])
            best = policy_mod.pick_best(pool, pick.get("aliases") or [],
                                        pick.get("prefer") or [],
                                        pick.get("exclude_extra") or ())
            if best is None:
                missing.append({"number": number, "group": pick["group"]})
                continue
            resolved = Channel.objects.filter(name=best).first()
            if resolved is None or resolved.id in used_ids:
                missing.append({"number": number, "group": pick["group"],
                                "resolved_name": best})
                continue
            used_ids.add(resolved.id)
            current = by_number.get(number)
            if current is None or current.id != resolved.id:
                drift.append({"number": number, "group": pick["group"],
                              "resolved": best[:44]})
            entries_by_group[pick["group"]].append({"name": best, "number": number})

        for ev in lineup["events"]:
            number = int(ev["number"])
            resolved = (Channel.objects.filter(name=ev["name"],
                                               hidden_from_output=False).first()
                        or Channel.objects.filter(name=ev["provider"],
                                                  hidden_from_output=False).first())
            if resolved is None or resolved.id in used_ids:
                missing.append({"number": number, "group": ev["group"],
                                "provider": ev["provider"]})
                continue
            used_ids.add(resolved.id)
            current = by_number.get(number)
            if current is None or current.id != resolved.id:
                drift.append({"number": number, "group": ev["group"],
                              "resolved": resolved.name[:44]})
            entries_by_group[ev["group"]].append({"name": resolved.name,
                                                  "number": number})

        for m in _enabled_members():
            ch = m.channel
            if ch.id in used_ids:
                continue
            entries_by_group[_group_name(ch)].append(
                {"name": ch.name, "number": int(ch.channel_number or 0)})

        dupes = set()
        for group, es in entries_by_group.items():
            seen = set()
            for e in es:
                if e["name"] in seen:
                    dupes.add((group, e["name"]))
                seen.add(e["name"])
        if dupes:
            return {"status": "error",
                    "message": ("REFUSED: the generated lineup contains %d duplicate "
                                "(group, name) pairs - resolve them first (adr/0004)"
                                % len(dupes))}

        for entries in entries_by_group.values():
            entries.sort(key=lambda e: (e["number"], e["name"]))

        payload = {"package": "Kodi curated", "categories": entries_by_group}
        out_path = os.path.join(os.path.dirname(__file__), "US_Kodi_lineup.json")
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)

        total = sum(len(v) for v in entries_by_group.values())
        return {
            "status": "ok",
            "message": ("Generated %s: %d entries across %d groups | policy drift vs "
                        "profile: %d slots, %d unresolved" % (
                            out_path, total, len(entries_by_group),
                            len(drift), len(missing))),
            "results": {"entries": total, "groups": len(entries_by_group),
                        "drift": len(drift), "missing": len(missing),
                        "path": out_path},
        }

    # ------------------------------------------------------------------
    def event_wire_report(self, logger):
        """Dry-run port of scripts/label-event-slots.py: walk the profile's
        event slots, read the provider fixture name off each primary stream,
        and report the ChannelOverride.name each slot should carry.
        Read-only; CSV in /data/exports."""
        members = _enabled_members()
        slot_found, labelled, empty, pending = 0, 0, 0, []
        for m in members:
            ch = m.channel
            link = (ChannelStream.objects.filter(channel=ch).order_by("order")
                    .select_related("stream").first())
            if not link:
                continue
            parsed = names_mod.slot_label(link.stream.name)
            if parsed is None:
                continue
            slot_found += 1
            league, label = parsed
            labelled += 1 if label else 0
            empty += 0 if label else 1
            want = names_mod.slot_override_name(league, label, ch.name)
            try:
                override_name = ch.override.name
            except ch.override.DoesNotExist:
                override_name = None
            current = override_name or ch.name
            if current != want:
                pending.append({"number": int(ch.channel_number or 0),
                                "name": ch.name[:44], "current": current[:44],
                                "want": want[:44], "channel_id": ch.id})

        os.makedirs(EXPORT_DIR, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        csv_path = os.path.join(EXPORT_DIR, "kodi_lineup_event_wire_%s.csv" % stamp)
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=[
                "number", "name", "current", "want", "channel_id"])
            writer.writeheader()
            writer.writerows(pending)

        return {
            "status": "ok",
            "message": ("Event wire report: %d slot channels (%d labelled, %d empty) | "
                        "pending changes: %d\nCSV: %s" % (
                            slot_found, labelled, empty, len(pending), csv_path)),
            "results": {"slot_channels": slot_found, "labelled": labelled,
                        "empty": empty, "pending": len(pending), "csv": csv_path},
        }

    # ------------------------------------------------------------------
    def event_wire_apply(self, logger):
        """Write the pending slot names to ChannelOverride.name; empty slots
        get their override name cleared so they fall back to the curated
        generic name. A channel with no override and no event needs no write."""
        members = _enabled_members()
        written, cleared = 0, 0
        for m in members:
            ch = m.channel
            link = (ChannelStream.objects.filter(channel=ch).order_by("order")
                    .select_related("stream").first())
            if not link:
                continue
            parsed = names_mod.slot_label(link.stream.name)
            if parsed is None:
                continue
            league, label = parsed
            want = names_mod.slot_override_name(league, label, ch.name)
            override, _c = ChannelOverride.objects.get_or_create(channel=ch)
            if label:
                if override.name != want:
                    override.name = want
                    override.save(update_fields=["name"])
                    written += 1
            elif override.name:
                override.name = None
                override.save(update_fields=["name"])
                cleared += 1
        return {
            "status": "ok",
            "message": ("Event wire applied: %d slots labelled, %d stale labels "
                        "cleared (ChannelOverride.name - durable across syncs)"
                        % (written, cleared)),
            "results": {"written": written, "cleared": cleared},
        }

    # ------------------------------------------------------------------
    def epg_rebind_apply(self, logger):
        """Apply the rebind plan: ChannelOverride rows for every planned rebind
        and every wrong-region unbind (pointed at the durable NO GUIDE dummy).
        Creates the NO GUIDE source/entry once if missing, exactly as the
        script does. Re-running the report afterwards must show zero planned."""
        from apps.epg.models import EPGData, EPGSource

        locals_src = EPGSource.objects.filter(name="EPGSHARE-US-LOCALS").first()
        noguid_src = EPGSource.objects.filter(name="NO GUIDE").first()
        noguid_epg = (EPGData.objects.filter(epg_source=noguid_src).first()
                      if noguid_src else None)
        noguid_tvg = str(getattr(noguid_epg, "tvg_id", "") or "")

        index = defaultdict(dict)
        call_index = {}
        for epg in EPGData.objects.all().only("tvg_id", "epg_source"):
            tvg = epg.tvg_id
            if not tvg:
                continue
            country = tvg.rsplit(".", 1)[-1].lower()
            key = epg_policy.norm(tvg)
            if epg_policy.better_candidate(tvg, index[key].get(country)):
                index[key][country] = tvg
            if locals_src and epg.epg_source_id == locals_src.id:
                call = epg_policy.call_from_tvg(tvg)
                if call:
                    cur = call_index.get(call)
                    if cur is None or ("-dt." in tvg.lower()
                                       and "-dt." not in cur.lower()):
                        call_index[call] = tvg

        channels = (Channel.objects.filter(hidden_from_output=False)
                    .select_related("channel_group", "override__epg_data"))
        planned, unbinds = [], []
        for ch in channels.iterator():
            current = ch.effective_epg_data_obj
            cur_tvg = str(getattr(current, "tvg_id", "") or "")
            verdict = epg_policy.plan_for_channel(
                ch.name, _group_name(ch), cur_tvg, noguid_tvg, index, call_index)
            if verdict[0] == "rebind":
                planned.append((ch, verdict[1]))
            elif verdict[0] == "unbind":
                unbinds.append(ch)

        if noguid_src is None:
            noguid_src = EPGSource.objects.create(
                name="NO GUIDE", source_type="dummy", is_active=False)
        if noguid_epg is None:
            noguid_epg = EPGData.objects.create(
                epg_source=noguid_src, tvg_id="no-guide", name="No guide data")

        cache, updated, cleared = {}, 0, 0
        for ch, target in planned:
            if target not in cache:
                cache[target] = EPGData.objects.filter(tvg_id=target).first()
            epg = cache[target]
            if epg is None:
                continue
            ChannelOverride.objects.update_or_create(
                channel=ch, defaults={"epg_data": epg})
            updated += 1
        for ch in unbinds:
            ChannelOverride.objects.update_or_create(
                channel=ch, defaults={"epg_data": noguid_epg})
            cleared += 1

        return {
            "status": "ok",
            "message": ("EPG rebind applied: %d channels remapped, %d wrong-region "
                        "bindings blanked (via ChannelOverride - durable across syncs)"
                        % (updated, cleared)),
            "results": {"remapped": updated, "blanked": cleared},
        }

    # ------------------------------------------------------------------
    def epg_rebind_report(self, logger):
        """Dry-run port of scripts/remap-epg.py: index the EPG entries, walk
        every visible channel through epg_policy.plan_for_channel, and report
        the rebinds/unbinds it would make. Read-only; CSV in /data/exports."""
        from apps.epg.models import EPGData, EPGSource

        locals_src = EPGSource.objects.filter(name="EPGSHARE-US-LOCALS").first()
        nat_src = EPGSource.objects.filter(name="EPGSHARE-US2").first()
        noguid_src = EPGSource.objects.filter(name="NO GUIDE").first()
        noguid_epg = (EPGData.objects.filter(epg_source=noguid_src).first()
                      if noguid_src else None)
        noguid_tvg = str(getattr(noguid_epg, "tvg_id", "") or "")

        index = defaultdict(dict)
        call_index = {}
        for epg in EPGData.objects.all().only("tvg_id", "epg_source"):
            tvg = epg.tvg_id
            if not tvg:
                continue
            country = tvg.rsplit(".", 1)[-1].lower()
            key = epg_policy.norm(tvg)
            if epg_policy.better_candidate(tvg, index[key].get(country)):
                index[key][country] = tvg
            if locals_src and epg.epg_source_id == locals_src.id:
                call = epg_policy.call_from_tvg(tvg)
                if call:
                    cur = call_index.get(call)
                    if cur is None or ("-dt." in tvg.lower()
                                       and "-dt." not in cur.lower()):
                        call_index[call] = tvg

        channels = (Channel.objects.filter(hidden_from_output=False)
                    .select_related("channel_group", "override__epg_data"))
        stats = defaultdict(int)
        planned, unbinds = [], []
        for ch in channels.iterator():
            current = ch.effective_epg_data_obj
            cur_tvg = str(getattr(current, "tvg_id", "") or "")
            verdict = epg_policy.plan_for_channel(
                ch.name, _group_name(ch), cur_tvg, noguid_tvg, index, call_index)
            kind = verdict[0]
            if kind == "keep":
                stats["already_correct" if verdict[1] != "already_blank"
                      else "already_blank"] += 1
            elif kind == "rebind":
                _, target, method = verdict
                stats["planned_%s" % method] += 1
                planned.append({"channel_id": ch.id, "name": ch.name[:44],
                                "number": int(ch.channel_number or 0),
                                "group": _group_name(ch)[:30],
                                "current": cur_tvg[:28], "target": target[:28],
                                "method": method})
            elif kind == "unbind":
                stats["unbind"] += 1
                unbinds.append({"channel_id": ch.id, "name": ch.name[:44],
                                "number": int(ch.channel_number or 0),
                                "current": cur_tvg[:28]})
            else:
                stats["left_alone"] += 1

        os.makedirs(EXPORT_DIR, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        csv_path = os.path.join(EXPORT_DIR, "kodi_lineup_epg_rebind_%s.csv" % stamp)
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=[
                "channel_id", "name", "number", "group", "current", "target", "method"])
            writer.writeheader()
            for row in planned:
                writer.writerow(dict(row, method=row["method"]))
            for row in unbinds:
                writer.writerow({"channel_id": row["channel_id"],
                                 "name": row["name"], "number": row["number"],
                                 "group": "", "current": row["current"],
                                 "target": "(unbind)", "method": "wrong-region"})

        return {
            "status": "ok",
            "message": ("EPG rebind report: %d planned rebinds, %d wrong-region unbinds "
                        "| indexed keys: %d, call-sign entries: %d\n"
                        "rebinds by method: %s\nCSV: %s" % (
                            len(planned), len(unbinds), len(index), len(call_index),
                            {k: v for k, v in sorted(stats.items())
                             if k.startswith("planned_")},
                            csv_path)),
            "results": {"planned": len(planned), "unbinds": len(unbinds),
                        "stats": dict(stats), "csv": csv_path},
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
