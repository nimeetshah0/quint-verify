# Quint Verify

[![CI](https://github.com/nimeetshah0/quint-verify/actions/workflows/ci.yml/badge.svg)](https://github.com/nimeetshah0/quint-verify/actions/workflows/ci.yml)

Zero-repo-bloat **pre-PR stateful, async I/O, and concurrency verification** powered by [Quint](https://quint.sh)'s native Rust simulator. Complements [`lean-driven-development`](https://github.com/nimeetshah0/lean-driven-development): Lean proves pure single-step business logic spec-first, while `quint-verify` audits multi-step stateful flows (async `await` races, sync/seed jobs, derived tables, idempotent reruns, webhooks, caches) post-implementation with zero checked-in `.qnt` files.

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

1. **Static Anti-Cheat Audit & `// @assumes` Extraction:** Parses `<spec.qnt>`, verifies state `var` declarations exist, auto-discovers native `invariant` / `observation` declarations (or non-pure `val` invariants for backwards compatibility), extracts `// @assumes <reason>` annotations directly above invariants, and rejects trivial checks (`true`, `x == x`, or constant expressions referencing no state `var`s).
2. **Typecheck (`quint typecheck`):** Catches type and effect errors before simulation.
3. **Dead-Action Coverage Check:** Runs `--mbt` simulation traces and tallies `mbt::actionTaken`; fails if any step action has `0` hits (unless `--allow-dead-actions` is passed for debugging).
4. **Observation Reachability Check:** Verifies every declared `observation` (or `--observations`) is reachable in simulation so safety invariants never pass vacuously.
5. **Single-Pass + Per-Invariant Simulation & Decoded Timelines:** Runs a fast single-pass multi-invariant check on Quint's Java-free Rust backend; on any violation, falls back per-invariant, decodes ITF JSON (`#bigint`, `#map`, `#set`), and prints a step-by-step state-diff timeline.
6. **Optional Exhaustive Check (`--exhaustive --verify-backend apalache|tlc|veil --verify-timeout 300`):** Runs `quint verify` with Apalache (symbolic SMT), TLC (explicit-state, Java 17+), or Veil (Lean 4 transition-system verifier), cleanly distinguishing `EXHAUSTIVE PASS`, `VIOLATED` (with trace), and `UNPROVED` (timeout or backend failure, never mislabeled as `VIOLATED`).
7. **Optional Trace Export (`--export-traces <dir> --n-traces <N>`):** Exports passing `--mbt` ITF traces for replaying against a real test DB on high-stakes flows.
8. **PR Summary & Honest Verdicts (`--markdown` / `--json`):** Prints `SAMPLED PASS` vs `EXHAUSTIVE PASS` vs `VIOLATED` vs `UNPROVED` (plus `(with assumptions)` when `// @assumes` is present), action coverage, observations, and the audited `HEAD` git commit SHA.

## Requirements

- **Python ≥ 3.9** (runs `bin/quint-verify` / `skills/quint-verify/scripts/quint-verify` → `quint_verify.py`)
- **Node ≥ 18 + [`@informalsystems/quint`](https://www.npmjs.com/package/@informalsystems/quint):**
  ```bash
  npm install -g @informalsystems/quint
  quint-verify doctor
  ```
- **Java 17+ (optional, for `--exhaustive --verify-backend tlc|apalache`):** Not required for the default Rust simulator (`quint-verify check`). Install via `brew install openjdk@17` (macOS) or your distro OpenJDK 17+ package (Linux) when you want exhaustive TLC/Apalache model checking.
- **Lean 4 / Lake (optional, for `--exhaustive --verify-backend veil`):** Required only for Veil's Lean-backed model checker.

## Harness Support Status

| Harness | Manifest | Notes |
| --- | --- | --- |
| Windsurf, Gemini CLI, etc. | `skills/quint-verify/` | Self-contained bundle via `npx skills add` |
| Cursor | `.cursor-plugin/plugin.json` | Native plugin manifest + self-contained skill |
| VS Code / GitHub Copilot | `.copilot-plugin/plugin.json` | Native plugin manifest + self-contained skill |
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

### Optional Companion: Quint LSP / KB MCP
For live Quint type diagnostics and documentation lookup in your editor/agent, see [`quint-co/quint-llm-kit`](https://github.com/quint-co/quint-llm-kit) (`quint-lsp` and `quint-kb` MCP servers).

## Quickstart

```bash
quint-verify doctor
quint-verify check /tmp/quint-verify/auth_cache.qnt --markdown
quint-verify check /tmp/quint-verify/auth_cache.qnt --invariants noLeak --observations proReached --max-samples 5000 --json
quint-verify check /tmp/quint-verify/billing.qnt --export-traces /tmp/quint-verify/traces --n-traces 50
quint-verify check /tmp/quint-verify/auth_cache.qnt --exhaustive --verify-backend tlc
```

## License

MIT © [Nimeet Shah](https://github.com/nimeetshah0)
