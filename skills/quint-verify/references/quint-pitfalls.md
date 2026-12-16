# Quint Modeling Pitfalls & Quick Reference

Use this cheat sheet when writing ephemeral `/tmp/quint-verify/*.qnt` models.

## 1. Parenthesize Boolean Expressions with `'=`
Quint parses `x' = a or b` as `(x' = a) or b` (`[QNT200]`).
- Wrong: `leaked' = leaked or (activeUser == "bob" and u == "alice")`
- Right: `leaked' = (leaked or (activeUser == "bob" and u == "alice"))`

## 2. Delayed Assignment & Unchanged State Vars
Every `action` in an `all { ... }` block must assign `v' = ...` for **every** `var` in the module (`=` defines a local `val`; `==` compares; `'=` sets next state).
- Wrong: omitting `cache' = cache` in an error branch (Quint errors on missing frame).
- Right: include `cache' = cache` (or use helper actions that assign all `var`s).

## 3. Guard `nondet` & Keep Domains Small
`nondet x = S.oneOf()` fails at runtime if `S` is empty, and large domains slow down search.
- Wrong: `nondet u = inFlight.oneOf()` without checking emptiness.
- Right: `all { inFlight.size() > 0, nondet u = inFlight.oneOf(), ... }` with small finite sets (e.g., `Set("alice", "bob")`, 2 tabs).

## 4. Native `invariant`, `observation` & `// @assumes` (Quint >= 0.34)
Declare safety properties with `invariant` and happy-path reachability milestones with `observation` so invariants never pass vacuously. If an invariant intentionally excludes a known edge case or timing window, annotate it with `// @assumes` directly above the declaration so `--markdown` and `--json` surface the caveat:
- `// @assumes excludes same-value ABA recycle (no backend version field)`
- `invariant noCrossAccountLeak = not(leaked)`
- `observation proCachePopulated = (activeUser == "alice" and cacheUser == "alice")`

## 5. Prefer State Invariants Over Temporal Formulas
For async `await` seams, caches, and webhooks, model mid-flight state in `var`s and check state `invariant`s + `observation`s rather than `always` / `eventually` temporal operators.

## 6. Safe Map, Set, & Record Operations
- Map lookup: guard with `k.in(m.keys())` before `m.get(k)`.
- Set updates: `s.union(Set(x))` and `s.exclude(Set(x))`.
- Record updates: `{ ...rec, status: "paid" }`.

## 7. Optional Companion MCPs
For interactive Quint LSP diagnostics or doc search in your IDE, see [`quint-co/quint-llm-kit`](https://github.com/quint-co/quint-llm-kit) (`quint-lsp` and `quint-kb` MCP servers).
