# Quint Verify

- Apply these rules when the user requests a Quint stateful / concurrency audit, or before opening a PR on complex stateful, async, sync/seed, derived-table, webhook, cache-sync, or multi-actor flows.
- Keep target repositories clean: write ephemeral `.qnt` models and live reproduction scripts under `/tmp/quint-verify/`. Never commit `.qnt` files or temporary repro scripts into the target repo unless the user explicitly asks.
- Grep all readers and writers (including pre-existing sibling writers) of every touched storage key, cache, or DB table across the repo, and mechanically split every `await` boundary into `start` -> `inFlight` -> `finish`. Never skip modeling a stateful writer just because it runs inside a single DB transaction.
- Model both concurrent interleavings and sequential multi-run state evolution (replays, upstream create/update/delete convergence, partial failure/cleanup) with invariants anchored to the reader's end-to-end contract against the source of truth.
- Never use trivial invariants (`true`, `1 == 1`), ignore dead actions (`0%` hit rate) or unreachable observations, waive a re-audit with prose after a later commit edits stateful code, or report a model violation as a confirmed bug without reproducing it live against the actual host code.
- Lowered `--max-samples < 500`, `--max-steps < 8`, or `--allow-dead-actions` runs are for debugging only and never count as final verification evidence.
