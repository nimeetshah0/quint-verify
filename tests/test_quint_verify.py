#!/usr/bin/env python3
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
BIN = REPO_ROOT / "bin" / "quint-verify"
SKILL_DIR = REPO_ROOT / "skills" / "quint-verify"
SKILL_SCRIPTS = SKILL_DIR / "scripts"
SKILL_BIN = SKILL_SCRIPTS / "quint-verify"


def test_env(extra_env=None):
    env = dict(os.environ)
    if (Path.home() / ".asdf" / "shims").exists():
        env.setdefault("ASDF_NODEJS_VERSION", "23.9.0")
    if extra_env:
        env.update(extra_env)
    return env


def run_cmd(cmd, cwd, extra_env=None):
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        env=test_env(extra_env=extra_env),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


CLEAN_SPEC = """module clean_queue {
  type Event = { id: int, kind: str }
  var nextId: int
  var queue: Set[Event]
  var seen: Set[int]
  var sent: int -> int

  action init = all {
    nextId' = 1,
    queue' = Set(),
    seen' = Set(),
    sent' = Map(),
  }

  action enqueue = {
    val ev = { id: nextId, kind: "receipt" }
    all {
      nextId' = nextId + 1,
      queue' = queue.union(Set(ev)),
      seen' = seen,
      sent' = sent,
    }
  }

  action deliver = all {
    queue.size() > 0,
    nondet ev = queue.oneOf()
    val fresh = not(ev.id.in(seen))
    all {
      nextId' = nextId,
      queue' = queue,
      seen' = seen.union(Set(ev.id)),
      sent' = if (fresh) sent.put(ev.id, 1) else sent,
    }
  }

  action step = any { enqueue, deliver }

  val noDoubleSend = sent.keys().forall(id => sent.get(id) <= 1)
}
"""

BUGGY_SPEC = """module buggy_cache {
  var activeUser: str
  var cacheUser: str
  var inFlight: Set[str]
  var leaked: bool

  action init = all {
    activeUser' = "none",
    cacheUser' = "none",
    inFlight' = Set(),
    leaked' = false,
  }

  action switchUser = {
    nondet u = Set("alice", "bob", "none").oneOf()
    all {
      activeUser' = u,
      cacheUser' = if (u == "none" or cacheUser != u) "none" else cacheUser,
      inFlight' = inFlight,
      leaked' = leaked,
    }
  }

  action startFetch = all {
    activeUser != "none",
    activeUser' = activeUser,
    cacheUser' = cacheUser,
    inFlight' = inFlight.union(Set(activeUser)),
    leaked' = leaked,
  }

  action finishFetch = all {
    inFlight.size() > 0,
    nondet u = inFlight.oneOf()
    all {
      activeUser' = activeUser,
      cacheUser' = u,
      inFlight' = inFlight.exclude(Set(u)),
      leaked' = (leaked or (activeUser == "bob" and u == "alice")),
    }
  }

  action step = any { switchUser, startFetch, finishFetch }

  val trivialOk = activeUser == "none" or activeUser == "alice" or activeUser == "bob"
  val noCrossAccountLeak = not(leaked)
}
"""

DEAD_ACTION_SPEC = """module dead_spec {
  var count: int
  action init = all { count' = 0 }
  action inc = all { count' = count + 1 }
  action neverRuns = all { false, count' = count }
  action step = any { inc, neverRuns }
  val nonNeg = count >= 0
}
"""

TRIVIAL_INV_SPEC = """module trivial_inv {
  var count: int
  action init = all { count' = 0 }
  action inc = all { count' = count + 1 }
  action step = any { inc }
  val bogus = true
  val constCheck = 2 + 2 == 4
}
"""

NATIVE_OBS_SPEC = """module native_obs {
  var count: int
  var capped: bool
  action init = all { count' = 0, capped' = false }
  action inc = all {
    count < 5,
    count' = count + 1,
    capped' = (count + 1 >= 5),
  }
  action reset = all { count' = 0, capped' = false }
  action step = any { inc, reset }
  invariant inBounds = count >= 0 and count <= 5
  invariant capConsistent = not(capped) or count == 5
  observation reachedCap = capped and count == 5
}
"""

UNREACHABLE_OBS_SPEC = """module unreachable_obs {
  var count: int
  action init = all { count' = 0 }
  action inc = all { count' = count + 1 }
  action step = any { inc }
  invariant nonNeg = count >= 0
  observation impossible = count < 0
}
"""

TRIVIAL_OBS_SPEC = """module trivial_obs {
  var count: int
  action init = all { count' = 0 }
  action inc = all { count' = count + 1 }
  action step = any { inc }
  invariant nonNeg = count >= 0
  observation alwaysTrue = true
}
"""


class TestQuintVerifyPlugin(unittest.TestCase):
    def test_manifests_version_and_trimmed_skill(self):
        manifests = [
            REPO_ROOT / "plugin.json",
            REPO_ROOT / ".claude-plugin" / "plugin.json",
            REPO_ROOT / ".claude-plugin" / "marketplace.json",
            REPO_ROOT / ".codex-plugin" / "plugin.json",
            REPO_ROOT / ".cursor-plugin" / "plugin.json",
            REPO_ROOT / ".copilot-plugin" / "plugin.json",
            REPO_ROOT / ".agents" / "plugins" / "marketplace.json",
        ]
        for path in manifests:
            self.assertTrue(path.exists(), f"Missing manifest: {path}")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict)
            self.assertNotIn("hooks", data)
            if "version" in data:
                self.assertEqual(data["version"], "0.2.1", f"{path} version mismatch")
            if "plugins" in data:
                for p in data["plugins"]:
                    if "version" in p:
                        self.assertEqual(p["version"], "0.2.1", f"{path} plugin version mismatch")

        self.assertFalse((REPO_ROOT / "scripts").exists())
        self.assertTrue(BIN.exists() and os.access(BIN, os.X_OK))
        self.assertTrue(SKILL_BIN.exists() and os.access(SKILL_BIN, os.X_OK))
        skill_md = SKILL_DIR / "SKILL.md"
        self.assertTrue(skill_md.exists())
        self.assertLessEqual(len(skill_md.read_text(encoding="utf-8").splitlines()), 85)
        self.assertTrue((SKILL_DIR / "references" / "quint-pitfalls.md").exists())

    def test_bin_works_via_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            abs_link = bin_dir / "qv-abs"
            abs_link.symlink_to(BIN)
            res_abs = run_cmd([str(abs_link), "--help"], cwd=Path(tmp))
            self.assertEqual(res_abs.returncode, 0, res_abs.stderr + res_abs.stdout)
            self.assertIn("Quint Verify", res_abs.stdout)

            rel_link = bin_dir / "qv-rel"
            rel_link.symlink_to(os.path.relpath(BIN, bin_dir.resolve()))
            res_rel = run_cmd([str(rel_link), "--help"], cwd=Path(tmp))
            self.assertEqual(res_rel.returncode, 0, res_rel.stderr + res_rel.stdout)
            self.assertIn("Quint Verify", res_rel.stdout)

    def test_self_contained_skill_bundle_works_standalone(self):
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp) / "installed_skill"
            shutil.copytree(SKILL_DIR, installed, ignore=shutil.ignore_patterns("__pycache__"))
            solo_bin = installed / "scripts" / "quint-verify"
            spec = Path(tmp) / "clean_queue.qnt"
            spec.write_text(CLEAN_SPEC, encoding="utf-8")

            res = run_cmd(
                [str(solo_bin), "check", str(spec), "--max-samples", "500", "--coverage-traces", "15"],
                cwd=Path(tmp),
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertIn("1/1 invariants passed", res.stdout)

    def test_clean_spec_passes_with_action_coverage_and_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "clean_queue.qnt"
            spec.write_text(CLEAN_SPEC, encoding="utf-8")
            res = run_cmd(
                [str(BIN), "check", str(spec), "--max-samples", "600", "--coverage-traces", "20", "--markdown"],
                cwd=Path(tmp),
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertIn("Action coverage", res.stdout)
            self.assertIn("### Quint I/O & Concurrency Audit Summary", res.stdout)
            self.assertIn("| `noDoubleSend` | PASS |", res.stdout)

    def test_catches_buggy_spec_and_decodes_itf_timeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "buggy_cache.qnt"
            spec.write_text(BUGGY_SPEC, encoding="utf-8")
            res = run_cmd(
                [str(BIN), "check", str(spec), "--max-samples", "1000", "--max-steps", "12", "--coverage-traces", "20"],
                cwd=Path(tmp),
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("`trivialOk`: PASS", res.stdout)
            self.assertIn("`noCrossAccountLeak`: VIOLATED", res.stderr)
            self.assertIn("step #", res.stderr)
            self.assertIn("leaked=true", res.stderr)

            res_json = run_cmd(
                [
                    str(BIN),
                    "check",
                    str(spec),
                    "--max-samples",
                    "1000",
                    "--max-steps",
                    "12",
                    "--coverage-traces",
                    "20",
                    "--json",
                ],
                cwd=Path(tmp),
            )
            self.assertNotEqual(res_json.returncode, 0)
            payload = json.loads(res_json.stdout)
            self.assertFalse(payload["ok"])
            inv_map = {x["name"]: x for x in payload["invariants"]}
            self.assertTrue(inv_map["trivialOk"]["ok"])
            self.assertFalse(inv_map["noCrossAccountLeak"]["ok"])
            self.assertGreater(len(inv_map["noCrossAccountLeak"]["timeline"]), 0)

    def test_rejects_trivial_invariants_and_dead_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            triv = Path(tmp) / "trivial_inv.qnt"
            triv.write_text(TRIVIAL_INV_SPEC, encoding="utf-8")
            res_triv = run_cmd([str(BIN), "check", str(triv), "--invariants", "bogus,constCheck"], cwd=Path(tmp))
            self.assertNotEqual(res_triv.returncode, 0)
            self.assertIn("trivial_invariant", res_triv.stderr)

            dead = Path(tmp) / "dead_spec.qnt"
            dead.write_text(DEAD_ACTION_SPEC, encoding="utf-8")
            res_dead = run_cmd([str(BIN), "check", str(dead), "--max-samples", "500"], cwd=Path(tmp))
            self.assertNotEqual(res_dead.returncode, 0)
            self.assertIn("Dead action(s)", res_dead.stderr)
            self.assertIn("neverRuns", res_dead.stderr)

            res_allowed = run_cmd(
                [str(BIN), "check", str(dead), "--max-samples", "500", "--allow-dead-actions"],
                cwd=Path(tmp),
            )
            self.assertEqual(res_allowed.returncode, 0, res_allowed.stderr + res_allowed.stdout)

    def test_cli_rejects_invalid_numeric_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "clean_queue.qnt"
            spec.write_text(CLEAN_SPEC, encoding="utf-8")
            for flag in ("--max-samples", "--max-steps", "--coverage-traces", "--timeout", "--n-traces"):
                res = run_cmd([str(BIN), "check", str(spec), flag, "0"], cwd=Path(tmp))
                self.assertNotEqual(res.returncode, 0, f"{flag} 0 must fail")

    def test_native_invariants_and_observations(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "native_obs.qnt"
            spec.write_text(NATIVE_OBS_SPEC, encoding="utf-8")
            res = run_cmd(
                [str(BIN), "check", str(spec), "--max-samples", "500", "--coverage-traces", "15", "--markdown"],
                cwd=Path(tmp),
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertIn("Observation `reachedCap`: REACHED", res.stdout)
            self.assertIn("2/2 invariants passed", res.stdout)
            self.assertIn("| `reachedCap` | REACHED |", res.stdout)

            res_json = run_cmd(
                [str(BIN), "check", str(spec), "--max-samples", "500", "--coverage-traces", "15", "--json"],
                cwd=Path(tmp),
            )
            self.assertEqual(res_json.returncode, 0, res_json.stderr + res_json.stdout)
            payload = json.loads(res_json.stdout)
            self.assertTrue(payload["ok"])
            self.assertEqual([x["name"] for x in payload["observations"]], ["reachedCap"])
            self.assertTrue(payload["observations"][0]["ok"])

            unreach = Path(tmp) / "unreachable_obs.qnt"
            unreach.write_text(UNREACHABLE_OBS_SPEC, encoding="utf-8")
            res_unreach = run_cmd(
                [str(BIN), "check", str(unreach), "--max-samples", "500", "--coverage-traces", "15"],
                cwd=Path(tmp),
            )
            self.assertNotEqual(res_unreach.returncode, 0)
            self.assertIn("unreachable_observation", res_unreach.stderr)

            triv_obs = Path(tmp) / "trivial_obs.qnt"
            triv_obs.write_text(TRIVIAL_OBS_SPEC, encoding="utf-8")
            res_triv = run_cmd([str(BIN), "check", str(triv_obs)], cwd=Path(tmp))
            self.assertNotEqual(res_triv.returncode, 0)
            self.assertIn("trivial_observation", res_triv.stderr)

    def test_export_traces_writes_itf_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "clean_queue.qnt"
            spec.write_text(CLEAN_SPEC, encoding="utf-8")
            traces_dir = Path(tmp) / "traces"
            res = run_cmd(
                [
                    str(BIN),
                    "check",
                    str(spec),
                    "--max-samples",
                    "500",
                    "--coverage-traces",
                    "15",
                    "--export-traces",
                    str(traces_dir),
                    "--n-traces",
                    "5",
                    "--json",
                ],
                cwd=Path(tmp),
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            payload = json.loads(res.stdout)
            self.assertEqual(payload["exportedTraces"]["count"], 5)
            files = sorted(traces_dir.glob("trace_*.itf.json"))
            self.assertEqual(len(files), 5)
            first = json.loads(files[0].read_text(encoding="utf-8"))
            self.assertIn("states", first)

    def test_doctor_and_verify_backend_validation(self):
        res_doc = run_cmd([str(BIN), "doctor"], cwd=REPO_ROOT)
        self.assertEqual(res_doc.returncode, 0, res_doc.stderr + res_doc.stdout)
        for label in ("Python:", "Quint:", "Java:", "Lean/Lake:"):
            self.assertIn(label, res_doc.stdout)

        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "clean_queue.qnt"
            spec.write_text(CLEAN_SPEC, encoding="utf-8")
            res_bad = run_cmd(
                [str(BIN), "check", str(spec), "--exhaustive", "--verify-backend", "bogus"],
                cwd=Path(tmp),
            )
            self.assertNotEqual(res_bad.returncode, 0)

            sys.path.insert(0, str(SKILL_SCRIPTS))
            import quint_verify as qv

            args = qv.build_parser().parse_args(
                ["check", str(spec), "--exhaustive", "--verify-backend", "tlc"]
            )
            with mock.patch.object(qv, "resolve_java_binary", return_value=None):
                rc = qv.cmd_check(args)
            self.assertNotEqual(rc, 0)

    def test_stamps_git_commit_in_markdown_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "clean_queue.qnt"
            spec.write_text(CLEAN_SPEC, encoding="utf-8")

            # Inside a git repo: stamps short HEAD SHA in markdown & JSON
            res_git = run_cmd(
                [str(BIN), "check", str(spec), "--max-samples", "500", "--coverage-traces", "15", "--markdown"],
                cwd=REPO_ROOT,
            )
            self.assertEqual(res_git.returncode, 0, res_git.stderr + res_git.stdout)
            self.assertIn("**Audited Commit:**", res_git.stdout)

            res_git_json = run_cmd(
                [str(BIN), "check", str(spec), "--max-samples", "500", "--coverage-traces", "15", "--json"],
                cwd=REPO_ROOT,
            )
            self.assertEqual(res_git_json.returncode, 0, res_git_json.stderr + res_git_json.stdout)
            git_payload = json.loads(res_git_json.stdout)
            self.assertIsInstance(git_payload["gitCommit"], str)
            self.assertGreaterEqual(len(git_payload["gitCommit"]), 7)

            # Outside a git repo: gitCommit is None and no Audited Commit line
            res_nogit_json = run_cmd(
                [str(BIN), "check", str(spec), "--max-samples", "500", "--coverage-traces", "15", "--json"],
                cwd=Path(tmp),
            )
            self.assertEqual(res_nogit_json.returncode, 0, res_nogit_json.stderr + res_nogit_json.stdout)
            nogit_payload = json.loads(res_nogit_json.stdout)
            self.assertIsNone(nogit_payload["gitCommit"])


if __name__ == "__main__":
    unittest.main()
