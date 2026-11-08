# Tech Context

## Stack versions (as of 2026-09-27)
- LibreELEC **12.2.1**, Kodi **21.3 Omega**, Intel Tiger Lake iGPU (Iris Xe, VAAPI works)
- Dispatcharr / Jellyfin `:latest` images (pinning was deliberately deferred)
- Jellyfin **10.11.11**, Kodi Sync Queue plugin **15.0.0.0** (must match server ABI)
- Dispatcharr **and Jellyfin** run with **`network_mode: host`** (2026-10-01): the provider
  front 403s this host's IPv4 on every endpoint but serves IPv6, and a bridge container has no
  IPv6 route. Jellyfin keeps `http://dispatcharr:9191/...` via `extra_hosts: dispatcharr=127.0.0.1`.
  Only watchstate is left on `media-net`. See docs/reference.md *Provider egress*.

## The client
- Boots **straight into the TV guide** (`lookandfeel.startupwindow = 10702`)
- GUI runs at **3840x2160 @ 60 Hz** (`videoscreen.resolution = 26`); refresh switching *On start/stop*
- Display values are `17 + index into `modetest -c`` — see docs/reference.md *Display and playback tuning*
- `filecache.buffermode = 2` (HTTP finally cached), 64 MB, adaptive read factor
- Remote: **Kore** (HTTP event server). No physical remote yet — the Vizio V505-H9 remote is
  **IR-only** (manual-verified), so **FLIRC USB (~$25) is the recommended path**; HDMI-CEC only via
  Pulse-Eight/pico-cec and LibreELEC 12.2 has a known libCEC 7.1.1 regression
- Wi-Fi power save disabled (that was an early "finicky" root cause)

## Repo layout
```
docker-compose.yml          TZ=America/Chicago, DVR volume, /dev/dri, healthchecks
kodi/advancedsettings.xml   only tags verified to exist in Kodi 21 (many blog-post tags don't)
kodi/keymaps/livetv.xml     ←/→ = channel down/up (no catchup/timeshift, so step-back is useless)
kodi/deploy.sh              one command to push the two files above
scripts/build-kodi-profile.py   builds the curated "Kodi" channel profile (DRY_RUN default)
scripts/remap-epg.py            region-aware EPG fix via ChannelOverride (REMAP_APPLY=1)
scripts/label-event-slots.py    labels PPV slots with the provider fixture (LABEL_APPLY=1)
scripts/add-backup-streams.py   attaches failover sources (BACKUP_APPLY=1)
scripts/add-cross-provider-failover.py  attaches the 2nd subscription's feeds as deep failovers (FAILOVER_APPLY=1)
scripts/verify-stack.sh         read-only health check
scripts/watch-provider-recovery.sh  waits out a provider outage, then retunes the box (probes via the HDHR lineup)
scripts/cec-vizio-bringup.sh    Vizio CEC diagnostics / --apply-vizio
scripts/install-arctic-fuse3.sh AF3 skin side-by-side installer
```

## Cron (host, user crontab)
| When | What |
|---|---|
| 04:15 daily | Dispatcharr backups + Jellyfin SQLite snapshot → `/mnt/storage/backups/iptv-stack` |
| 08:30 daily | `verify-stack.sh` → `verify.log` |
| Mon 07:00 | `remap-epg.py` (REMAP_APPLY=1) → `remap.log` |
| Mon 07:20 | `add-backup-streams.py` (BACKUP_APPLY=1) → `backups.log` |
| 09:00 daily | `label-event-slots.py` (LABEL_APPLY=1) → `labels.log` |

## Kodi access
`ssh root@192.168.1.181` (password known to the user, not stored here).
JSON-RPC: `http://192.168.1.181:8080/jsonrpc`, user `kodi`/`kodi`.

## This workspace's host
`usrv-01` — but there is **no docker CLI and no python3** in the shell here (only `node`).
To run things in containers use `scripts/doexec.js` (talks to `/var/run/docker.sock`
via the Engine API v1.52):
`node scripts/doexec.js dispatcharr python manage.py shell -c '<django snippet>'`
It demuxes the docker exec stream, so stdout of the inner command comes back verbatim.

## Agent container (`cline-telegram`, censused 2026-11-07)
| | |
|---|---|
| Image | `iptv-stack-cline-telegram` — `node:24-slim` + `npm i -g cline@3.0.74` (node 24.22.2 inside) |
| Runs as | uid 1000, group 983 (host docker), `network_mode: host`, hub on `127.0.0.1:25464` |
| Entry | `cline … connect telegram -i --mode act --cwd /workspace` (pid 1 → cline pid 17 → hub pid 43) |
| **Model** | **`cline-pass/glm-5.3-flash`**, provider `cline` (cline-pass tier), reasoning medium, 30 s timeout |
| Set in | `cline-telegram/state/.cline/data/settings/providers.json` → `providers.cline.settings.model` |
| Not set in | `data/globalState.json`'s `actMode*ModelId` keys — stale leftovers, ignored by this path |
| MCP | configured (`context7`, `chrome-devtools`) but **both fail to spawn**: host absolute paths |
| Cost | $0 (cline-pass subscription) |

Verify from the hub log, not the config:
`node scripts/doexec.js cline-telegram sh -lc "grep -m2 model /state/.cline/data/logs/hub-daemon.log"`.
Full detail: `docs/reference.md` → *What the agent in the container actually is*.
