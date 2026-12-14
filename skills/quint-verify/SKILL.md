---
name: quint-verify
description: >-
  Use after implementing code or before opening a PR when changes involve async
  `await` boundaries, shared caches/DBs/storage, webhooks, retries, queues,
  account/session switches, or multi-tab/multi-worker concurrency. Do NOT use
  for pure single-step business math (use `lean-driven-development`), simple
  stateless CRUD, formatting, or visual/CSS/DOM layout. Runs ephemeral Quint
  models under `/tmp/quint-verify/` with zero checked-in `.qnt` bloat.
---

# Quint Verify (Pre-PR I/O & Concurrency Audit)

Model actual async/stateful code paths in [Quint](https://quint.sh), simulate thousands of interleavings and failure sequences via `quint-verify check`, and reproduce any model violations live against real code before opening a PR.

**Running the CLI:** use `quint-verify` if on `PATH`, otherwise `scripts/quint-verify` inside this skill's directory (next to this `SKILL.md`). Run `quint-verify doctor` if `quint` is missing.

## Step 1: Triage & Seam Inventory

Read the actual implementation files (handlers, listeners, stores, callers) and list:
1. **Shared mutable state:** DB tables, caches, storage keys, queues, outbound side effects (emails, charges), and module-level flags.
2. **Real interleaving seams:** every `await` boundary, callback, retry loop, or concurrent caller (two tabs, two workers, webhook + UI).
3. **Failure & chaos events:** duplicate delivery, out-of-order responses, network timeouts/errors, mid-flight crashes, account switch/sign-out.
4. **Safety invariants (2–5):** derive from ticket/domain guarantees (*"a free user never gets Pro fallback"*, *"duplicate webhooks never double-charge"*), **not** by rationalizing existing code guards.

## Step 2: Ephemeral Quint Model & Audit (`quint-verify check`)

Write `/tmp/quint-verify/<flow>.qnt` (**never** commit `.qnt` files into the target repo unless the user explicitly asks).
- Split multi-step async functions at real `await` boundaries (`start<Op>` adding to an `inFlight` set + `finish<Op>` completing later) so interleavings can occur mid-flight.
- Mirror the **actual** guards and overwrites in the code (including missing checks).
- Declare non-`pure` top-level `val` invariants referencing state `var`s (never `true` or constant expressions).
- Run `quint-verify check /tmp/quint-verify/<flow>.qnt --invariants inv1,inv2`.
- Fix any `[VIOLATION:dead_action]` (unreachable action) or `[VIOLATION:trivial_invariant]` before trusting results.

## Step 3: Live Reproduction (Mandatory Before Reporting a Bug)

If `quint-verify check` reports an invariant violation, treat the counterexample timeline as a **hypothesis**:
1. Write a short ephemeral repro script under `/tmp/quint-verify/` importing the real project code (with deferred Promises / test DB / mocked transport) and replay the exact failing interleaving.
2. **Only report bugs that reproduce live** against the actual code (cite `file:line`, timeline, and live output). If the real code already prevents the sequence via a guard omitted from the model, update `/tmp/quint-verify/<flow>.qnt` and re-run Step 2.

## Step 4: Fix, Re-Verify, & Clean Up

1. Fix confirmed bugs in the project code.
2. Update `/tmp/quint-verify/<flow>.qnt` to match the fixed guards and run `quint-verify check /tmp/quint-verify/<flow>.qnt --markdown` until all invariants pass with 0 dead actions.
3. Add targeted regression tests to the repo's existing test suite only for bugs you actually fixed. Leave zero `.qnt` or temporary repro files in the repo.

## Evidence Rules

- Lowered `--max-samples < 500`, `--max-steps < 8`, or `--allow-dead-actions` are for local debugging only and never count as final PR evidence.
- Add `--exhaustive` when Java 17+ is available and bounded Apalache verification is needed.
