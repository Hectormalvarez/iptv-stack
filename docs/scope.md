# Rewrite scope

The contract for the plugin-first rewrite: what is being delivered, what is deliberately out,
and how "done" is judged. Execution detail and live status live in `plan.md`; the reasons live
in `adr/`. Status in this file moves only at phase gates.

**Started:** 2026-11-07 · **Current position:** Phase 2 in progress (2026-11-29)

## 1. Goal

Replace ~3,019 lines of standalone, untested, container-coupled scripts with:

- configuration in Dispatcharr wherever the platform already supports it,
- official store plugins for generic mechanics,
- exactly one hand-written plugin, `kodi-lineup`, for the policy that is ours.

No policy in crontab. No `docker exec … manage.py shell` heredocs. Decision: `adr/0001`.

## 2. Deliverables — the whole plan, including what is already done

| # | Deliverable | Phase | Status |
|---|---|---|---|
| 1 | Escape hatch: tag `legacy/pre-rewrite-2026-11-07` + branch + off-repo tarball | 0 | **done 2026-11-07** |
| 2 | Doc set: `platform` / `architecture` / `inventory` / `invariants` / `plan` + ADR 0001, 0002 | 1 | **done 2026-11-07** |
| 3 | Strip: all 10 dead scripts + `scripts/__pycache__/` deleted | 2 | **done 2026-11-29**, `2ba018f` |
| 4 | Strip: `watchstate` service and `media-net` network removed from compose | 2 | **done 2026-11-29**, `2ba018f` |
| 5 | Strip: 04:15 backup cron entry + `verify-stack.sh:108-110` removed, one commit | 2 | **done 2026-11-29**, `7c36ebc` |
| 6 | EPG rebinds for `#2086` and `#4628` (the `#301` defect class) | 2 | **verified fixed 2026-11-29** — healed by the Monday remap cron; both bindings carry upcoming programmes |
| 7 | `cline-telegram`: stop shipping the two host-only MCP seeds | 2 | **done 2026-11-29**, `736f3c6` — stripped on every boot; `mcpServers` → `[]` |
| 8 | Key-based ssh to the box restored; `Epg16.db` verified; hostname settled as `k5320` | 2 | **done 2026-11-29** |
| 9 | Six store plugins adopted, one commit each; script **and** its cron entry die together | 3 | **All 6 decided:** `epg-janitor` + `stream-mapparr` + `lineuparr` (dry-run) live; `underfed` blocked; `event-channel-managarr` mismatched; `iptv-checker` disabled (proxy bypass); **lineuparr's empty-diff gate blocked by 27 duplicate-name channel pairs** — Phase 4 fixes them first (plan.md) |
| 10 | `kodi-lineup` plugin: `plugin.json`, `plugin.py`, `lineup.yml`, `names.py`, `policy.py`, host-run `tests/` | 4 | **live v0.1.2** — `profile_status` / `dedupe_report` / `dedupe_apply` / `dedupe_cleanup`; 27 twins resolved (ADR-0004); lineuparr gate **passed** (0/0/1,653); lineup rules + remaining actions next |
| 11 | Retire: delete `memory-bank/` + `docs/reference.md`, rewrite `README.md` + `.clinerules` | 5 | **done 2026-11-30** — legacy docs deleted, README + `.clinerules` rewritten |
| 12 | `sync-vod.sh` and `kodi/deploy.sh` move to `ops/`; the deploy push becomes non-interactive | 5 | **done 2026-11-30** — `ops/sync-vod.sh`, `ops/deploy-kodi.sh` (key-based ssh) |

## 3. Out of scope

1. **Backups** — removed by decision; no replacement is built (`adr/0002`).
2. **Re-implementing platform features** — EPG matching mechanics, proxying, retry/failover
   internals, DVR (`architecture.md`, §Non-goals).
3. **One-offs dropped, not ported** — WNBA event creation, CEC bring-up, skin install
   (ADR-0001, Consequences).
4. **Kodi mirroring** beyond the two files the box needs (`advancedsettings.xml`,
   `keymaps/livetv.xml`).
5. **A custom HTTP client** where a plugin can use the ORM (`platform.md`, §2).

## 4. Hard constraints (proof lives in `invariants.md`)

- User state is written to `ChannelOverride`, never `Channel` (#5).
- An event slot never becomes `order=0` (#7); 475 channels keep ≥2 sources (#4, #13).
- Clients only ever see the proxy paths; `direct=true` is forbidden (#2).
- Provider egress: one address family at a time, chosen by `config/gai.conf` (#1).
- The end state has no policy crontab entries; only `ops/` may hold one, and it logs its own
  failure.

## 5. Acceptance gates

| Phase | Gate |
|---|---|
| 2 | `KODI_HOST=root@k5320.lan ./scripts/verify-stack.sh` → only the known coverage FAIL; `Player.Open` on a live channel → `speed: 1` |
| 3 | each plugin reproduces the script it replaces on the parity baseline before that script is deleted |
| 4 | `lineup_preview` diff on the live lineup is **empty**; `lineup_apply` keeps 24 groups and identical numbers, checked on the box over ssh |
| 5 | crontab free of policy; legacy docs deleted; README + `.clinerules` point at `docs/` + `adr/` |

Parity baseline (`inventory.md`): 1,680 channels / 24 groups / 896 parked in *No Guide* / 90 %
EPG coverage / 475 channels with ≥2 sources.

## 6. Current position — 2026-11-29

- Phases 0–1 done. **Phase 2 complete 2026-11-29** — deliverables 3–8 all done and the gate
  passed: verify-stack shows only the known coverage FAIL (92 %), profile at parity
  (1,680 / 896 parked), 24 groups confirmed on the box, `Player.Open` → `speed: 1`.
- Phase 3 started: step 1 of 6 (`epg-janitor`) adopted 2026-11-30 — deployed, enabled, healed;
  coverage 95 %, `verify-stack.sh` fully healthy. Steps 2–6 next: `stream-mapparr`,
  `underfed`, `event-channel-managarr`, `iptv-checker`, `lineuparr`.
- Key-based `root@k5320.lan` ssh restored with one `ssh-copy-id` using an out-of-band password —
  the password is recorded nowhere in the repo. `hostname` → `k5320`;
  `/storage/.kodi/userdata/Database/Epg16.db` confirmed, closing invariant #14's only unverified
  claim. The five ssh-derived additions are slotted in `plan.md` (gate upgrade, `deploy.sh`
  push, ssh reboot lever, #14 rewrite).

## 7. Rollback

`git checkout legacy/pre-rewrite-2026-11-07` restores every script, doc and config. Store
plugins are inert when disabled — a bad adoption is a toggle, not a rebuild. The off-repo
tarball (`/mnt/storage/backups/iptv-stack/code/`) covers a lost repo.
