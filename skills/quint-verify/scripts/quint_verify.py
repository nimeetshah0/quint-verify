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


def resolve_git_commit(cwd: Path) -> Optional[str]:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            sha = res.stdout.strip()
            return sha or None
    except (OSError, subprocess.SubprocessError):
        pass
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


def resolve_lean_binary() -> Optional[str]:
    home = Path.home()
    asdf_dir = Path(os.environ.get("ASDF_DATA_DIR", str(home / ".asdf")))
    candidates: List[Path] = []
    for tool in ("lake", "lean"):
        which_tool = shutil.which(tool)
        if which_tool:
            candidates.append(Path(which_tool))
        candidates.extend(
            [
                home / ".elan" / "bin" / tool,
                asdf_dir / "shims" / tool,
                home / ".local" / "share" / "mise" / "shims" / tool,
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


def resolve_git_commit(cwd: Path) -> Optional[str]:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            sha = res.stdout.strip()
            return sha or None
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


def extract_decl_assumptions(source: str) -> Dict[str, List[str]]:
    assumptions: Dict[str, List[str]] = {}
    pending: List[str] = []
    assumes_pat = re.compile(r"^\s*//+\s*@assumes\b[:\s]*(.+)$", flags=re.IGNORECASE)
    decl_pat = re.compile(r"^\s*(?:pure\s+)?(?:invariant|val)\s+([A-Za-z_][A-Za-z0-9_]*)\b")
    for line in source.splitlines():
        m_a = assumes_pat.match(line)
        if m_a:
            text = m_a.group(1).strip()
            if text:
                pending.append(text)
            continue
        if line.lstrip().startswith("//"):
            continue
        m_d = decl_pat.match(line)
        if m_d and pending:
            assumptions[m_d.group(1)] = list(pending)
            pending.clear()
            continue
        pending.clear()
    return assumptions


def parse_quint_spec(source: str) -> Dict[str, Any]:
    assumptions = extract_decl_assumptions(source)
    cleaned = strip_quint_comments(source)
    depths = brace_depth_at_offsets(cleaned)
    vars_found = re.findall(r"^\s*var\s+([A-Za-z_][A-Za-z0-9_]*)\s*:", cleaned, flags=re.MULTILINE)
    var_set = set(vars_found)

    # Extract only module-level (brace depth == 1) val/def/action/invariant/observation declarations.
    decl_pat = re.compile(
        r"^\s*(pure\s+)?(val|def|action|invariant|observation)\s+([A-Za-z_][A-Za-z0-9_]*)\b([^\n=]*?)\s*=\s*",
        flags=re.MULTILINE,
    )
    matches = [m for m in decl_pat.finditer(cleaned) if m.start() < len(depths) and depths[m.start()] == 1]
    vals: Dict[str, Dict[str, Any]] = {}
    invariants: Dict[str, Dict[str, Any]] = {}
    observations: Dict[str, Dict[str, Any]] = {}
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
        elif kind == "invariant":
            invariants[name] = {"pure": is_pure, "body": body}
        elif kind == "observation":
            observations[name] = {"pure": is_pure, "body": body}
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
        "invariants": invariants,
        "observations": observations,
        "assumptions": assumptions,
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
    invs: Dict[str, Dict[str, Any]] = parsed.get("invariants", {})
    obs: Dict[str, Dict[str, Any]] = parsed.get("observations", {})
    defs: Dict[str, str] = parsed["defs"]
    val_like: Dict[str, Dict[str, Any]] = {**vals, **invs, **obs}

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
    elif invs:
        selected = list(invs.keys())
    else:
        for name, info in vals.items():
            if not info["pure"] and expr_depends_on_var(info["body"], var_set, val_like, defs):
                selected.append(name)

    if not selected:
        violations.append(
            {
                "kind": "no_invariants",
                "decl": "<module>",
                "detail": "No state-dependent invariants found (declare an `invariant`, a non-pure `val`, or pass `--invariants`).",
            }
        )
        return [], violations

    for inv in selected:
        info = invs.get(inv) or vals.get(inv)
        if info is None:
            violations.append(
                {
                    "kind": "missing_invariant",
                    "decl": inv,
                    "detail": f"Invariant `{inv}` is not declared as a top-level `invariant` or `val` in the spec.",
                }
            )
            continue
        trivial_msg = is_trivial_invariant_body(info["body"])
        if trivial_msg:
            violations.append({"kind": "trivial_invariant", "decl": inv, "detail": trivial_msg})
            continue
        if not expr_depends_on_var(info["body"], var_set, val_like, defs):
            violations.append(
                {
                    "kind": "trivial_invariant",
                    "decl": inv,
                    "detail": f"Invariant `{inv}` does not reference any state `var` (constant/vacuous check).",
                }
            )

    return selected, violations


def audit_spec_and_select_observations(
    parsed: Dict[str, Any], requested_obs: Optional[List[str]]
) -> Tuple[List[str], List[Dict[str, str]]]:
    violations: List[Dict[str, str]] = []
    var_set: Set[str] = parsed["varSet"]
    vals: Dict[str, Dict[str, Any]] = parsed["vals"]
    invs: Dict[str, Dict[str, Any]] = parsed.get("invariants", {})
    obs: Dict[str, Dict[str, Any]] = parsed.get("observations", {})
    defs: Dict[str, str] = parsed["defs"]
    val_like: Dict[str, Dict[str, Any]] = {**vals, **invs, **obs}

    selected: List[str] = requested_obs if requested_obs is not None else list(obs.keys())
    for name in selected:
        info = obs.get(name) or vals.get(name)
        if info is None:
            violations.append(
                {
                    "kind": "missing_observation",
                    "decl": name,
                    "detail": f"Observation `{name}` is not declared as a top-level `observation` or `val` in the spec.",
                }
            )
            continue
        trivial_msg = is_trivial_invariant_body(info["body"])
        if trivial_msg:
            violations.append(
                {
                    "kind": "trivial_observation",
                    "decl": name,
                    "detail": trivial_msg.replace("Invariant", "Observation"),
                }
            )
            continue
        if var_set and not expr_depends_on_var(info["body"], var_set, val_like, defs):
            violations.append(
                {
                    "kind": "trivial_observation",
                    "decl": name,
                    "detail": f"Observation `{name}` does not reference any state `var` (constant/vacuous witness).",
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
        print(f"Java:   available ({java_bin}; `--exhaustive` Apalache/TLC enabled)")
    else:
        print("Java:   not found (optional; default Rust simulator works without Java, `--exhaustive` Apalache/TLC disabled)")

    lean_bin = resolve_lean_binary()
    if lean_bin:
        print(f"Lean/Lake: available ({lean_bin}; `--exhaustive --verify-backend veil` enabled)")
    else:
        print("Lean/Lake: not found (optional; only needed for `--exhaustive --verify-backend veil`)")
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
    verify_backend: str = "apalache",
    obs_results: Optional[List[Dict[str, Any]]] = None,
    git_commit: Optional[str] = None,
) -> str:
    cov_summary = ", ".join(f"`{k}`={v}" for k, v in action_counts.items()) or "none"
    dead_note = f"0 dead actions" if not dead_actions else f"{len(dead_actions)} dead ({', '.join(dead_actions)})"
    ex_note = f"exhaustive ({verify_backend})" if exhaustive else "sampled simulation (not exhaustive)"
    lines = [
        "### Quint I/O & Concurrency Audit Summary",
        "",
        f"- **Model:** `{spec_label}`",
    ]
    if git_commit:
        lines.append(f"- **Audited Commit:** `{git_commit}`")
    lines.extend(
        [
            f"- **Simulation Config:** `{max_samples}` samples/invariant, `{max_steps}` max steps (`{cov_traces}` coverage traces)",
            f"- **Action Coverage:** {dead_note} ({cov_summary})",
            f"- **Verification Mode:** {ex_note}",
            "",
            "| Invariant | Status | Notes |",
            "| --- | --- | --- |",
        ]
    )
    status_labels = {
        "sampled_pass": "SAMPLED PASS",
        "exhaustive_pass": "EXHAUSTIVE PASS",
        "violated": "VIOLATED",
        "unproved": "UNPROVED",
    }
    for item in inv_results:
        assumps = item.get("assumptions") or []
        raw_status = item.get("status") or ("sampled_pass" if item.get("ok") else "violated")
        status = status_labels.get(raw_status, "SAMPLED PASS" if item.get("ok") else "VIOLATED")
        if assumps and raw_status in ("sampled_pass", "exhaustive_pass"):
            status = f"{status} (with assumptions)"
        note = item.get("note", "0 violations")
        if assumps:
            note = f"{note}; assumes: {'; '.join(assumps)}"
        note = note.replace("|", "\\|")
        lines.append(f"| `{item['name']}` | {status} | {note} |")
    if obs_results:
        lines.extend(
            [
                "",
                "| Observation (Reachability) | Status | Notes |",
                "| --- | --- | --- |",
            ]
        )
        for item in obs_results:
            status = "REACHED" if item["ok"] else "UNREACHABLE"
            note = item.get("note", "reached").replace("|", "\\|")
            lines.append(f"| `{item['name']}` | {status} | {note} |")
    return "\n".join(lines)


def classify_verify_result(
    backend: str,
    max_steps: int,
    verify_timeout: float,
    rc: int,
    out: str,
    err: str,
    timed_out: bool,
    out_json: Path,
    out_itf: Optional[Path],
) -> Dict[str, Any]:
    if timed_out:
        return {
            "ok": False,
            "status": "unproved",
            "note": f"timed out after {verify_timeout:g}s ({backend})",
            "timeline": [],
            "detail": err.strip(),
        }
    if rc == 0:
        note = (
            f"verified exhaustively ({backend}, <= {max_steps} steps)"
            if backend == "apalache"
            else f"verified exhaustively ({backend}, all reachable states)"
        )
        return {"ok": True, "status": "exhaustive_pass", "note": note, "timeline": [], "detail": ""}

    stage_json: Dict[str, Any] = {}
    if out_json.exists():
        try:
            loaded = json.loads(out_json.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                stage_json = loaded
        except (OSError, json.JSONDecodeError):
            pass

    stage_status = stage_json.get("status")
    stage_msg = str(stage_json.get("message") or "").strip()
    timeline = format_itf_timeline(out_itf) if (out_itf is not None and out_itf.exists()) else []
    combined_txt = f"{out}\n{err}"

    if stage_status == "violation" or timeline or "[violation]" in combined_txt:
        note = f"violated at step {len(timeline)} ({backend})" if timeline else f"violated ({backend})"
        return {
            "ok": False,
            "status": "violated",
            "note": note,
            "timeline": timeline,
            "detail": (err or out or stage_msg).strip(),
        }

    reason = ""
    if stage_msg and stage_msg.lower() != "error":
        reason = stage_msg
    elif isinstance(stage_json.get("errors"), list) and stage_json["errors"]:
        first_err = stage_json["errors"][0]
        if isinstance(first_err, dict):
            reason = str(first_err.get("explanation") or first_err.get("message") or "").strip()
    if not reason:
        for line in combined_txt.splitlines():
            stripped = line.strip()
            if stripped:
                reason = stripped
                break
    if len(reason) > 140:
        reason = reason[:137] + "..."
    note = f"unproved ({backend}): {reason}" if reason else f"unproved ({backend})"
    return {
        "ok": False,
        "status": "unproved",
        "note": note,
        "timeline": [],
        "detail": (err or out or stage_msg).strip(),
    }


def cmd_check(args: argparse.Namespace) -> int:
    spec_path = Path(args.spec).resolve()
    if not spec_path.exists() or not spec_path.is_file():
        return fail(f"Spec file not found: {spec_path}")

    quint_bin = resolve_quint_binary(args.quint_bin, probe_cwd=spec_path.parent)
    if not quint_bin:
        return fail("`quint` CLI not found. Install with `npm install -g @informalsystems/quint` or set `QUINT_BIN`.")

    if args.exhaustive:
        if args.verify_backend in ("apalache", "tlc") and not resolve_java_binary():
            return fail(
                f"`--exhaustive --verify-backend {args.verify_backend}` requires Java 17+. "
                "Omit `--exhaustive` for Java-free Rust simulation."
            )
        if args.verify_backend == "veil" and not resolve_lean_binary():
            return fail(
                "`--exhaustive --verify-backend veil` requires Lean 4 / Lake (`lake` or `lean` not found on PATH)."
            )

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
    requested_obs = (
        [x.strip() for x in args.observations.split(",") if x.strip()] if args.observations else None
    )
    selected_invs, inv_violations = audit_spec_and_select_invariants(parsed, requested_invs)
    selected_obs, obs_violations = audit_spec_and_select_observations(parsed, requested_obs)
    audit_violations = inv_violations + obs_violations

    if audit_violations:
        if json_mode:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "spec": str(spec_path),
                        "auditViolations": audit_violations,
                        "deadActions": [],
                        "observations": [],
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

        # 3. Observation reachability check (catches vacuous models)
        obs_results: List[Dict[str, Any]] = []
        any_failed = False

        for idx, obs in enumerate(selected_obs):
            obs_itf = tmp_path / f"obs_{idx}.itf.json"
            obs_cmd = [
                quint_bin,
                "run",
                str(spec_path),
                *main_args,
                "--mbt",
                "--no-invariant",
                "--observation",
                obs,
                "--max-samples",
                str(args.max_samples),
                "--max-steps",
                str(args.max_steps),
                "--seed",
                str(args.seed),
                "--verbosity",
                "1",
                "--out-itf",
                str(obs_itf),
            ]
            o_rc, o_out, o_err, o_to = run_subprocess(obs_cmd, cwd=spec_path.parent, timeout=args.timeout)
            if o_to:
                any_failed = True
                obs_results.append({"name": obs, "ok": False, "note": "timed out"})
                print(f"✗ Observation `{obs}`: TIMEOUT after {args.timeout:g}s", file=sys.stderr)
            elif o_rc == 0:
                tl = format_itf_timeline(obs_itf) if obs_itf.exists() else []
                note = f"reached in {len(tl)} steps" if tl else "reached"
                obs_results.append({"name": obs, "ok": True, "note": note})
                print(f"✓ Observation `{obs}`: REACHED ({note})", file=log_stream)
            else:
                any_failed = True
                obs_results.append({"name": obs, "ok": False, "note": "unreachable (0 traces)"})
                print(
                    f"  [VIOLATION:unreachable_observation] {obs}: No trace reached observation in {args.max_samples} samples.",
                    file=sys.stderr,
                )

        # 4. Simulate invariants (single-pass fast path when >1 invariant, falling back per-invariant on failure)
        inv_results: List[Dict[str, Any]] = []
        assumptions_map: Dict[str, List[str]] = parsed.get("assumptions", {})
        fast_passed = False
        if len(selected_invs) > 1:
            fast_cmd = [
                quint_bin,
                "run",
                str(spec_path),
                *main_args,
                "--invariants",
                *selected_invs,
                "--max-samples",
                str(args.max_samples),
                "--max-steps",
                str(args.max_steps),
                "--seed",
                str(args.seed),
                "--verbosity",
                "1",
            ]
            f_rc, _f_out, _f_err, f_to = run_subprocess(fast_cmd, cwd=spec_path.parent, timeout=args.timeout)
            fast_passed = (not f_to) and (f_rc == 0)

        ex_fast_passed = False
        if fast_passed and args.exhaustive and len(selected_invs) > 1:
            ex_fast_json = tmp_path / "verify_fast.json"
            ex_fast_cmd = [
                quint_bin,
                "verify",
                str(spec_path),
                *main_args,
                "--backend",
                args.verify_backend,
                "--invariants",
                *selected_invs,
                "--max-steps",
                str(args.max_steps),
                "--out",
                str(ex_fast_json),
            ]
            ef_rc, _ef_out, _ef_err, ef_to = run_subprocess(
                ex_fast_cmd, cwd=spec_path.parent, timeout=args.verify_timeout
            )
            ex_fast_passed = (not ef_to) and (ef_rc == 0)

        for idx, inv in enumerate(selected_invs):
            assumps = assumptions_map.get(inv, [])
            assumes_suffix = f" [assumes: {'; '.join(assumps)}]" if assumps else ""
            if fast_passed:
                s_rc, s_out, s_err, s_to = 0, "", "", False
                out_itf = tmp_path / f"inv_{idx}.itf.json"
            else:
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
                inv_results.append(
                    {
                        "name": inv,
                        "ok": False,
                        "status": "unproved",
                        "note": f"simulation timed out after {args.timeout:g}s",
                        "assumptions": assumps,
                        "timeline": [],
                    }
                )
                print(f"? Invariant `{inv}`: UNPROVED (simulation timeout after {args.timeout:g}s)", file=sys.stderr)
                continue

            if s_rc == 0:
                note = f"0 violations ({args.max_samples} samples)"
                if args.exhaustive:
                    if ex_fast_passed:
                        ex_res = {
                            "ok": True,
                            "status": "exhaustive_pass",
                            "note": (
                                f"verified exhaustively ({args.verify_backend}, <= {args.max_steps} steps)"
                                if args.verify_backend == "apalache"
                                else f"verified exhaustively ({args.verify_backend}, all reachable states)"
                            ),
                            "timeline": [],
                            "detail": "",
                        }
                    else:
                        ex_json = tmp_path / f"verify_{idx}.json"
                        ex_itf = tmp_path / f"verify_{idx}.itf.json"
                        ex_cmd = [
                            quint_bin,
                            "verify",
                            str(spec_path),
                            *main_args,
                            "--backend",
                            args.verify_backend,
                            "--invariant",
                            inv,
                            "--max-steps",
                            str(args.max_steps),
                            "--out",
                            str(ex_json),
                            "--out-itf",
                            str(ex_itf),
                        ]
                        ex_rc, ex_out, ex_err, ex_to = run_subprocess(
                            ex_cmd, cwd=spec_path.parent, timeout=args.verify_timeout
                        )
                        ex_res = classify_verify_result(
                            backend=args.verify_backend,
                            max_steps=args.max_steps,
                            verify_timeout=args.verify_timeout,
                            rc=ex_rc,
                            out=ex_out,
                            err=ex_err,
                            timed_out=ex_to,
                            out_json=ex_json,
                            out_itf=ex_itf,
                        )
                    if not ex_res["ok"]:
                        any_failed = True
                        item: Dict[str, Any] = {
                            "name": inv,
                            "ok": False,
                            "status": ex_res["status"],
                            "note": ex_res["note"],
                            "assumptions": assumps,
                            "timeline": ex_res["timeline"],
                        }
                        if ex_res.get("detail"):
                            item["detail"] = ex_res["detail"]
                        inv_results.append(item)
                        if ex_res["status"] == "violated":
                            print(f"✗ Invariant `{inv}`: VIOLATED ({ex_res['note']})", file=sys.stderr)
                            for line in ex_res["timeline"]:
                                print(line, file=sys.stderr)
                            if not ex_res["timeline"] and ex_res.get("detail"):
                                print(f"  {ex_res['detail']}", file=sys.stderr)
                        else:
                            print(f"? Invariant `{inv}`: UNPROVED ({ex_res['note']})", file=sys.stderr)
                            if ex_res.get("detail"):
                                for dline in ex_res["detail"].splitlines()[:20]:
                                    print(f"  {dline}", file=sys.stderr)
                        continue
                    inv_results.append(
                        {
                            "name": inv,
                            "ok": True,
                            "status": "exhaustive_pass",
                            "note": ex_res["note"],
                            "assumptions": assumps,
                            "timeline": [],
                        }
                    )
                    print(f"✓ Invariant `{inv}`: EXHAUSTIVE PASS ({ex_res['note']}){assumes_suffix}", file=log_stream)
                else:
                    inv_results.append(
                        {
                            "name": inv,
                            "ok": True,
                            "status": "sampled_pass",
                            "note": note,
                            "assumptions": assumps,
                            "timeline": [],
                        }
                    )
                    print(f"✓ Invariant `{inv}`: SAMPLED PASS ({note}){assumes_suffix}", file=log_stream)
            else:
                any_failed = True
                timeline = format_itf_timeline(out_itf) if out_itf.exists() else []
                note = f"violated at step {len(timeline)}" if timeline else "violated"
                inv_results.append(
                    {
                        "name": inv,
                        "ok": False,
                        "status": "violated",
                        "note": note,
                        "assumptions": assumps,
                        "timeline": timeline,
                    }
                )
                print(f"✗ Invariant `{inv}`: VIOLATED ({note})", file=sys.stderr)
                for line in timeline:
                    print(line, file=sys.stderr)
                if not timeline:
                    print(f"  {(s_err or s_out).strip()}", file=sys.stderr)

    overall_ok = not any_failed and (not dead_actions or args.allow_dead_actions)
    exported_traces: Optional[Dict[str, Any]] = None
    if args.export_traces and overall_ok:
        export_dir = Path(args.export_traces).resolve()
        export_dir.mkdir(parents=True, exist_ok=True)
        exp_cmd = [
            quint_bin,
            "run",
            str(spec_path),
            *main_args,
            "--mbt",
            "--no-invariant",
            "--n-traces",
            str(args.n_traces),
            "--max-samples",
            str(max(args.n_traces, args.max_samples)),
            "--max-steps",
            str(args.max_steps),
            "--seed",
            str(args.seed),
            "--verbosity",
            "0",
            "--out-itf",
            str(export_dir / "trace_{seq}.itf.json"),
        ]
        exp_rc, exp_out, exp_err, exp_to = run_subprocess(exp_cmd, cwd=spec_path.parent, timeout=args.timeout)
        if exp_to or exp_rc != 0:
            return fail(f"Trace export failed:\n{(exp_err or exp_out).strip()}")
        exported_files = sorted(export_dir.glob("trace_*.itf.json"))
        exported_traces = {"dir": str(export_dir), "count": len(exported_files)}
        print(f"Exported {len(exported_files)} ITF trace(s) to {export_dir}", file=log_stream)

    elapsed = time.monotonic() - t0
    git_commit = resolve_git_commit(Path.cwd())

    if json_mode:
        payload: Dict[str, Any] = {
            "ok": overall_ok,
            "spec": str(spec_path),
            "gitCommit": git_commit,
            "elapsedSeconds": round(elapsed, 3),
            "actionCounts": action_counts,
            "deadActions": dead_actions,
            "observations": obs_results,
            "invariants": inv_results,
            "verifyBackend": args.verify_backend if args.exhaustive else None,
        }
        if exported_traces is not None:
            payload["exportedTraces"] = exported_traces
        print(json.dumps(payload, indent=2))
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
                    verify_backend=args.verify_backend,
                    obs_results=obs_results,
                    git_commit=git_commit,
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
    p_check.add_argument("--observations", default=None, help="Comma-separated observation names to require reachability for")
    p_check.add_argument("--main", default=None, help="Main Quint module name (if different from filename)")
    p_check.add_argument("--max-samples", type=positive_int, default=3000, help="Simulation traces per invariant (default 3000)")
    p_check.add_argument("--max-steps", type=positive_int, default=20, help="Max steps per trace (default 20)")
    p_check.add_argument("--coverage-traces", type=positive_int, default=40, help="Traces used for dead-action check (default 40)")
    p_check.add_argument("--seed", default="42", help="Deterministic RNG seed (default 42)")
    p_check.add_argument("--timeout", type=positive_float, default=120.0, help="Per-subprocess timeout in seconds for simulation (default 120)")
    p_check.add_argument(
        "--verify-timeout",
        type=positive_float,
        default=300.0,
        help="Per-subprocess timeout in seconds for --exhaustive quint verify (default 300)",
    )
    p_check.add_argument("--allow-dead-actions", action="store_true", help="Warn instead of failing on 0-hit actions")
    p_check.add_argument("--exhaustive", action="store_true", help="Also run `quint verify` with --verify-backend")
    p_check.add_argument(
        "--verify-backend",
        choices=["apalache", "tlc", "veil"],
        default="apalache",
        help="Backend for --exhaustive `quint verify` (default: apalache)",
    )
    p_check.add_argument("--export-traces", default=None, help="Directory to export passing --mbt ITF traces into")
    p_check.add_argument("--n-traces", type=positive_int, default=25, help="Number of traces to export with --export-traces (default 25)")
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
