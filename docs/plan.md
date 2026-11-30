# Rewrite plan

**Status:** Phase 2 (strip) in progress — dead scripts and the watchstate service deleted
2026-11-29; gate not yet run. The full contract lives in [scope.md](scope.md).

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

Per plugin: read its source (it runs with DB access), install, configure, run in preview mode,
compare to the baseline, and delete the corresponding script **in the same commit**.

## Phase 4 — the `kodi-lineup` plugin

`plugin.json`, `plugin.py`, `lineup.yml`, `names.py`, `policy.py`, plus `tests/`.

First action is `lineup_preview`: a read-only diff of "what the YAML says" versus "what the
profile currently is". Until that diff is empty, nothing writes.

**Gate:** empty preview diff, plus `lineup_apply` on a rebuilt profile leaving the box with the same
24 groups and the same channel numbers it shows today — checked on the box over ssh (key-based
since 2026-11-29).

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
