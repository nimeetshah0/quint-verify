# Quint Verify

- Apply these rules when the user requests a Quint I/O / concurrency audit, or before opening a PR on complex stateful, async, webhook, cache-sync, or multi-actor flows.
- Keep target repositories clean: write ephemeral `.qnt` models and live reproduction scripts under `/tmp/quint-verify/`. Never commit `.qnt` files or temporary repro scripts into the target repo unless the user explicitly asks.
- Model real `await` boundaries, storage/cache writes, retries, duplicate/out-of-order deliveries, and concurrent callers faithfully — never collapse multi-step async functions into one atomic action.
- Never use trivial invariants (`true`, `1 == 1`), ignore dead actions (`0%` hit rate), or report a model violation as a confirmed bug without reproducing it live against the actual host code.
- Lowered `--max-samples < 500` or `--allow-dead-actions` runs are for debugging only and never count as final verification evidence.
