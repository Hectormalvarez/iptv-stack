# 0003 — Store-plugin adoption outcome: adopt three, reject three on evidence

- **Status:** accepted
- **Date:** 2026-11-30
- **Implements:** Phase 3 of `docs/plan.md` (candidate-by-candidate adoption)

## Context

Phase 3 set out to replace the remaining script mechanics with store plugins. Every candidate
was read before being enabled (they run with DB access), then installed, configured and — where
adopted — gated against the parity baseline. The outcome per candidate, with the evidence that
decided it:

| Candidate | Outcome | Deciding evidence |
|---|---|---|
| `epg-janitor` 1.26.2971931 | **Adopted** | scope guards work (`No Guide` ignored, dummy parking untouchable); heal wrote 26 same-source fixes ≥95 confidence; coverage 92→95 % |
| `stream-mapparr` 1.26.3221213 | **Adopted** | add-only mode + `m3u_refresh` hook replaces the cron; script's dry-run proposed 0 backups (fixed point); 509 channels ≥2 sources unchanged |
| `lineuparr` 1.26.3052143 | **Adopted, dry-run only** | writes numbers to `ChannelOverride.channel_number`; empty-diff gate currently blocked by 27 duplicate-name pairs (see below) |
| `underfed` 0.9.2 | **Rejected** | hard dependency on the reservoarr telemetry daemon (not installed), needs an API key, switches sources over the REST API — can promote a stream to `order=0` |
| `event-channel-managarr` 1.26.3111512 | **Rejected** | date-driven hide/show; our event names carry fixtures, not dates; never writes `ChannelOverride.name`, which is what the label job maintains |
| `iptv-checker` 1.26.3121307 | **Rejected, disabled** | probes raw provider URLs (`plugin.py:2636`) bypassing the proxy; a stream it marked DEAD served a real 53.9 KB frame through the proxy; direct hits risk the Cloudflare ban |

## Decision

- The three adopted plugins run as configured in `plan.md` Phase 3; `iptv-checker` stays
  deployed but disabled.
- Probing, EPG-binding policy, event-slot labelling and profile construction remain **ours** —
  they move into the `kodi-lineup` plugin in Phase 4, not back into cron scripts.
- The audit/apply script pair and `remap-epg.py` / `label-event-slots.py` (+ their crons) stay
  until their `kodi-lineup` actions exist and pass their own dry-run gates.
- A store plugin becomes re-eligible when a release fixes its disqualifier (e.g. an
  iptv-checker that probes proxy paths; an underfed that runs without reservoarr). Re-check at
  plugin-update time, not on a schedule.

## Consequences

- The repo keeps ~5 scripts (~1,200 lines) until Phase 4 absorbs them; the store now carries the
  generic recurring mechanics (EPG healing, backup maintenance).
- Third-party code runs with DB access inside Dispatcharr: every update re-reads the source and
  re-checks the invariant conflicts before enabling.
- `dispatcharr/data/plugins/` is runtime state (gitignored) — `deploy-plugins.sh` with pinned
  versions + registry checksums is the reproducible path, and local plugins deploy from
  `dispatcharr-plugins/` by copy.
