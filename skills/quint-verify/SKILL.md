---
name: quint-verify
description: >-
  Use after implementing code or before opening a PR when changes involve async
  `await` boundaries, shared caches/DBs/storage, sync/seed jobs, derived
  tables/projections, idempotent reruns, webhooks, retries, queues,
  account/session switches, or multi-tab/multi-worker concurrency. Do NOT use
  for pure single-step business math (use `lean-driven-development`), simple
  stateless CRUD, formatting, or visual/CSS/DOM layout. Runs ephemeral Quint
  models under `/tmp/quint-verify/` with zero checked-in `.qnt` bloat.
---

# Quint Verify (Pre-PR Stateful & Concurrency Audit)

Model actual stateful/async code paths in [Quint](https://quint.sh), simulate thousands of interleavings and sequential run sequences via `quint-verify check`, and reproduce any model violations live before opening a PR.

**Running the CLI:** use `quint-verify` if on `PATH`, otherwise `scripts/quint-verify` inside this skill's directory. Run `quint-verify doctor` if `quint` is missing.

## Step 1: Triage & Seam Inventory

Read the implementation and **grep every reader & writer** of each touched DB table, cache, or storage key across the repo — **including pre-existing sibling writers on `main`**. If the diff calls an external API/service and this repo only holds a mock or in-memory stand-in, **inspect the real backend write path or API contract** before modeling (never trust a local fake for server side effects). Never skip a writer just because it runs in one DB transaction (transactions prevent torn reads, *not* stale/orphan rows, non-idempotent reruns, or convergence bugs). Model:
1. **Shared mutable state & source of truth:** authoritative upstream state, DB tables/projections, caches, outbound side effects, and module-level flags.
2. **All 4 failure classes (concurrent AND sequential across runs):**
   - *Interleavings:* split **every `await` boundary** into `start<Op>` -> `inFlight` -> `finish<Op>`; include out-of-order responses and multi-tab/multi-worker callers.
   - *Replays:* duplicate deliveries or retried jobs with identical inputs.
   - *Upstream CRUD drift:* source records created, updated, or deleted/revoked between sequential runs — downstream copies/readers must converge with no orphans or stale rows.
   - *Partial failures & lifecycle resets:* mid-flight crashes, cancellations, sign-outs.
3. **Harm-based invariants, assumptions & code coverage:** anchor `invariant`s to **real user/data harm** on the reader's end-to-end contract (stale overwrite, lost update, double charge, orphaned route), not internal control-flow guards. Annotate any excluded case or timing slack with `// @assumes <reason>` directly above the `invariant` (surfaced in `--markdown`). Add 1–2 `observation` reachability witnesses, and record a **Code-to-Model Coverage Ledger** mapping every state-mutating branch, `await`, and cleanup/reset path to a Quint action or `unmodeled (<reason>)`.

## Step 2: Ephemeral Quint Model & Audit (`quint-verify check`)

Write `/tmp/quint-verify/<flow>.qnt` (**never** commit `.qnt` files into the target repo unless explicitly asked).
- Mirror **actual** guards and overwrites (including missing checks). See [quint-pitfalls.md](references/quint-pitfalls.md) on syntax/type errors.
- Run `quint-verify check /tmp/quint-verify/<flow>.qnt --markdown` (or add `--export-traces /tmp/quint-verify/traces --n-traces 50` for high-stakes flows like billing/ledgers to replay against a test DB).
- Fix any `[VIOLATION:dead_action]`, `[VIOLATION:unreachable_observation]`, or `[VIOLATION:trivial_invariant]` before trusting results.
- On the final pre-PR pass for small models, run `--exhaustive --verify-backend tlc` (if Java 17+ is available) or `--verify-backend veil` (if Lean 4 is available).

## Step 3: Live Reproduction (Mandatory Before Reporting a Bug)

Treat any invariant violation as a **hypothesis**:
1. Write a short ephemeral repro script under `/tmp/quint-verify/` importing the real project code and replay the exact failing sequence.
2. **Only report bugs that reproduce live AND cause real harm** (data loss, wrong permission, corrupt state — cite `file:line`, timeline, and live output). If the sequence replays but ends in a harmless state (e.g., client and server already match), tighten the invariant around actual harm and re-run Step 2.

## Step 4: Fix, Re-Verify, & Clean Up

1. Fix confirmed bugs in project code and add targeted regression tests only for bugs you actually fixed.
2. Update `/tmp/quint-verify/<flow>.qnt`, re-run `quint-verify check ... --markdown` until all invariants pass and observations are reached with 0 dead actions, and include the **Code-to-Model Coverage Ledger** in the PR summary. Leave zero `.qnt` or repro files in the repo.

## Evidence Rules

- **Audit freshness (no prose waivers):** `--markdown` stamps the audited `HEAD` commit SHA; any later commit — including product/review decision reworks in surrounding wiring — invalidates the prior audit and requires a fresh `quint-verify check` run.
- **Honest verdicts:** `SAMPLED PASS` is randomized simulation, not an exhaustive proof; never report `UNPROVED` as `PASS` or `VIOLATED`.
- Lowered `--max-samples < 500`, `--max-steps < 8`, or `--allow-dead-actions` are for debugging only and never count as final PR evidence.
