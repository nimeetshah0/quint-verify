#!/usr/bin/env python3
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


def fail(msg: str, code: int = 1) -> int:
    print(f"quint-verify: error: {msg}", file=sys.stderr)
    return code


def resolve_quint_binary(explicit: Optional[str] = None, probe_cwd: Optional[Path] = None) -> Optional[str]:
    home = Path.home()
    asdf_dir = Path(os.environ.get("ASDF_DATA_DIR", str(home / ".asdf")))
    candidates: List[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_bin = os.environ.get("QUINT_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which_quint = shutil.which("quint")
    if which_quint:
        candidates.append(Path(which_quint))
    if probe_cwd:
        candidates.append(probe_cwd / "node_modules" / ".bin" / "quint")
    candidates.extend(
        [
            Path.cwd() / "node_modules" / ".bin" / "quint",
            Path("/opt/homebrew/bin/quint"),
            Path("/usr/local/bin/quint"),
            asdf_dir / "shims" / "quint",
            home / ".local" / "share" / "mise" / "shims" / "quint",
            home / ".volta" / "bin" / "quint",
        ]
    )
    seen: Set[Path] = set()
    for cand in candidates:
        if cand in seen:
            continue
        seen.add(cand)
        if cand.exists() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def resolve_java_binary() -> Optional[str]:
    which_java = shutil.which("java")
    if not which_java:
        return None
    try:
        res = subprocess.run(
            [which_java, "-version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
        )
        if res.returncode == 0:
            return which_java
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def strip_quint_comments(source: str) -> str:
    out: List[str] = []
    i = 0
    n = len(source)
    in_str = False
    in_line_comment = False
    in_block_comment = False
    while i < n:
        ch = source[i]
        two = source[i : i + 2]
        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                out.append(ch)
            i += 1
            continue
        if in_block_comment:
            if two == "*/":
                in_block_comment = False
                i += 2
            else:
                if ch == "\n":
                    out.append("\n")
                i += 1
            continue
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(source[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if two == "//":
            in_line_comment = True
            i += 2
            continue
        if two == "/*":
            in_block_comment = True
            i += 2
            continue
        if ch == '"':
            in_str = True
        out.append(ch)
        i += 1
    return "".join(out)


def find_balanced_block(text: str, open_brace_idx: int) -> Tuple[str, int]:
    depth = 0
    in_str = False
    i = open_brace_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if in_str:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[open_brace_idx + 1 : i], i + 1
        i += 1
    return text[open_brace_idx + 1 :], n


def extract_balanced_parens(text: str, open_idx: int) -> Tuple[str, int]:
    depth = 0
    in_str = False
    i = open_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if in_str:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return text[open_idx + 1 : i], i + 1
        i += 1
    return text[open_idx + 1 :], n


def brace_depth_at_offsets(text: str) -> List[int]:
    depths: List[int] = []
    depth = 0
    in_str = False
    i = 0
    n = len(text)
    while i < n:
        depths.append(depth)
        ch = text[i]
        if in_str:
            if ch == "\\" and i + 1 < n:
                depths.append(depth)
                i += 2
                continue
            if ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth = max(0, depth - 1)
        i += 1
    return depths


def parse_quint_spec(source: str) -> Dict[str, Any]:
    cleaned = strip_quint_comments(source)
    depths = brace_depth_at_offsets(cleaned)
    vars_found = re.findall(r"^\s*var\s+([A-Za-z_][A-Za-z0-9_]*)\s*:", cleaned, flags=re.MULTILINE)
    var_set = set(vars_found)

    # Extract only module-level (brace depth == 1) val/def/action declarations.
    decl_pat = re.compile(
        r"^\s*(pure\s+)?(val|def|action)\s+([A-Za-z_][A-Za-z0-9_]*)\b([^\n=]*?)\s*=\s*",
        flags=re.MULTILINE,
    )
    matches = [m for m in decl_pat.finditer(cleaned) if m.start() < len(depths) and depths[m.start()] == 1]
    vals: Dict[str, Dict[str, Any]] = {}
    defs: Dict[str, str] = {}
    actions: List[str] = []
    step_body = ""

    for idx, m in enumerate(matches):
        is_pure = bool(m.group(1))
        kind = m.group(2)
        name = m.group(3)
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(cleaned)
        body = cleaned[start:end].strip()
        # Trim trailing module closing brace if this is the last declaration.
        if idx == len(matches) - 1 and body.endswith("}"):
            # Remove outer module closing `}` only if braces are unbalanced with extra `}`.
            opens = body.count("{")
            closes = body.count("}")
            if closes > opens:
                body = body[: body.rfind("}")].strip()

        if kind == "val":
            vals[name] = {"pure": is_pure, "body": body}
        elif kind == "def":
            defs[name] = body
        elif kind == "action":
            if name == "step":
                step_body = body
            elif name != "init":
                actions.append(name)

    step_actions: List[str] = []
    if step_body:
        any_m = re.search(r"\bany\s*\{", step_body)
        if any_m:
            block, _ = find_balanced_block(step_body, any_m.end() - 1)
            for item in block.split(","):
                tok = item.strip()
                m_call = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)", tok)
                if m_call:
                    cand = m_call.group(1)
                    if cand not in step_actions:
                        step_actions.append(cand)
    if not step_actions:
        step_actions = actions

    return {
        "vars": vars_found,
        "varSet": var_set,
        "vals": vals,
        "defs": defs,
        "stepActions": step_actions,
    }


def expr_depends_on_var(
    expr_body: str,
    var_set: Set[str],
    vals: Dict[str, Dict[str, Any]],
    defs: Dict[str, str],
    visited: Optional[Set[str]] = None,
) -> bool:
    if visited is None:
        visited = set()
    tokens = set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\b", expr_body))
    if tokens & var_set:
        return True
    for tok in tokens:
        if tok in visited:
            continue
        if tok in vals:
            visited.add(tok)
            if expr_depends_on_var(vals[tok]["body"], var_set, vals, defs, visited):
                return True
        elif tok in defs:
            visited.add(tok)
            if expr_depends_on_var(defs[tok], var_set, vals, defs, visited):
                return True
    return False


def is_trivial_invariant_body(body: str) -> Optional[str]:
    compact = re.sub(r"\s+", "", body)
    while compact.startswith("(") and compact.endswith(")"):
        inner, end_idx = extract_balanced_parens(compact, 0)
        if end_idx == len(compact):
            compact = inner
        else:
            break
    if compact in {"true", "not(false)"}:
        return f"Invariant evaluates to constant `{body.strip()}`"
    eq_m = re.match(r"^([A-Za-z0-9_.\"'()]+)==([A-Za-z0-9_.\"'()]+)$", compact)
    if eq_m and eq_m.group(1) == eq_m.group(2):
        return f"Invariant is a reflexive tautology `{eq_m.group(1)} == {eq_m.group(2)}`"
    return None


def audit_spec_and_select_invariants(
    parsed: Dict[str, Any], requested_invs: Optional[List[str]]
) -> Tuple[List[str], List[Dict[str, str]]]:
    violations: List[Dict[str, str]] = []
    var_set: Set[str] = parsed["varSet"]
    vals: Dict[str, Dict[str, Any]] = parsed["vals"]
    defs: Dict[str, str] = parsed["defs"]

    if not var_set:
        violations.append(
            {
                "kind": "no_state_vars",
                "decl": "<module>",
                "detail": "Spec declares no `var` state variables; Quint models must track stateful variables.",
            }
        )

    selected: List[str] = []
    if requested_invs:
        selected = requested_invs
    else:
        for name, info in vals.items():
            if not info["pure"] and expr_depends_on_var(info["body"], var_set, vals, defs):
                selected.append(name)

    if not selected:
        violations.append(
            {
                "kind": "no_invariants",
                "decl": "<module>",
                "detail": "No state-dependent invariants found (declare a non-pure `val` or pass `--invariants`).",
            }
        )
        return [], violations

    for inv in selected:
        if inv not in vals:
            violations.append(
                {
                    "kind": "missing_invariant",
                    "decl": inv,
                    "detail": f"Invariant `{inv}` is not declared as a top-level `val` in the spec.",
                }
            )
            continue
        info = vals[inv]
        trivial_msg = is_trivial_invariant_body(info["body"])
        if trivial_msg:
            violations.append({"kind": "trivial_invariant", "decl": inv, "detail": trivial_msg})
            continue
        if not expr_depends_on_var(info["body"], var_set, vals, defs):
            violations.append(
                {
                    "kind": "trivial_invariant",
                    "decl": inv,
                    "detail": f"Invariant `{inv}` does not reference any state `var` (constant/vacuous check).",
                }
            )

    return selected, violations


def decode_itf(val: Any) -> Any:
    if val is None or not isinstance(val, (dict, list)):
        return val
    if isinstance(val, list):
        return [decode_itf(v) for v in val]
    if "#bigint" in val:
        try:
            return int(val["#bigint"])
        except (TypeError, ValueError):
            return val["#bigint"]
    if "#set" in val:
        return [decode_itf(v) for v in val["#set"]]
    if "#tup" in val:
        return [decode_itf(v) for v in val["#tup"]]
    if "#map" in val:
        out: Dict[str, Any] = {}
        for pair in val["#map"]:
            if isinstance(pair, list) and len(pair) == 2:
                k = decode_itf(pair[0])
                out[str(k)] = decode_itf(pair[1])
        return out
    return {k: decode_itf(v) for k, v in val.items()}


def format_nondet_picks(picks: Any) -> str:
    if not isinstance(picks, dict):
        return ""
    parts: List[str] = []
    for k, v in sorted(picks.items()):
        if isinstance(v, dict) and v.get("tag") == "None":
            continue
        if isinstance(v, dict) and v.get("tag") == "Some":
            parts.append(f"{k}={json.dumps(v.get('value'), separators=(',', ':'))}")
        else:
            parts.append(f"{k}={json.dumps(v, separators=(',', ':'))}")
    return ", ".join(parts)


def format_itf_timeline(itf_path: Path) -> List[str]:
    raw = json.loads(itf_path.read_text(encoding="utf-8"))
    states = [decode_itf(s) for s in raw.get("states", [])]
    if not states:
        return []

    ignored_keys = {"#meta", "mbt::actionTaken", "mbt::nondetPicks"}
    lines: List[str] = []
    prev = states[0]
    for idx in range(1, len(states)):
        cur = states[idx]
        action = cur.get("mbt::actionTaken", "step")
        picks_str = format_nondet_picks(cur.get("mbt::nondetPicks"))
        if not picks_str and isinstance(cur.get("lastStep"), dict):
            ls = cur["lastStep"]
            picks_str = ", ".join(
                f"{k}={json.dumps(v, separators=(',', ':'))}"
                for k, v in ls.items()
                if k != "op" and v not in ("", 0)
            )
        diffs: List[str] = []
        for k in sorted(cur.keys()):
            if k in ignored_keys or k == "lastStep":
                continue
            if cur[k] != prev.get(k):
                diffs.append(f"{k}={json.dumps(cur[k], separators=(',', ':'))}")
        header = f"step #{idx}: {action}({picks_str})" if picks_str else f"step #{idx}: {action}()"
        diff_txt = "; ".join(diffs) if diffs else "(no state change)"
        lines.append(f"  {header} -> {diff_txt}")
        prev = cur
    return lines


def run_subprocess(cmd: List[str], cwd: Path, timeout: float) -> Tuple[int, str, str, bool]:
    try:
        res = subprocess.run(
            cmd,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
        )
        return res.returncode, res.stdout, res.stderr, False
    except subprocess.TimeoutExpired:
        return 124, "", f"Command timed out after {timeout:g}s: {' '.join(cmd)}", True


def cmd_doctor(args: argparse.Namespace) -> int:
    quint_bin = resolve_quint_binary(args.quint_bin)
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    print(f"Python: {py_ver} ({sys.executable})")
    if not quint_bin:
        print("Quint:  NOT FOUND", file=sys.stderr)
        print("Install Quint: npm install -g @informalsystems/quint", file=sys.stderr)
        return 1

    rc, out, err, timed_out = run_subprocess([quint_bin, "--version"], cwd=Path.cwd(), timeout=15.0)
    if timed_out or rc != 0:
        print(f"Quint:  ERROR ({quint_bin}): {(err or out).strip()}", file=sys.stderr)
        return 1
    print(f"Quint:  {out.strip()} ({quint_bin})")

    java_bin = resolve_java_binary()
    if java_bin:
        print(f"Java:   available ({java_bin}; `--exhaustive` Apalache mode enabled)")
    else:
        print("Java:   not found (optional; default Rust simulator works without Java, `--exhaustive` disabled)")
    return 0


def format_pr_markdown(
    spec_label: str,
    cov_traces: int,
    max_samples: int,
    max_steps: int,
    action_counts: Dict[str, int],
    dead_actions: List[str],
    inv_results: List[Dict[str, Any]],
    exhaustive: bool,
) -> str:
    cov_summary = ", ".join(f"`{k}`={v}" for k, v in action_counts.items()) or "none"
    dead_note = f"0 dead actions" if not dead_actions else f"{len(dead_actions)} dead ({', '.join(dead_actions)})"
    lines = [
        "### Quint I/O & Concurrency Audit Summary",
        "",
        f"- **Model:** `{spec_label}`",
        f"- **Simulation Config:** `{max_samples}` samples/invariant, `{max_steps}` max steps (`{cov_traces}` coverage traces)",
        f"- **Action Coverage:** {dead_note} ({cov_summary})",
        f"- **Exhaustive (`quint verify`):** {'enabled' if exhaustive else 'skipped (Rust simulation mode)'}",
        "",
        "| Invariant | Status | Notes |",
        "| --- | --- | --- |",
    ]
    for item in inv_results:
        status = "PASS" if item["ok"] else "VIOLATED"
        note = item.get("note", "0 violations")
        lines.append(f"| `{item['name']}` | {status} | {note} |")
    return "\n".join(lines)


def cmd_check(args: argparse.Namespace) -> int:
    spec_path = Path(args.spec).resolve()
    if not spec_path.exists() or not spec_path.is_file():
        return fail(f"Spec file not found: {spec_path}")

    quint_bin = resolve_quint_binary(args.quint_bin, probe_cwd=spec_path.parent)
    if not quint_bin:
        return fail("`quint` CLI not found. Install with `npm install -g @informalsystems/quint` or set `QUINT_BIN`.")

    if args.exhaustive and not resolve_java_binary():
        return fail("`--exhaustive` requires Java 17+ (`quint verify` uses Apalache). Omit `--exhaustive` for Java-free Rust simulation.")

    json_mode = bool(args.json)
    log_stream = sys.stderr if json_mode else sys.stdout

    if args.max_samples < 500:
        print(
            f"[WARN] `--max-samples {args.max_samples}` is below 500; use >= 500 (default 3000) for final PR evidence.",
            file=sys.stderr,
        )
    if args.max_steps < 8:
        print(
            f"[WARN] `--max-steps {args.max_steps}` is below 8; multi-step races may be missed.",
            file=sys.stderr,
        )
    if args.allow_dead_actions:
        print("[WARN] `--allow-dead-actions` enabled (debug mode; never treat as final evidence).", file=sys.stderr)

    source = spec_path.read_text(encoding="utf-8")
    parsed = parse_quint_spec(source)
    requested_invs = (
        [x.strip() for x in args.invariants.split(",") if x.strip()] if args.invariants else None
    )
    selected_invs, audit_violations = audit_spec_and_select_invariants(parsed, requested_invs)

    if audit_violations:
        if json_mode:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "spec": str(spec_path),
                        "auditViolations": audit_violations,
                        "deadActions": [],
                        "invariants": [],
                    },
                    indent=2,
                )
            )
        for v in audit_violations:
            print(f"  [VIOLATION:{v['kind']}] {v['decl']}: {v['detail']}", file=sys.stderr)
        return 1

    # 1. Typecheck
    tc_cmd = [quint_bin, "typecheck", str(spec_path)]
    rc, tc_out, tc_err, tc_to = run_subprocess(tc_cmd, cwd=spec_path.parent, timeout=args.timeout)
    if tc_to or rc != 0:
        detail = (tc_err or tc_out).strip()
        if json_mode:
            print(json.dumps({"ok": False, "spec": str(spec_path), "typecheckError": detail}, indent=2))
        return fail(f"Quint typecheck failed:\n{detail}")

    main_args = ["--main", args.main] if args.main else []
    spec_label = spec_path.name
    t0 = time.monotonic()

    with tempfile.TemporaryDirectory(prefix="quint_verify_") as tmpdir:
        tmp_path = Path(tmpdir)

        # 2. Dead-action coverage check
        cov_pattern = str(tmp_path / "cov_{seq}.itf.json")
        cov_cmd = [
            quint_bin,
            "run",
            str(spec_path),
            *main_args,
            "--mbt",
            "--no-invariant",
            "--n-traces",
            str(args.coverage_traces),
            "--max-samples",
            str(args.coverage_traces),
            "--max-steps",
            str(args.max_steps),
            "--seed",
            str(args.seed),
            "--verbosity",
            "0",
            "--out-itf",
            cov_pattern,
        ]
        cov_rc, cov_out, cov_err, cov_to = run_subprocess(cov_cmd, cwd=spec_path.parent, timeout=args.timeout)
        if cov_to or cov_rc != 0:
            return fail(f"Coverage simulation failed:\n{(cov_err or cov_out).strip()}")

        action_counts: Dict[str, int] = {a: 0 for a in parsed["stepActions"]}
        for itf_file in sorted(glob.glob(str(tmp_path / "cov_*.itf.json"))):
            try:
                itf_data = json.loads(Path(itf_file).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            for st in itf_data.get("states", [])[1:]:
                act = st.get("mbt::actionTaken")
                if isinstance(act, str) and act != "init":
                    action_counts[act] = action_counts.get(act, 0) + 1

        dead_actions = [a for a, cnt in action_counts.items() if cnt == 0]
        cov_parts = [f"{a}={cnt}" for a, cnt in action_counts.items()]
        print(
            f"Action coverage ({args.coverage_traces} traces, {args.max_steps} steps): "
            + (", ".join(cov_parts) if cov_parts else "none"),
            file=log_stream,
        )
        if dead_actions:
            msg = f"Dead action(s) with 0 hits: {', '.join(dead_actions)} (check preconditions or step guards)"
            if args.allow_dead_actions:
                print(f"  [WARN:dead_action] {msg}", file=sys.stderr)
            else:
                if json_mode:
                    print(
                        json.dumps(
                            {
                                "ok": False,
                                "spec": str(spec_path),
                                "auditViolations": [
                                    {"kind": "dead_action", "decl": a, "detail": msg} for a in dead_actions
                                ],
                                "actionCounts": action_counts,
                                "deadActions": dead_actions,
                                "invariants": [],
                            },
                            indent=2,
                        )
                    )
                return fail(msg)

        # 3. Simulate each invariant separately so every violation gets a full timeline
        inv_results: List[Dict[str, Any]] = []
        any_failed = False

        for idx, inv in enumerate(selected_invs):
            out_itf = tmp_path / f"inv_{idx}.itf.json"
            sim_cmd = [
                quint_bin,
                "run",
                str(spec_path),
                *main_args,
                "--mbt",
                "--invariant",
                inv,
                "--max-samples",
                str(args.max_samples),
                "--max-steps",
                str(args.max_steps),
                "--seed",
                str(args.seed),
                "--verbosity",
                "1",
                "--out-itf",
                str(out_itf),
            ]
            s_rc, s_out, s_err, s_to = run_subprocess(sim_cmd, cwd=spec_path.parent, timeout=args.timeout)
            if s_to:
                any_failed = True
                inv_results.append({"name": inv, "ok": False, "note": "timed out", "timeline": []})
                print(f"✗ Invariant `{inv}`: TIMEOUT after {args.timeout:g}s", file=sys.stderr)
                continue

            if s_rc == 0:
                note = f"0 violations ({args.max_samples} samples)"
                if args.exhaustive:
                    ex_cmd = [
                        quint_bin,
                        "verify",
                        str(spec_path),
                        *main_args,
                        "--invariant",
                        inv,
                        "--max-steps",
                        str(args.max_steps),
                    ]
                    ex_rc, ex_out, ex_err, ex_to = run_subprocess(ex_cmd, cwd=spec_path.parent, timeout=args.timeout)
                    if ex_to or ex_rc != 0:
                        any_failed = True
                        inv_results.append(
                            {
                                "name": inv,
                                "ok": False,
                                "note": "violated in exhaustive verify",
                                "timeline": [],
                                "detail": (ex_err or ex_out).strip(),
                            }
                        )
                        print(f"✗ Invariant `{inv}`: FAILED exhaustive `quint verify`", file=sys.stderr)
                        continue
                    note = f"verified exhaustively up to {args.max_steps} steps"
                inv_results.append({"name": inv, "ok": True, "note": note, "timeline": []})
                print(f"✓ Invariant `{inv}`: PASS ({note})", file=log_stream)
            else:
                any_failed = True
                timeline = format_itf_timeline(out_itf) if out_itf.exists() else []
                note = f"violated at step {len(timeline)}" if timeline else "violated"
                inv_results.append({"name": inv, "ok": False, "note": note, "timeline": timeline})
                print(f"✗ Invariant `{inv}`: VIOLATED ({note})", file=sys.stderr)
                for line in timeline:
                    print(line, file=sys.stderr)
                if not timeline:
                    print(f"  {(s_err or s_out).strip()}", file=sys.stderr)

    elapsed = time.monotonic() - t0
    overall_ok = not any_failed and (not dead_actions or args.allow_dead_actions)

    if json_mode:
        print(
            json.dumps(
                {
                    "ok": overall_ok,
                    "spec": str(spec_path),
                    "elapsedSeconds": round(elapsed, 3),
                    "actionCounts": action_counts,
                    "deadActions": dead_actions,
                    "invariants": inv_results,
                },
                indent=2,
            )
        )
    else:
        print(
            f"Summary: {sum(1 for r in inv_results if r['ok'])}/{len(inv_results)} invariants passed "
            f"in {elapsed:.2f}s.",
            file=log_stream,
        )
        if args.markdown:
            print("")
            print(
                format_pr_markdown(
                    spec_label=spec_label,
                    cov_traces=args.coverage_traces,
                    max_samples=args.max_samples,
                    max_steps=args.max_steps,
                    action_counts=action_counts,
                    dead_actions=dead_actions,
                    inv_results=inv_results,
                    exhaustive=bool(args.exhaustive),
                )
            )

    return 0 if overall_ok else 1


def positive_int(raw: str) -> int:
    try:
        val = int(raw)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected an integer, got {raw!r}")
    if val < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1 (got {val})")
    return val


def positive_float(raw: str) -> float:
    try:
        val = float(raw)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a number of seconds, got {raw!r}")
    if not (val > 0):
        raise argparse.ArgumentTypeError(f"must be > 0 (got {raw})")
    return val


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="quint-verify",
        description="Quint Verify — Pre-PR I/O, state-machine, and concurrency auditor",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Check local Quint CLI and optional Java availability")
    p_doc.add_argument("--quint-bin", default=None, help="Explicit path to quint binary")
    p_doc.set_defaults(func=cmd_doctor)

    p_check = sub.add_parser(
        "check",
        help="Audit, typecheck, coverage-check, and simulate a Quint spec with decoded ITF timelines",
    )
    p_check.add_argument("spec", help="Path to .qnt specification file")
    p_check.add_argument("--invariants", default=None, help="Comma-separated invariant names (auto-discovered if omitted)")
    p_check.add_argument("--main", default=None, help="Main Quint module name (if different from filename)")
    p_check.add_argument("--max-samples", type=positive_int, default=3000, help="Simulation traces per invariant (default 3000)")
    p_check.add_argument("--max-steps", type=positive_int, default=20, help="Max steps per trace (default 20)")
    p_check.add_argument("--coverage-traces", type=positive_int, default=40, help="Traces used for dead-action check (default 40)")
    p_check.add_argument("--seed", default="42", help="Deterministic RNG seed (default 42)")
    p_check.add_argument("--timeout", type=positive_float, default=120.0, help="Per-subprocess timeout in seconds (default 120)")
    p_check.add_argument("--allow-dead-actions", action="store_true", help="Warn instead of failing on 0-hit actions")
    p_check.add_argument("--exhaustive", action="store_true", help="Also run `quint verify` (requires Java 17+ / Apalache)")
    p_check.add_argument("--markdown", action="store_true", help="Print a copy-pasteable PR Audit Summary table")
    p_check.add_argument("--json", action="store_true", help="Emit machine-readable JSON on stdout")
    p_check.add_argument("--quint-bin", default=None, help="Explicit path to quint binary")
    p_check.set_defaults(func=cmd_check)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
