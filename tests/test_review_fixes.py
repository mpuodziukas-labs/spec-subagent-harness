"""Regression tests for the findings of the two adversarial reviews."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harness import checkpoint  # noqa: E402
from harness.engine import run_spec, spec_sha  # noqa: E402
from harness.spec import is_blank, validate  # noqa: E402

BASE = json.loads((ROOT / "cases" / "turn-budget-1.json").read_text())
BASE["max_turns"] = 3
RAW = json.dumps(BASE).encode()


def forge(path, done, turns=1):
    checkpoint.write(str(path), spec_sha(validate(RAW)), done, turns)


def py(script, *args):
    return subprocess.run([sys.executable, "-I", str(ROOT / script), *args], capture_output=True, text=True)


@pytest.mark.parametrize("out", ["²", "٣", pytest.param("9" * 5000, id="huge"), "03"])
def test_forged_non_ascii_or_noncanonical_count_is_tampered(tmp_path, out):
    ck = tmp_path / "ck.json"
    forge(ck, {"a": "team-red", "b": out})
    rep = run_spec(RAW, ckpt=str(ck), resume=True)
    assert rep["code"] == "CHECKPOINT_TAMPERED", rep["code"]


def test_forged_done_with_unfinished_dependency_is_tampered(tmp_path):
    ck = tmp_path / "ck.json"
    forge(ck, {"b": "3"})
    assert run_spec(RAW, ckpt=str(ck), resume=True)["code"] == "CHECKPOINT_TAMPERED"


@pytest.mark.parametrize("resume", [False, True])
@pytest.mark.parametrize("kind", ["directory", "missing-parent"])
def test_bad_checkpoint_path_exits_2_with_a_named_code(tmp_path, kind, resume):
    spec = tmp_path / "spec.json"
    spec.write_bytes(RAW)
    if kind == "directory":
        target = tmp_path / "d"
        target.mkdir()
    else:
        target = tmp_path / "nodir" / "x.json"
    args = [str(spec), "--checkpoint", str(target)] + (["--resume"] if resume else [])
    r = py("run.py", *args)
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert "CHECKPOINT_PATH" in r.stdout and "Traceback" not in r.stderr
    assert not Path(str(target) + ".tmp").exists()
    assert not (tmp_path / "nodir").exists()


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root can write to /dev")
def test_unwritable_checkpoint_folder_is_a_named_refusal_not_a_traceback():
    rep = run_spec(RAW, ckpt="/dev/null")
    assert (rep["verdict"], rep["code"]) == ("FAIL", "CHECKPOINT_PATH")


def test_mutate_refuses_unknown_flag_before_doing_any_work():
    r = py("mutate.py", "--bogus")
    assert r.returncode == 2 and "usage" in r.stdout and "control" not in r.stdout


def timeout_spec(value):
    sub = dict(BASE["subtasks"][0], timeout_s="TMO")
    doc = dict(BASE, subtasks=[sub])
    return json.dumps(doc).replace('"TMO"', value).encode()


@pytest.mark.parametrize("value", ["1e999", "60.5", "0", "-1"])
def test_timeout_must_be_finite_positive_and_capped(value):
    assert run_spec(timeout_spec(value))["code"] == "BUDGET_INVALID"


def test_timeout_at_the_cap_is_accepted():
    assert run_spec(timeout_spec("60"))["verdict"] == "PASS"


@pytest.mark.parametrize("ch", ["\u2800", "\u3164", "\u034f", "\u115f", "\u1160", "\uffa0"])
def test_blank_looking_fillers_are_blank(ch):
    assert is_blank(ch * 3)
    doc = dict(BASE, goal=ch * 3)
    assert run_spec(json.dumps(doc).encode())["code"] == "SPEC_EMPTY"


def test_verify_unknown_flag_exits_2_with_usage():
    r = py("verify.py", "--bogus")
    assert r.returncode == 2 and "usage" in (r.stdout + r.stderr).lower()
