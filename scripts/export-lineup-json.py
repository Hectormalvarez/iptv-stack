"""Export the curated 'Kodi' profile as a lineuparr lineup JSON file.

Reads the live profile (name, number, group per enabled member) and writes
US_Kodi_lineup.json into the lineuparr plugin directory - the declarative
baseline that lineuparr's dry-run preview diffs against.

Read-only on Dispatcharr: no ORM writes. The only artifact is the JSON file
(next to the deployed plugin, which is where lineuparr's _load_lineup insists
on reading it from).

Run:
    docker cp scripts/export-lineup-json.py dispatcharr:/tmp/export-lineup-json.py
    docker exec dispatcharr python manage.py shell -c 'exec(open("/tmp/export-lineup-json.py").read())'
"""
import glob
import json
import os
import re

from apps.channels.models import ChannelProfile, ChannelProfileMembership

PROFILE = "Kodi"

plugin_dirs = [d for d in glob.glob("/data/plugins/lineuparr")
               + glob.glob("/app/data/plugins/lineuparr") if os.path.isdir(d)]
if not plugin_dirs:
    raise SystemExit("lineuparr plugin directory not found in the container")
out_path = os.path.join(plugin_dirs[0], "US_Kodi_lineup.json")

profile = ChannelProfile.objects.filter(name=PROFILE).first()
if not profile:
    raise SystemExit("no 'Kodi' profile")

members = (ChannelProfileMembership.objects
           .filter(channel_profile=profile, enabled=True)
           .select_related("channel__channel_group"))

categories = {}
cc_style = []
for m in members:
    ch = m.channel
    group = ch.channel_group.name if ch.channel_group else "No Guide"
    number = int(ch.channel_number) if ch.channel_number else 0
    categories.setdefault(group, []).append({"name": ch.name, "number": number})
    if re.match(r"^[A-Za-z]{2}_", ch.name or ""):
        cc_style.append(ch.name)

# lineuparr identifies channels by (name, group): duplicate names inside one
# group are ambiguous to it, and a non-dry sync would renumber the wrong twin
# of a pair. The export keeps only the first member of each (group, name) pair;
# the dropped twins are a profile data-quality defect recorded in plan.md.
dupes = 0
for group in list(categories):
    seen_names = set()
    kept = []
    for e in sorted(categories[group], key=lambda e: (e["number"], e["name"])):
        if e["name"] in seen_names:
            dupes += 1
            continue
        seen_names.add(e["name"])
        kept.append(e)
    categories[group] = kept

for entries in categories.values():
    entries.sort(key=lambda e: (e["number"], e["name"]))

payload = {"package": "Kodi curated", "categories": categories}
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(payload, fh, ensure_ascii=False, indent=1)

total = sum(len(v) for v in categories.values())
print("EXPORTED:", out_path)
print("categories:", len(categories), "| channels:", total, "| duplicate-name entries dropped:", dupes)
for group in sorted(categories):
    nums = [e["number"] for e in categories[group]]
    print("  %s: %d channels (%d..%d)" % (group, len(nums), min(nums), max(nums)))
if cc_style:
    print("WARNING: %d names match the CC_ underscore style and will be rewritten by" % len(cc_style))
    print("lineuparr's loader (empty-diff gate fails for them):")
    for n in cc_style[:10]:
        print("  " + n)
else:
    print("no CC_ underscore names - loader will not rewrite any entry")
