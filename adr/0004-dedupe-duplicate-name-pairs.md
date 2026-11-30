# 0004 — De-duplicate the profile: disable the twin's membership and move it out of the group

- **Status:** accepted (user-approved 2026-11-30)
- **Date:** 2026-11-30
- **Implements:** the first `kodi-lineup` decision; unblocks lineuparr's empty-diff gate

## Context

The curated profile contained **27 pairs of channels with identical names inside the same
group** — the provider lists a channel twice and the bulk import kept both (same streams, same
`last_seen`). Duplicate names make any (name, group)-keyed tool ambiguous: lineuparr's dry run
proposed renumbering the *wrong* twin (e.g. moving the curated NBA TV off #322), and after
de-duplicating the export file the residual was still 12 updates, because the lookup walks
*channels*, not memberships.

## Decision

- Keep rule: the twin with the **lowest channel_number** wins (ties by lower channel id).
- The other twin's **profile membership is disabled** — it leaves the client playlist, nothing
  is deleted.
- The twin channel also **moves to the `Removed Duplicates` group**: a disabled membership
  alone is not enough, because the channel still sits in the Kodi group and name+group lookups
  (lineuparr, any name-keyed tool) still collide with the kept channel.
- Implemented as `kodi-lineup` actions `dedupe_report` (dry run), `dedupe_apply`,
  `dedupe_cleanup` — the report always runs first and the CSVs land in `/data/exports/`.

## Result (verified 2026-11-30)

- Profile: 1,680 → **1,653 members**; 27 disabled twins in `Removed Duplicates`; nothing
  deleted; every guide number unchanged.
- lineuparr dry run: **0 created, 0 updated, 1,653 unchanged** — the empty-diff gate passed.
- Coverage displays 94 % (38 of 759) instead of 95 % (38 of 784): the same 38 blank channels
  over a denominator that shrank by the 27 removed twins. Not a regression.

## Consequences

- The twins sit under `Removed Duplicates` in the full playlist — a cosmetic change for
  Jellyfin's channel browse, and a real one only for channels that were duplicates anyway.
- Reversibility: re-enable a membership and move the channel back into its group.
- Name-keyed tooling (lineuparr, future kodi-lineup actions) may now treat (group, name) as a
  unique key — a property the generator and the policy code are allowed to rely on. The
  generator keeps its duplicate guard as a tripwire: any new duplicate fails the export loudly.
