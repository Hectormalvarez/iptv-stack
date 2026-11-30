# Invariants

Facts that cost real outages to learn. They hold regardless of how the code is written, and each
one carries its proof. Anything not listed here is an implementation detail and is free to change.

## 1. Provider egress: one address family is banned at a time

The provider front 403s **this host's IPv4 or its IPv6**, and the two flip (IPv4 banned
2026-10-01, IPv6 banned by 2026-10-03). Both `dispatcharr` and `jellyfin` therefore run with
`network_mode: host`, and `config/gai.conf` is mounted into both to force the family that
currently works.

- A **bridge** container has only one family to try → it breaks alone while the host is fine.
  That is exactly why "the host curl works but Dispatcharr is dead" happened.
- Proof: `curl -4` vs `curl -6` against a channel URL return different codes; after the fix
  `curl -s -o /dev/null -w '%{http_code}' http://localhost:9191/proxy/ts/stream/<uuid>` → 200
  and `docker exec dispatcharr getent ahosts <provider-host>` shows the preferred family.
- When the ban flips: edit `config/gai.conf` (precedence), restart the containers.

## 2. Never bypass the proxy

Clients only ever see `/output/m3u/...` and `/proxy/ts/stream/...`. `direct=true` is forbidden:
the provider pins the **User-Agent** (any other UA → empty 502) and metres connections. The proxy
holds one upstream connection, applies the UA, buffers ~5 s, and multiplexes every client.

## 3. Connection budget is metered by the provider, not by us

`M3UAccount`/profile `max_streams` is *our* cap; the panel's `max_connections` is the real one.
After the 2026-11-07 renewal the panel reports **1** (it was 3), while the profile still allows 3.
Zapping needs ≥2 concurrently (the old stream is still closing when the new one opens); with a cap
of 1 the whole lineup stalls. Expect contention between the Kodi box and any Jellyfin
viewer/recording.

## 4. Every channel needs ≥2 sources

The provider drops the upstream roughly hourly and refuses the immediate reconnect. Dispatcharr's
retry budget is ~1.75 s (`MAX_RETRIES = 3`, `RETRY_WAIT_INTERVAL = 0.5` — in-container constants,
no override), after which it logs `Found 0 connect subscription(s) …` and the channel dies.
Failover must therefore be **data-level**: a second `ChannelStream` at a deeper `order`. Tuning
retry constants is not an option because they live inside the image.

## 5. User state goes to `ChannelOverride`, always

M3U refresh rewrites `Channel.*` on every sync; `ChannelOverride` is the documented persistence
point. Effective EPG is:

```
Coalesce(override.epg_data, channel.epg_data)
```

so an override of `NULL` **falls back** to the provider binding. "No guide on purpose" must point
at the dummy `NO GUIDE` source, not at null.

## 6. A blank guide on a healthy channel is a binding bug

The stream can be perfect while the guide is empty, because the channel is bound to a dead EPG
entry. Real case: `#301 US: ESPN HD` was bound to the provider's `US: ESPN USA HD`
(40 rows, **0 upcoming**) while the live schedule sat on the EPGSHARE `ESPN HD` entry that a VIP
twin already used. One re-bind fixed it; nothing was re-synced.

Diagnose before touching anything: **does a same-named sibling channel have upcoming
programmes?** If yes, it is a binding, not a provider fault.

## 7. Event slots are ephemeral and must never be promoted

- Provider event slots ship `hidden_from_output=True` and are therefore absent from the output
  profile until explicitly unhidden.
- Their names rotate per fixture; the stream behind a slot is only valid for that fixture.
- **Never** make an event slot a channel's `order=0` source. A dead event stream then becomes the
  primary and the channel goes black.
- After any provider renewal the slots are **renumbered** (e.g. dead `Peacock 021`/`STAN 44`
  became live `Peacock 006`/`STAN 12`). Always re-resolve a fixture by name, never by remembered
  slot id.

## 8. "Live" is decided by a decoded frame, never by bytes or EPG text

Byte counts and guide text both lie:

- A black slate is ≈12 KB; real content is 55–96 KB — but a provider **placeholder card** ("NO
  LIVE EVENT FOR THE MOMENT") is 3.9 MB / ~90 KB and looks "live" by size. It is not.
- EPG text lies as often: beIN listed Ligue 1 and showed padel; an `AF: CANAL+ SPORT` entry listed
  Valencia–Real Madrid and showed golf; a ViX entry listed LaLiga and showed a comedy promo.
  Named-matchup descriptions on real network channels did hold up (Telemundo "Roma vs Sassuolo" →
  frame confirmed ROM 2-0 SAS).
- `VideoPlayer.HasVideo` is **unreliable on Kodi 21.3** — it read `false` while the user confirmed
  playback was fine.
- Rule: extract one decoded JPEG through the proxy and *look at it* before calling anything live.
  `-c copy -f null` counters prove packets, not pictures.

## 9. Provider names lie about quality

`4K` can be 720p30, `ᴿᴬᵂ` can be corrupt, and a 6-second sample is misleading (the same 720p30 feed
measured 15 Mbps over 6 s and 4.8 Mbps over 15 s). Quality decisions come from measurement, on one
connection at a time, through the stream-specific proxy path.

## 10. Catchup and timeshift stay off

The provider has no archive (`tv_archive=1` on 0 of ~15,830 streams) and both options are
documented Kodi-Omega crash bugs. Time-shifting is Dispatcharr DVR instead.

## 11. Provider VOD sync is manual

Bulk `player_api.php` calls trip a Cloudflare ban that takes the whole IP out (documented: ~56 min
for a full-category sync; days when it hit live streams too). Scheduling is manual, and the plugin
still carries `SyncIntervalMinutes=525600` because `Manual` alone left an hourly trigger alive.

## 12. Timezones

Containers and the Kodi box run `America/Chicago`; the **host stays UTC** (it runs other production
stacks). Every DVR timer, guide timestamp and "7:30 PM CT" label depends on this split.

## 13. Two subscriptions, one primary

Primary feeds every channel at `order=0`. The second subscription exists **only** as deep failover,
because it allows one concurrent connection — it can never be a primary. The original failover
account's DNS is dead (`line.zqavo.top`, connection reset); its replacement points at the same line
under a live hostname and is staged, not yet synced.

## 14. Kodi client

- GUI **3840x2160 @ 60 Hz**, refresh switching *on start/stop*; display values are
  `17 + index into modetest -c`.
- Boots **straight into the guide** (`lookandfeel.startupwindow = 10702`).
- Playlist refresh every 10 min. **Do not** toggle `pvr.iptvsimple` to force a reload — it wedges
  the player; wait for the timer or restart the box.

  **Reloading the guide — the only two triggers are the addon's own timer and a Kodi restart.**
  JSON-RPC cannot force one: `JSONRPC.Introspect` on namespace `PVR` lists
  `GetBroadcasts/GetChannels/GetProperties/GetClients/Scan/...` and nothing that re-imports, and
  `PVR.GetClients` reports `supportsepg: true` with `supportschannelscan: false`; namespace
  `Addons` exposes only `SetAddonEnabled` — the banned toggle. With SSH keys absent
  (2026-11-22: `ssh root@k5320.lan` → `Permission denied (publickey,password,keyboard-interactive)`)
  the usable lever was `System.Reboot`: the box went unreachable for ≥28 s and returned
  on the **same DHCP lease** with `PVR.GetProperties.available = true`. **Keys restored
  2026-11-29** (one `ssh-copy-id` with an out-of-band password; the password is recorded nowhere
  in the repo), so `ssh root@k5320.lan systemctl reboot` is a second, scriptable way to pull the
  same lever.
  The local `Epg*.db` under `/storage/.kodi/userdata/Database` is what a full rebuild deletes; the
  name is **`Epg16.db`, verified on the box 2026-11-29** (`ssh root@k5320.lan ls
  /storage/.kodi/userdata/Database`) — `reference.md:200` was right. `special://database` itself is
  not reachable over JSON-RPC (`Files.GetDirectory` → `Invalid params`).
- **Key-based ssh as root is the non-interactive path onto the box** (restored 2026-11-29: one
  `ssh-copy-id -i ~/.ssh/id_ed25519.pub root@k5320.lan`, password supplied out of band and
  recorded nowhere in the repo). Until then there was none — probed 2026-11-22: Kodi's `Files`
  namespace is `GetDirectory/GetFileDetails/GetSources/PrepareDownload/SetFileDetails` — no
  `Files.WriteFile`; Samba on 139/445 answers but requires SMB3 encryption
  (`SMB2_SESSION_FLAG_ENCRYPT_DATA`) while its negotiate response carries no encryption context, so
  `smbprotocol` cannot open a session (`cipher None`, `supports_encryption False`) and libcurl only
  speaks SMB1 (`curl: (7) Could not connect`). NFS `2049` is closed. Those probes stay as the
  record of why JSON-RPC, Samba and NFS could not carry files.
- A guide refresh is not a guide fix. Measured 2026-11-22: the box already held exactly what the
  server served (`/output/epg/Kodi` vs `PVR.GetBroadcasts`) — `#101` both to 11-25 06:34, `#301`
  both to 11-23 12:00, `#3192` both to 11-25 13:00 — and a restart changed nothing. Blank rows are
  **absent at the source**, not stale: `remap-epg.py` dry run proposes 0 rebinds / 0 unbinds for
  the 6 real ones (`#309`, `#311`, `#313`, `#317`, `#2941`, `#3192`); the other 9 are expired event
  slots (§7). Diagnose before refreshing.
- Keymap: `←`/`→` = channel down/up (there is no catchup, so step-back is useless).
- Audio stays **PCM** (HDMI sink is stereo `AE_DEVTYPE_PCM`; bitstreaming only breaks volume
  control).
- Only tags verified to exist in Kodi 21 belong in `advancedsettings.xml`; most blog-post tags do
  not.

## 15. Remote control is hardware, not software

The Vizio V505-H9 remote is **IR-only** (manual-verified), LibreELEC 12.2 has a libCEC 7.1.1
regression, and HDMI-CEC needs a Pulse-Eight/pico-cec adapter. Kore over the HTTP event server is
the only working input today.

## 16. The phone agent is a frozen copy, not the host's agent

`cline-telegram` runs `cline connect telegram` (CLI 3.0.74 on `node:24-slim`) on host networking,
hub pinned to `127.0.0.1:25464` because the host's own hub owns 25463. Its config is **its own
copy**, not the host's `~/.cline`:

- **The model is pinned in `cline-telegram/entrypoint.sh`** — `--provider cline --model
  cline-pass/deepseek-v4.1-flash-1017` — so it is visible in git and survives a re-seed. Before
  2026-11-07 it was resolved from the state volume and silently stayed on
  `cline-pass/glm-5.3-flash` while the host had moved to `deepseek-v4.1-flash-1017`: `entrypoint.sh`
  seeds with `cp -rn` (no-clobber) **once**, so the volume never follows the host.
- `cline-telegram/state/.cline/data/settings/providers.json` is a fallback only; it still records
  the seeded `glm-5.3-flash` and is rewritten with the resolved model whenever a session starts.
  `data/globalState.json`'s `actMode*ModelId` keys are ignored on this path.
- Proof after any change: `docker logs cline-telegram | grep 'connected as'` →
  `provider=cline model=cline-pass/deepseek-v4.1-flash-1017 tools=on`, and per session
  `grep 'session.create.start_session.begin' …/logs/hub-daemon.log` plus the `model` column of
  `…/data/db/sessions.db`. A **change only takes effect for sessions created after the restart**;
  send `/clear` in the chat to force one.
- **Its seeded MCP servers could never start; since 2026-11-29 the boot strips them.** The host's
  `cline_mcp_settings.json` carries host-only paths (`~/.nvm/versions/node/v24.18.1/bin/npx`;
  `--executablePath /usr/bin/google-chrome-stable`), neither of which exists in `node:24-slim`,
  and missing MCP servers fail silently — no log line, no error. `entrypoint.sh` now deletes
  `context7` and `chrome-devtools` from the container's own copy on every boot (`736f3c6`);
  after the restart the container's `mcpServers` is empty while
  `docker logs cline-telegram | grep 'connected as'` still reports
  `model=cline-pass/deepseek-v4.1-flash-1017 tools=on`. A phone-session MCP server must be
  installed into the image and re-added deliberately.
- Secrets ride in **argv** (`-k <bot token>`, MCP `--api-key`), so they are readable in
  `/proc/<pid>/cmdline`, `docker top` and the Engine-API inspect. Treat that output as sensitive.



