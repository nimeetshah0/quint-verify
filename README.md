# Quint Verify

[![CI](https://github.com/nimeetshah0/quint-verify/actions/workflows/ci.yml/badge.svg)](https://github.com/nimeetshah0/quint-verify/actions/workflows/ci.yml)

Zero-repo-bloat **pre-PR I/O, state-machine, and concurrency verification** powered by [Quint](https://quint.sh)'s native Rust simulator. Complements [`lean-driven-development`](https://github.com/nimeetshah0/lean-driven-development): Lean proves pure single-step business logic spec-first, while `quint-verify` audits stateful/async I/O code post-implementation with zero checked-in `.qnt` files.

## Pre-PR Audit Workflow

```mermaid
flowchart TD
    A["Implementation ready for PR"] --> B{"Async awaits, shared caches/DBs, retries, webhooks, or multi-actor races?"}
    B -- "No (pure math -> LDD; UI -> Playwright; simple CRUD -> unit test)" --> C["Skip Quint; use LDD or standard tests"]
    B -- "Yes" --> D["Inventory shared state, await seams, chaos events & safety invariants"]
    D --> E["Write ephemeral /tmp/quint-verify/<flow>.qnt"]
    E --> F["Run quint-verify check (typecheck + audit + coverage + 3,000 traces)"]
    F --> G{"All invariants pass & 0 dead actions?"}
    G -- "Dead action / trivial inv" --> E
    G -- "Invariant violated" --> H["Reproduce counterexample live against real code in /tmp"]
    H --> I{"Confirmed real bug?"}
    I -- "Model missed a real guard" --> E
    I -- "Yes" --> J["Fix bug + add targeted regression test in repo"]
    J --> E
    G -- "Pass" --> K["Open PR with --markdown summary (0 .qnt files in repo)"]
```

## What `quint-verify check` Does

1. **Static Anti-Cheat Audit:** Parses `<spec.qnt>`, verifies state `var` declarations exist, auto-discovers (or validates `--invariants`), and rejects trivial invariants (`true`, `x == x`, or constant expressions that don't reference state `var`s).
2. **Typecheck (`quint typecheck`):** Catches type and effect errors before simulation.
3. **Dead-Action Coverage Check:** Runs `--mbt` simulation traces and tallies `mbt::actionTaken`; fails if any step action has `0` hits (unless `--allow-dead-actions` is passed for debugging).
4. **Per-Invariant Simulation & Decoded Timelines:** Runs 3,000 traces per invariant on Quint's Java-free Rust backend, decodes ITF JSON (`#bigint`, `#map`, `#set`) on any violation, and prints a concise step-by-step state-diff timeline.
5. **Optional Exhaustive Check (`--exhaustive`):** Runs `quint verify` (Apalache/Z3) when Java 17+ is installed.
6. **PR Summary (`--markdown`):** Prints a copy-pasteable audit table of action coverage and invariant statuses.

## Requirements

- **Python ≥ 3.9** (runs `bin/quint-verify` / `skills/quint-verify/scripts/quint-verify` → `quint_verify.py`)
- **Node ≥ 18 + [`@informalsystems/quint`](https://www.npmjs.com/package/@informalsystems/quint):**
  ```bash
  npm install -g @informalsystems/quint
  quint-verify doctor
  ```
- **Java 17+:** **Not required** for the default Rust simulator (`quint-verify check`). Only needed if you pass `--exhaustive`.

## Harness Support Status

| Harness | Manifest | Notes |
| --- | --- | --- |
| Cursor, Windsurf, Gemini CLI, etc. | `skills/quint-verify/` | Self-contained bundle via `npx skills add` |
| Antigravity | `plugin.json`, `rules/AGENTS.md` | Tested locally |
| Claude Code | `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` | Manifest & skills included |
| OpenAI Codex | `.codex-plugin/plugin.json`, `.agents/plugins/marketplace.json` | Manifest & skills included |

Where `quint-verify` is not on `PATH`, call `<skill-dir>/scripts/quint-verify` (or `<plugin-root>/bin/quint-verify`).

## Install

### Any Agent (`npx skills` — Cursor, Windsurf, Gemini CLI, Claude Code, Codex)
```bash
npx skills add nimeetshah0/quint-verify
```

### Claude Code
```bash
claude plugin marketplace add nimeetshah0/quint-verify
claude plugin install quint-verify@quint-verify
```

### OpenAI Codex
```bash
git clone https://github.com/nimeetshah0/quint-verify
codex plugin marketplace add ./quint-verify
```

### Antigravity
Install into `~/.gemini/config/plugins/quint-verify/` (or run `agy plugin install https://github.com/nimeetshah0/quint-verify`).

## Quickstart

```bash
quint-verify doctor
quint-verify check /tmp/quint-verify/auth_cache.qnt --markdown
quint-verify check /tmp/quint-verify/auth_cache.qnt --invariants noLeak --max-samples 5000 --json
```

## License

MIT © [Nimeet Shah](https://github.com/nimeetshah0)
