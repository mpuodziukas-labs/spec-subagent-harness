"""Engine behavior tests plus pytest wrappers around verify.py and mutate.py."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harness.engine import compute_waves, run_spec, sequential_waves  # noqa: E402
from harness import checkpoint  # noqa: E402


def lk(i, key="R1", field="owner", expect="team-red", dep=(), **kw):
    return dict(id=i, domain="lookup", instruction="look up", depends_on=list(dep),
                args=dict(table="records.json", key=key, field=field), expect=expect, **kw)


def ct(i, pat="WARN", expect="3", dep=()):
    return dict(id=i, domain="count", instruction="count", depends_on=list(dep),
                args=dict(file="events.log", pattern=pat), expect=expect)


def spec(subs, mt=9, cb=64, goal="g"):
    return json.dumps(dict(goal=goal, max_turns=mt, char_budget=cb, subtasks=subs)).encode()


def run(script, *args, env=None):
    return subprocess.run([sys.executable, "-I", str(ROOT / script), *args],
                          capture_output=True, text=True, cwd=ROOT,
                          env=dict(os.environ, **(env or {})))


def test_verify_all_green():
    r = run("verify.py")
    last = r.stdout.strip().splitlines()[-1]
    m = re.fullmatch(r"VERIFY (\d+)/(\d+)", last)
    assert m, r.stdout
    assert m.group(1) == m.group(2) and int(m.group(2)) > 0, r.stdout
    assert r.returncode == 0


def test_every_mutant_is_killed():
    r = run("mutate.py")
    last = r.stdout.strip().splitlines()[-1]
    m = re.fullmatch(r"mutants killed (\d+)/(\d+)", last)
    assert m, r.stdout
    assert m.group(1) == m.group(2) and int(m.group(2)) == 44, r.stdout
    assert r.returncode == 0


def test_verify_fails_on_empty_case_list(tmp_path):
    (tmp_path / "expected.tsv").write_text("case\tverdict\tcode\tfailed\tnot_run\twave_turns\tbaseline_turns\n")
    r = run("verify.py", env={"CASES_DIR": str(tmp_path)})
    assert r.returncode != 0, r.stdout


def test_verify_fails_on_malformed_row(tmp_path):
    shutil.copytree(ROOT / "cases", tmp_path / "c")
    with open(tmp_path / "c" / "expected.tsv", "a") as f:
        f.write("broken-row\tPASS\n")
    r = run("verify.py", env={"CASES_DIR": str(tmp_path / "c")})
    assert r.returncode != 0, r.stdout


def test_verify_fails_on_unlisted_case_file(tmp_path):
    shutil.copytree(ROOT / "cases", tmp_path / "c")
    (tmp_path / "c" / "extra.json").write_text("{}")
    r = run("verify.py", env={"CASES_DIR": str(tmp_path / "c")})
    assert r.returncode != 0, r.stdout


def test_waves_follow_dependencies():
    subs = [lk("a"), ct("b", dep=["a"]), ct("c", dep=["a"]), ct("d", dep=["b", "c"])]
    assert compute_waves(subs) == [["a"], ["b", "c"], ["d"]]
    assert sequential_waves(subs) == [["a"], ["b"], ["c"], ["d"]]


def test_turn_counts_depend_on_the_spec_not_a_constant():
    seen = set()
    for n in (1, 2, 3, 5):
        subs = [ct(f"t{i}") for i in range(n)]
        rep = run_spec(spec(subs))
        assert rep["verdict"] == "PASS", rep
        assert rep["compare"]["wave_turns"] == 1
        assert rep["compare"]["baseline_turns"] == n
        seen.add(rep["compare"]["baseline_turns"])
    assert len(seen) == 4


def test_empty_goal_gets_no_comparison():
    rep = run_spec(spec([ct("a")], goal="   "))
    assert rep["verdict"] == "FAIL" and rep["code"] == "SPEC_EMPTY"
    assert rep["compare"] is None


def test_plan_follows_the_spec_not_a_template():
    one = run_spec(spec([ct("a"), ct("b", dep=["a"])]))
    two = run_spec(spec([ct("x"), ct("y"), ct("z", dep=["x", "y"])]))
    assert one["waves"] == [["a"], ["b"]]
    assert two["waves"] == [["x", "y"], ["z"]]


@pytest.mark.parametrize("budget", [1, 2, 3])
def test_budget_is_checked_before_every_wave(budget):
    subs = [ct("a"), ct("b", dep=["a"]), ct("c", dep=["b"]), ct("d", dep=["c"])]
    rep = run_spec(spec(subs, mt=budget))
    turns = [e for e in rep["events"] if e[1] == "turn"]
    assert len(turns) == budget
    assert rep["code"] == "TURN_BUDGET" and rep["verdict"] == "FAIL"
    assert rep["not_run"] == [s["id"] for s in subs][budget:]


def test_budget_exactly_enough_passes():
    subs = [ct("a"), ct("b", dep=["a"])]
    rep = run_spec(spec(subs, mt=2))
    assert rep["verdict"] == "PASS" and rep["code"] is None


def test_wave_members_overlap_in_event_order():
    rep = run_spec(spec([ct("a"), ct("b"), ct("c")]))
    kinds = [e[1] for e in rep["events"] if e[1] in ("start", "finish")]
    assert kinds == ["start"] * 3 + ["finish"] * 3
    assert rep["max_concurrent"] == 3


def test_failure_is_isolated_and_finished_results_survive():
    subs = [lk("a"), lk("b", key="R99"), ct("c"), ct("d", dep=["b"]), ct("e", dep=["a"])]
    rep = run_spec(spec(subs))
    res = rep["results"]
    assert rep["verdict"] == "FAIL"
    assert res["a"]["status"] == "ok" and res["a"]["output"] == "team-red"
    assert res["c"]["status"] == "ok" and res["c"]["output"] == "3"
    assert res["e"]["status"] == "ok"
    assert (res["b"]["status"], res["b"]["code"]) == ("failed", "WORKER_ERROR")
    assert (res["d"]["status"], res["d"]["code"]) == ("skipped", "DEP_FAILED")


def test_dependents_of_a_failed_subtask_are_skipped_transitively():
    subs = [lk("a", key="R99"), ct("b", dep=["a"]), ct("c", dep=["b"])]
    rep = run_spec(spec(subs))
    assert rep["results"]["b"]["code"] == "DEP_FAILED"
    assert rep["results"]["c"]["code"] == "DEP_FAILED"
    assert rep["compare"]["wave_turns"] == 1


def test_timeout_is_reported_and_others_finish():
    slow = lk("a")
    slow["args"]["delay"] = 5
    slow["timeout_s"] = 0.2
    rep = run_spec(spec([slow, ct("b")]))
    assert rep["results"]["a"]["code"] == "WORKER_TIMEOUT"
    assert rep["results"]["b"]["status"] == "ok"
    assert rep["verdict"] == "FAIL"


def test_output_over_budget_is_named():
    rep = run_spec(spec([lk("a", key="R3", field="note", expect="x" * 130)], cb=20))
    assert rep["results"]["a"]["code"] == "OUTPUT_OVER_BUDGET"


def test_echo_does_not_pass_the_verifier():
    st = lk("a", expect="team-zzz")
    st["instruction"] = "The owner of R1 is team-zzz."
    rep = run_spec(spec([st]))
    assert rep["results"]["a"]["code"] == "VERIFY_FAILED"


def test_count_verifier_rejects_noncanonical_number():
    rep = run_spec(spec([ct("a", expect="03")]))
    assert rep["results"]["a"]["code"] == "VERIFY_FAILED"


def test_rule_domain_computes_both_sides():
    def rl(i, v, e):
        return dict(id=i, domain="rule", instruction="r", depends_on=[],
                    args=dict(rule="port_range", value=v), expect=e)
    rep = run_spec(spec([rl("a", 1024, "ok"), rl("b", 65536, "violation"), rl("c", 80, "ok")]))
    assert rep["results"]["a"]["status"] == "ok"
    assert rep["results"]["b"]["status"] == "ok"
    assert rep["results"]["c"]["code"] == "VERIFY_FAILED"


def test_baseline_and_waves_agree_on_outputs():
    subs = [lk("a"), ct("b"), ct("c", dep=["a", "b"])]
    rep = run_spec(spec(subs))
    assert rep["baseline_outputs"] == {k: v["output"] for k, v in rep["results"].items()}


def test_checkpoint_roundtrip_and_resume(tmp_path):
    ck = str(tmp_path / "ck.json")
    subs = [lk("a"), ct("b", dep=["a"]), ct("c", dep=["b"])]
    first = run_spec(spec(subs, mt=1), ckpt=ck)
    assert first["code"] == "TURN_BUDGET"
    assert not Path(ck + ".tmp").exists()
    second = run_spec(spec(subs, mt=3), ckpt=ck, resume=True)
    assert second["verdict"] == "PASS", second
    assert second["resumed"] == ["a"]
    started = [e[2] for e in second["events"] if e[1] == "start"]
    assert "a" not in started and started == ["b", "c"]


def test_tampered_checkpoint_is_refused(tmp_path):
    ck = tmp_path / "ck.json"
    subs = [lk("a"), ct("b", dep=["a"])]
    run_spec(spec(subs, mt=1), ckpt=str(ck))
    doc = json.loads(ck.read_text())
    doc["body"]["done"]["a"] = "team-evil"
    ck.write_text(json.dumps(doc))
    rep = run_spec(spec(subs), ckpt=str(ck), resume=True)
    assert rep["verdict"] == "FAIL" and rep["code"] == "CHECKPOINT_TAMPERED"
    assert not [e for e in rep["events"] if e[1] == "start"]


def test_forged_checkpoint_with_valid_hash_fails_reverification(tmp_path):
    ck = tmp_path / "ck.json"
    subs = [lk("a"), ct("b", dep=["a"])]
    run_spec(spec(subs, mt=1), ckpt=str(ck))
    body = json.loads(ck.read_text())["body"]
    body["done"]["a"] = "team-evil"
    ck.write_text(json.dumps(dict(body=body, sha256=checkpoint.digest(body))))
    rep = run_spec(spec(subs), ckpt=str(ck), resume=True)
    assert rep["code"] == "CHECKPOINT_TAMPERED"


def test_checkpoint_for_another_spec_is_refused(tmp_path):
    ck = str(tmp_path / "ck.json")
    run_spec(spec([lk("a"), ct("b", dep=["a"])], mt=1), ckpt=ck)
    rep = run_spec(spec([lk("a"), ct("z", dep=["a"])]), ckpt=ck, resume=True)
    assert rep["code"] == "CHECKPOINT_MISMATCH"


def test_resume_without_checkpoint_fails_closed(tmp_path):
    rep = run_spec(spec([ct("a")]), ckpt=str(tmp_path / "none.json"), resume=True)
    assert rep["verdict"] == "FAIL" and rep["code"] == "CHECKPOINT_MISSING"
