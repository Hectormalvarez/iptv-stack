# Rewrite plan

**Status:** Phases 0-5 complete (2026-11-30). Phase 4's remaining tail: write-mode enablement
for lineuparr (already proven once), then `epg_rebind`/`event_slot_wire` write-mode if ever
needed again. The full contract lives in [scope.md](scope.md).
| Phase | Goal | Exit criteria |
|---|---|---|
| **0** | Freeze the legacy tree | tag `legacy/pre-rewrite-2026-11-07`, branch `legacy/scripts-pre-rewrite`, both pushed, tarball off-repo — **done 2026-11-07** |
| **1** | Documentation first | this doc set + ADRs exist and are reviewed — **done 2026-11-07** |
| **2** | Strip | dead scripts, cron entries and the unconfigured service are gone; `verify-stack.sh` is still green apart from the known EPG gap; the box still plays a channel |
| **3** | Adopt store plugins | each candidate reproduces the script it replaces on the parity baseline, one commit per plugin |
| **4** | Build the `kodi-lineup` plugin | a preview action on the live line-up produces an **empty diff** — proof the declarative file reproduces today's 1,680-channel profile |
| **5** | Retire the legacy layer | `memory-bank/` + `docs/reference.md` deleted, README rewritten, crontab free of policy |

## Phase 2 — strip

**Done 2026-11-29** (`2ba018f`): the dead scripts — `configure-event-epg.py`, `add-wnba-events.py`,
`pick-xtream-categories.py`, `write-xtream-library-config.sh`, the three `watch-*.sh`,
`cec-vizio-bringup.sh`, `install-arctic-fuse3.sh`, `doexec.js`, `scripts/__pycache__/` — plus the
`watchstate` service and the `media-net` network.

**Done 2026-11-29** (`7c36ebc` + host crontab): the 04:15 backup entry is gone from the crontab
**together with** `verify-stack.sh:108-110`, as ADR-0002 requires.

**Verified fixed, no action (2026-11-29):** the two dead EPG bindings self-healed under the
Monday `remap-epg.py` cron. `#2086 US: ESPN USA HD` → STRONG8K's `US: ESPN USA HD` (21 upcoming,
next `Live: SportsCenter`); `#4628 NCAAF 03: ESPNU` → `ChannelOverride` to EPGSHARE-US2's
`ESPNU HD` (25 upcoming); both channels confirmed in the Kodi profile. The heal ran on a crontab
entry Phase 3 deletes — the lesson stands: recurrence moves into plugins with their own triggers.

**Key-based ssh to the box — done 2026-11-29.** One `ssh-copy-id` with an out-of-band password
(the password is recorded nowhere in the repo). Proof: `ssh -o BatchMode=yes root@k5320.lan
hostname` → `k5320`, and `/storage/.kodi/userdata/Database/Epg16.db` confirmed on the box.
Invariant #14 is updated accordingly. Consequences: the gate below runs with the client checks
enabled, and Phase 5 gains a non-interactive `deploy.sh` push.

**Done 2026-11-29** (`736f3c6`, image rebuilt, container restarted): `entrypoint.sh` deletes the
two host-only MCP servers (`context7`, `chrome-devtools`) from the container's config on every
boot; live `mcpServers` → `[]`, and `docker logs cline-telegram | grep 'connected as'` still
shows the pinned model.

**Phase 2 gate — passed 2026-11-29:**

- `KODI_HOST=root@k5320.lan ./scripts/verify-stack.sh` → only the known coverage `FAIL`
  (92 %: 61 of 784 blank — better than the 90 % baseline; profile 1,680 / 896 parked at parity).
- `Player.Open` on `US: ESPN HD` (channelid 1595) → `OK`, then `Player.GetProperties` →
  `{"live": true, "speed": 1}`.
- `PVR.GetChannelGroups` shows **24 groups** on the box — parity with the baseline.

## Phase 3 — adopt, one at a time

Order chosen so each step is independently verifiable:

1. `epg-janitor` — covers `remap-epg.py`. Watch for: it must not unbind legitimate
   call-sign bindings, and must not undo the `NO GUIDE` parking.
2. `stream-mapparr` — covers `add-backup-streams.py`. Hard rule: **475 channels keep ≥2 sources**.
3. `underfed` — covers `apply-stream-quality.py`. Hard rule: an **event slot never becomes
   `order=0`**.
4. `event-channel-managarr` — covers the manual event-slot wiring.
5. `iptv-checker` — covers `audit-stream-quality.py`.
6. `lineuparr` — covers the group/number mechanics of `build-kodi-profile.py`.

**Step 2 — `stream-mapparr` adopted 2026-11-30 (recurrence owner):**

- Installed `1.26.3221213` (newest 0.30.0-compatible; newer need ≥ v0.34.0) via
  `deploy-plugins.sh`, commit `e962885`.
- Source review: `overwrite_streams=True` (the default) replaces a channel's whole stream list —
  with a snapshot + `select_for_update` + plan-verification guard, but still a rebuild. Add-only
  mode (`overwrite_streams=False`) preserves existing streams; `keep_custom_streams` protects
  hand-attached failover streams. Red flag never to touch: `manage_channel_visibility` disables
  every channel in the profile.
- Configured add-only: `overwrite_streams: false`, `keep_custom_streams: true`,
  `match_sensitivity: exact`, `dry_run_mode: false`, `auto_match_on_m3u_refresh: true`,
  `share_usage_counts: false`. The `m3u_refresh` event hook replaces the Monday 07:20 cron —
  backups are re-maintained after every provider sync, in-app, at the plugin's cooperative pace.
- **Parity evidence:** `add-backup-streams.py` dry-run on the live state proposed **0 backups** —
  509 channels already carry ≥2 sources and no same-core duplicate remains; the weekly cron had
  driven the state to its fixed point. The hard rule (≥2 sources) is preserved by construction
  in add-only mode: measured **509 ≥2-stream channels after adoption, unchanged**; coverage
  still 95 %; `verify-stack.sh` healthy.
- Deviation from the protocol, recorded: the plugin's full-profile preview is a ~8.4 h
  background job at its own safe pace (968 items, cooperative yielding), and its fuzzy matcher
  is *looser* than the script's exact-core bar. Since the state is already converged and the
  setting is add-only, the preview was cancelled (operation lock cleared) rather than run; the
  plugin owns recurrence from here. Its first real post-refresh run is the acceptance test to
  watch.
- Retired in the same commit: `scripts/add-backup-streams.py` deleted, Monday 07:20 crontab
  entry removed.

**Step 3 — `underfed` NOT adopted 2026-11-30 (blocked, proof recorded):**

- The plan mapped `apply-stream-quality.py` → `underfed`. The source says otherwise: underfed
  0.9.2 is a reactive watcher that tails **reservoarr's** `/data/scripts/logs/delaybuf.log`
  (`telemetry_path` default in its plugin.json) — a telemetry daemon this stack does not run —
  needs a Dispatcharr API key in its settings, and switches sources through the REST API, so its
  reorders can promote a stream to `order=0` with only name-based `exclude_channels` as a guard.
  Invariant #7 forbids exactly that for event slots. Installing it without reservoarr yields a
  watcher that can see nothing.
- The real mapping: the audit half of the job belongs to `iptv-checker` (step 5); the
  quality-ordering half to `stream-mapparr`'s Sort action — whose primary-preservation behaviour
  is not yet verified in source, so Sort stays unused until it is (caveat carried to step 5).
- `apply-stream-quality.py` keeps its staged status until step 5: its input
  (`/data/audit/latest.json`) is from 2026-10-29 and its one pilot run is already applied
  (`orders-20261029T194905Z.json`), so the script is dormant, not load-bearing.
- Bringing reservoarr in is a new decision → a new ADR, if ever wanted.

**Step 5 — `iptv-checker` NOT adopted 2026-11-30 (disqualified by live evidence):**

- Installed `1.26.3121307` (newest 0.30.0-compatible), ffprobe 8.1.2 confirmed in-container,
  configured read-only scope: sequential probing (`parallel_workers: 1`, 5 s delay), detection
  extras off, telemetry off. Its destructive actions (rename/move/delete channels) are separate
  buttons and were never run.
- Verification run on `Austin Local` (6 channels / 12 streams, sequential): 8 alive with correct
  format data (FHD/HD), 4 "DEAD - Stream Unreachable" — including `US: FOX 7 HD [AUSTIN]`, whose
  primary stream then served a **real 53.9 KB decoded frame through the proxy** (dispatcharr/data/fox7.jpg,
  invariant #8: look at the frame). The DEAD verdict is false.
- Root cause in source: the checker probes **`cs.stream.url` — the raw provider URL**
  (`plugin.py:2636`), not Dispatcharr's proxy path. Invariant #2: the provider pins the
  User-Agent and refuses non-proxy clients; direct hits also churn the connection budget and
  risk the Cloudflare ban that once took the whole IP out for ~56 min (invariant #11). There is
  no setting to route probes through the proxy. `retries=1` did not change the verdicts.
- Contrast: `audit-stream-quality.py:269` probes `/proxy/ts/stream/<stream_hash>` — the correct
  path. The audit+apply pair stays (staged, manual-only, no cron) until kodi-lineup absorbs
  probing; a future iptv-checker that learns proxy paths can be re-evaluated.
- The plugin is deployed but **disabled** (`PluginConfig.enabled = false`): inert, not imported,
  not scheduled. Note for the record: during the probe run RedZone's player dropped to
  `speed: 0` once (connection contention, exactly the invariant #3 risk) and was re-opened.

**Step 6 — `lineuparr` reviewed 2026-11-30; adoption deferred (TV in use):**

- Best fit of the six: it consumes a declarative **lineup file** (JSON) and maintains groups +
  channel numbers + profile memberships — and it writes numbers to **`ChannelOverride.channel_number`**
  (`plugin.py:1060-1061`), leaving provider-owned `Channel.channel_number` alone. Invariant #5
  honoured by design. It has a real `dry_run_mode` and a "Preview Channels (dry run, nothing
  was written)" action.
- Conditions before any `full_sync`: (1) never run `apply_epg_match` / `apply_stream_match` on
  the curated profile — EPG binding and stream attachment are owned elsewhere; (2) the lineup
  JSON must be generated from `build-kodi-profile.py`'s rules (the `lineup.yml` idea in JSON
  form — a Phase 4 artifact); (3) the gate is an **empty preview diff** against today's 1,680 /
  24-group profile, identical in spirit to Phase 4's `lineup_preview`.
- Deployment deferred: `deploy-plugins.sh` restarts Dispatcharr, which would cut the live
  stream. Source review is done; install + configure + preview happen when the TV is free.
- Consequence either way: `build-kodi-profile.py` stays the reference implementation until the
  preview diff is empty; parking (896 in No Guide + dummy EPG) is untouched by lineuparr's sync
  path as long as `apply_epg_match` is never invoked.

**Step 6 update — deployed and enabled 2026-11-30** (`lineuparr 1.26.3052143`, dry-run only):

- Deployed via `deploy-plugins.sh`; the one restart cut the stream for a few seconds and the
  box was put straight back on the channel it was watching (`US: Telemundo 51 (WSCV) Miami`,
  channelid 1996) — `speed: 1` verified.
- Configured dry-run-only: `lineup_file: /data/lineup.json`, profile `Kodi`,
  `preserve_existing_streams: true`, `dry_run_mode: true`, telemetry off. Discovery shows
  3 enabled plugins (epg-janitor, stream-mapparr, lineuparr); iptv-checker stays disabled.
- Remaining: generate `/data/lineup.json` from `build-kodi-profile.py`'s rules, run
  `Preview Channels`, and require the empty diff before `dry_run_mode` ever flips to false.

**Step 6 gate run — 2026-11-30, `scripts/export-lineup-json.py` + dry-run `sync_channels`:**

- The live profile exported as `US_Kodi_lineup.json` (inside the plugin dir, where
  `_load_lineup` insists on reading it): 23 categories, 1,680 channels, no `CC_` names, so the
  loader rewrites nothing. Settings pinned: `group_prefix: "none"` (blank would auto-derive a
  prefix from the package name and create duplicate groups), `category_detail: normal`.
- First dry-run: **0 created, 27 updated, 1,653 unchanged**. All 27 = duplicate channel names
  within one group (two `VIP: IMAGEN TV HD`, two `VIP: CNN DOMESTICO`, two `NBA: NBA TV HD` —
  the curated #322 plus a bulk-imported #2210 — and 23 `Sports: International` RAW twins).
- After de-duplicating the export (lineuparr identifies channels by name+group, so twins are
  ambiguous to it): **0 created, 12 updated, 1,641 unchanged** — the remaining 12 are the twin
  pairs where the dry-run's unordered `.first()` lands on the other twin, so ANY number in the
  JSON disagrees with one of them. A non-dry sync would renumber the wrong twin (e.g. move the
  curated NBA TV off 322).
- **Verdict: the empty-diff gate cannot pass while duplicate names exist inside groups.** That
  is a real profile data-quality defect, found by the gate working as designed. Fixing it
  (rename or merge the 27 twin pairs) is a Phase 4 `kodi-lineup` decision — it changes what
  clients see, so it gets its own dry-run + review. Until then lineuparr stays dry-run-only and
  `build-kodi-profile.py` remains the reference implementation.

**Step 4 — `event-channel-managarr` NOT adopted 2026-11-30 (mismatch, proof recorded):**

- Source: ECM automates show/hide of event channels from dates parsed out of names, manages
  dummy EPG on hide (`auto_set_dummy_epg_on_hide`, writes `Channel.epg_data`,
  `plugin.py:3470`), and de-duplicates. It never writes `ChannelOverride.name` — the exact
  thing `label-event-slots.py` maintains.
- Our event slots carry no dates in their effective names ("NFL: 1pm Chargers at Bills" — a
  fixture string, not a date), so ECM's rules have nothing to parse; adopting it would add a
  second actor on the curated profile's visibility for no job.
- Fixed point verified: `label-event-slots.py` dry-run = 44 slot channels, 19 labelled,
  **0 pending changes** (the 09:00 cron converged the state this morning). Script + its daily
  cron stay until Phase 4's `event_slot_wire` (architecture.md already reserves the action) —
  the label rules are ours, and they already write the correct table.
- `epg-and-sports-editor` stays out of scope until a use for EPG-title transforms appears; it
  does not overlap the label job either.

Per plugin: read its source (it runs with DB access), install, configure, run in preview mode,
compare to the baseline, and delete the corresponding script **in the same commit**.

**Step 1 — `epg-janitor` adopted 2026-11-30:**

- Installed `1.26.2971931` — the newest release declaring 0.30.0 compatibility (newer ones need
  ≥ v0.34.0 and ship `manifest_version: 1`, which 0.30.0's installer rejects). Deployed by
  `scripts/deploy-plugins.sh` (registry-pinned version + sha256 verify + copy into
  `dispatcharr/data/plugins/` + restart), commit `14f2d74`.
- Enabled with settings in `PluginConfig` (key `epg-janitor`): profile `Kodi`;
  `ignore_groups: No Guide` (the 896 parked channels are untouchable); sources scoped to
  STRONG8K / EPGSHARE-US2 / EPGSHARE-US-LOCALS; thresholds 95; heal fallback = current source
  only; watchdog ON (6 h interval, dummy source excluded); `share_usage_counts: false` — the
  plugin's telemetry defaults to ON when the key is absent (`usage_client.py:329`).
- Source review: every binding write goes to `Channel.epg_data` (`plugin.py:2058`, `:2927`),
  never `ChannelOverride` — invariant #5 means M3U refresh wipes them. Our curated guides are
  safe regardless: existing `ChannelOverride` rows shadow the plugin's writes via coalesce.
  Telemetry verified benign: `{schema, install, plugin, counter, total}` to a stats worker only.
- Parity run: scan = 776 with-EPG / 54 broken (scope respected); Preview Heal = 36 same-source
  candidates ≥95, zero dummy rows; Apply Heal wrote the high-confidence fixes (spot-checked:
  `16085`, `15926` now on their preview replacements with live programme data; control `15741`
  untouched). Coverage **92 % → 95 %** (61 → 38 blank) and `verify-stack.sh` reads **healthy**
  end to end for the first time.
- The apply correctly refuses low-confidence proposals (30–87 skipped). The 38 remaining blanks
  need cross-source / call-sign matching — `remap-epg.py`'s specialty, destined for
  `kodi-lineup.epg_rebind` in Phase 4. **`remap-epg.py` and its Monday cron therefore stay
  until Phase 4** — deleting them now would strand those channels with no fixer. This is a
  deliberate deviation from "delete the script in the same commit", recorded here.

## Phase 4 — the `kodi-lineup` plugin

`plugin.json`, `plugin.py`, `lineup.yml`, `names.py`, `policy.py`, plus `tests/`.

First action is `lineup_preview`: a read-only diff of "what the YAML says" versus "what the
profile currently is". Until that diff is empty, nothing writes.

**Gate:** empty preview diff, plus `lineup_apply` on a rebuilt profile leaving the box with the same
24 groups and the same channel numbers it shows today — checked on the box over ssh (key-based
since 2026-11-29).

**Progress 2026-11-30 — the plugin is live; its first decision is pending:**

- `dispatcharr-plugins/kodi-lineup/` exists (`plugin.json` + `plugin.py` v0.1.0) with two
  read-only actions, deployed by the new local-plugin branch of `deploy-plugins.sh`
  (`dispatcharr-plugins/<slug>` deploys by copy, no registry fetch) — commit `e540b54`.
- `profile_status` runs: 1,680 members / 23 groups / 894 parked / **27 duplicate-name pairs**.
- `dedupe_report` runs: per pair it recommends keeping the lowest-numbered channel and
  disabling the twin's membership (reversible, nothing deleted); CSV at
  `/data/exports/kodi_lineup_dedupe_*.csv`. All 27 pairs are true duplicates — same name, same
  streams, same `last_seen` — born from the provider listing a channel twice during bulk import.
- **Decision pending (user):** ~~apply the dedupe~~ → **APPLIED 2026-11-30** (`dedupe_apply` +
  `dedupe_cleanup`, v0.1.2): 27 twin memberships disabled, twins moved to `Removed Duplicates`,
  profile **1,653 members**, duplicate pairs 0, nothing deleted. ADR-0004 records the policy.
- **Gate PASSED 2026-11-30:** lineuparr dry run `0 created, 0 updated, 1,653 unchanged` against
  the regenerated `US_Kodi_lineup.json` (`scripts/export-lineup-json.py`). Coverage displays
  94 % — same 38 blank channels, smaller denominator (27 twins left the profile). Verified:
  `verify-stack.sh` green on profile/containers/sources; box playing.
- Remaining Phase 4: the rules-based `lineup.yml`/`lineup.json` generator (so the file is
  policy, not a snapshot), then `epg_rebind`, `event_slot_wire`, `lineup_apply` — each with its
  own dry-run gate.

**Gate 4 PASSED 2026-11-30 — `epg_rebind` (v0.1.6): `remap-epg.py` retired.**

- `epg_policy.py` ports remap-epg's decision logic verbatim (call-sign match, region-aware
  fallback order, wrong-region unbind) — 47 host-run tests.
- **Parity proven to the digit** against the script's dry run on the same hour: indexed keys
  8,752 / call-signs 2,670 / planned 9 (2 callsign + 7 region) / unbinds 0 / already_correct
  1,214 / already_blank 979 / left_alone 1,407 — identical.
- `epg_rebind_apply` wrote the plan through `ChannelOverride`: **9 channels remapped, 0
  blanked**; the follow-up report reads **0 planned, 0 unbinds** (`already_correct` +9) —
  idempotent.
- **No data was lost:** all 9 remapped channels were already blank before (old bindings
  `KTRK.us`, `WSCV.us`, `skysportN.nz` carried no upcoming programmes; the new call-sign/region
  bindings were empty for the same reason - freshly bound entries only get programmes at the
  next source refresh, and KTRK/WSCV's feed grids end today). Coverage displays 93 % - the
  delta is natural guide-grid expiry, not the rebind.
- Policy refinement for the plugin (deviation from the script, recorded): a future rebind
  should prefer targets that already carry upcoming programmes; a target with none is only
  worth binding when the current binding is wrong-region.
- Retired in the same commit: `scripts/remap-epg.py` deleted, the Monday 07:00 crontab entry
  removed. Remaining crons: 08:30 `verify-stack.sh`, daily 09:00 `label-event-slots.py`.


**Gate 2 PASSED 2026-11-30 — `lineup_preview`:** `lineup.yml` (lifted verbatim from
`build-kodi-profile.py`'s tables, then pinned where the catalog changed) resolves through
`policy.pick_best` to **124/124 curated slots, 0 drifted, 0 unresolved**. Two drifts surfaced
on the first run and were pinned as policy, not silently absorbed: #201 now excludes the
provider's "4K" USA Network feed (invariant #9), #322 prefers the `NBA:` twin over `VIP:`
(a score tie the old builder broke by DB order). This is the repo's first executable,
test-checked statement of the lineup policy: `names.py` + `policy.py` + `lineup.yml`
(23 unittest cases, host-run, zero dependencies).

**Gate 3 PASSED 2026-11-30 — `lineup_generate`:** v0.1.4 generates `US_Kodi_lineup.json` from
the resolved policy (curated slots from the rules; imports and parked channels carried as-is),
refusing to write on any duplicate (group, name) pair. Lineuparr's dry run against the
policy-generated file: **0 created, 0 updated, 1,653 unchanged**. The chain
`lineup.yml → names/policy → lineup_generate → lineuparr` is proven end-to-end; the JSON is now
policy-driven, not a snapshot. Two bugs fixed on the way, each its own commit: the missing
`import json`, and the stale deployed copy after a deploy chain aborted on an unrelated error
(deploy-scripts must not be chained behind fragile capture steps).
- `adr/0003` records the Phase 3 store-plugin outcome (three adopted, three rejected on
  evidence).

## Phase 5 — retire

Delete `memory-bank/` and `docs/reference.md`, rewrite `README.md` around `docs/`, and update
`.clinerules` to the ADR + `plan.md` discipline instead of the session log.

Move `sync-vod.sh` and `kodi/deploy.sh` into `ops/` (`architecture.md`'s target layout) —
`deploy.sh` becomes a non-interactive ssh push now that key-based `root@k5320.lan` is restored
(invariant #14, 2026-11-29).

## Verification commands that actually mean something

```bash
# containers
docker ps --filter name=dispatcharr --filter name=jellyfin

# profile + EPG (read-only)
./scripts/verify-stack.sh

# does the box actually play? (JSON-RPC; the box is DHCP, so resolve it every session)
KODI=$(getent hosts k5320.lan | awk '{print $1}')
curl -s -u kodi:kodi -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","method":"Player.GetProperties",
       "params":{"playerid":1,"properties":["speed","live"]},"id":1}' \
  "http://${KODI}:8080/jsonrpc"

# is a feed really live? one decoded frame, then LOOK at it
ffmpeg -y -ss 5 -i http://localhost:9191/proxy/ts/stream/<hash> -frames:v 1 /tmp/f.jpg
```

## Rollback

`git checkout legacy/pre-rewrite-2026-11-07` restores every script, doc and config exactly as it
was. Store plugins are inert when disabled, so a bad adoption is a toggle, not a rebuild. The
off-repo tarball (`/mnt/storage/backups/iptv-stack/code/`) covers a lost repo.

**Gate 5 PASSED 2026-11-30 — `event_wire` (v0.1.8): the last policy crontab entry is gone.**

- `event_wire_report` / `event_wire_apply` port `label-event-slots.py`'s rule (fixture name off
  the primary stream → `ChannelOverride.name`, empty slots fall back to the curated generic
  name) — parity on the decisions: 19 labelled / 18 empty / **0 pending** in both.
- The daily recurrence moved in-app: `kodi_lineup_event_wire` runs `event_wire_apply` on a
  Celery beat interval (12 h), armed by the plugin's `update_schedule` action and stored
  settings — the epg-janitor watchdog pattern. Verified: the beat row is enabled with the
  12-hour interval, and the task path resolves to the plugin's code.
- Retired in the same commit: `scripts/label-event-slots.py` deleted, the daily 09:00 crontab
  entry removed. **The host crontab now carries exactly one iptv entry: the 08:30
  `verify-stack.sh` ops check. The rewrite's "no policy in crontab" end state is reached.**
- Remaining scripts: `audit-stream-quality.py` + `apply-stream-quality.py` (manual audit pair;
  the store's replacement was disqualified — ADR-0003), `build-kodi-profile.py` (reference
  until lineuparr write-mode is proven), `swap-provider.py` (staged), `sync-vod.sh` (ops).


**Phase 5 COMPLETE 2026-11-30:**

- `memory-bank/` and `docs/reference.md` deleted (history preserved at the legacy tag; their
  durable facts live in `invariants.md`).
- `README.md` rewritten around plugins, `docs/` and `adr/`; the legacy script table and the
  backup/watchstate prose are gone.
- `.clinerules` aligned: the legacy-docs paragraph removed, the test command corrected to the
  host-run unittest suite, plugin source re-reads added as rule #7.
- `sync-vod.sh` and the Kodi deploy moved to `ops/` (`deploy-kodi.sh`, repo-root-relative
  paths, invariant references updated).
- Remaining scripts and their standing: `verify-stack.sh` (gate), `deploy-plugins.sh` +
  `export-lineup-json.py` (tooling), `audit-stream-quality.py` + `apply-stream-quality.py`
  (manual audit pair - the store's replacement was disqualified, ADR-0003;
  kodi-lineup absorbs probing when built), `build-kodi-profile.py` (reference until
  lineuparr write-mode has run against real drift), `swap-provider.py` (staged).
- Verification at close: 49 host-run tests green; `verify-stack.sh` green on
  profile/containers/sources; host crontab: one ops entry; the box playing.
