# Documentation

Engineering docs for the iptv-stack. Terse and factual: **no session logs, no
narrative history**. Decisions live in `../adr/`, current state lives in `plan.md`.

| Doc | Answers |
|---|---|
| [scope.md](scope.md) | The rewrite contract: every deliverable (including done ones), non-goals, gates, current position |
| [platform.md](platform.md) | What Dispatcharr 0.30.0 already gives us - REST API, plugin system, event bus, plugin store |
| [architecture.md](architecture.md) | What we are building, and where each kind of code is allowed to live |
| [inventory.md](inventory.md) | What existed at the legacy tag: line counts, disposition, old -> new mapping |
| [invariants.md](invariants.md) | Provider / EPG / client facts that survive any rewrite |
| [plan.md](plan.md) | Phases, exit criteria, live status, rollback |
| [../adr/](../adr/) | One file per decision, with the reason - not just the change |

## Rules

1. One fact, one place. Link instead of repeating.
2. Any claim about provider or platform behaviour carries its proof: the command, the
   `file:line`, or the API response that shows it.
3. No credentials, tokens, or provider URLs containing user/pass - in any doc, ever.
4. A new decision -> a new ADR. `plan.md` status is the only section expected to change weekly.
5. When code and docs disagree, the code is wrong or the doc gets fixed. There is no third state.
