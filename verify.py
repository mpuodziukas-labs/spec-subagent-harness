"""The one command: runs every case in cases/expected.tsv plus the cross-cutting checks.

Last line is `VERIFY N/N`. Exit 1 on any miss, on an empty or malformed case list,
and on a case file that is not listed. CASES_DIR overrides the case folder (tests use it)."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from harness import checkpoint  # noqa: E402
from harness.engine import run_spec, spec_sha  # noqa: E402
from harness.spec import validate  # noqa: E402

CASES = Path(os.environ.get("CASES_DIR") or ROOT / "cases")
HEADER = ["case", "verdict", "code", "failed", "not_run", "wave_turns", "baseline_turns"]
NAMED = {"SPEC_EMPTY", "SPEC_TYPE", "DUP_ID", "DEP_UNKNOWN", "DEP_CYCLE", "BUDGET_INVALID",
         "DOMAIN_UNKNOWN", "OVERSIZE", "TURN_BUDGET", "WORKER_ERROR", "WORKER_TIMEOUT",
         "OUTPUT_OVER_BUDGET", "VERIFY_FAILED", "DEP_FAILED"}

ok = total = 0


def check(name, passed, detail=""):
    global ok, total
    total += 1
    ok += bool(passed)
    if not passed:
        print(f"FAIL {name}" + (f": {detail}" if detail else ""))
    return bool(passed)


def load_expected():
    path = CASES / "expected.tsv"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None, "expected.tsv missing"
    if not lines or lines[0].split("\t") != HEADER:
        return None, "expected.tsv header is wrong"
    rows = {}
    for line in lines[1:]:
        f = line.split("\t")
        if len(f) != len(HEADER) or not f[0] or f[0] in rows or f[1] not in ("PASS", "FAIL"):
            return None, f"malformed row: {line!r}"
        for col in (5, 6):
            if f[col] != "-" and not f[col].isdigit():
                return None, f"malformed turn count in row: {line!r}"
        rows[f[0]] = f
    if not rows:
        return None, "case list is empty"
    return rows, ""


def events_by_wave(events):
    segs = []
    for e in events:
        if e[1] == "turn":
            segs.append([])
        elif segs:
            segs[-1].append(e)
    return segs


def ordering_ok(spec, events):
    start = {e[2]: e[0] for e in events if e[1] == "start"}
    finish = {e[2]: e[0] for e in events if e[1] == "finish"}
    deps = {s["id"]: s["depends_on"] for s in spec["subtasks"]}
    return all(d in finish and finish[d] < start[i] for i in start for d in deps[i])


def overlap_ok(events):
    for seg in events_by_wave(events):
        starts = [e[0] for e in seg if e[1] == "start"]
        finishes = [e[0] for e in seg if e[1] == "finish"]
        if len(starts) >= 2 and max(starts) > min(finishes):
            return False
    return True


def split(cell):
    return [] if cell == "-" else cell.split(",")


def run_case(name, row):
    """Return (problems, report line)."""
    raw = (CASES / f"{name}.json").read_bytes()
    try:
        rep = run_spec(raw)
    except Exception as exc:
        return [f"run crashed: {type(exc).__name__}: {exc}"], ""
    bad = []
    _, verdict, code, failed, not_run, wt, bt = row
    if rep["verdict"] != verdict:
        bad.append(f"verdict {rep['verdict']} != {verdict}")
    if (rep["code"] or "-") != code:
        bad.append(f"code {rep['code']} != {code}")
    got_failed = sorted(f"{i}:{r['code']}" for i, r in rep["results"].items() if r["status"] in ("failed", "skipped"))
    if got_failed != sorted(split(failed)):
        bad.append(f"failed {got_failed} != {split(failed)}")
    if sorted(rep["not_run"]) != sorted(split(not_run)):
        bad.append(f"not_run {rep['not_run']} != {split(not_run)}")
    if wt == "-":
        if rep["compare"] is not None:
            bad.append("comparison present for an invalid spec")
    else:
        c = rep["compare"] or {}
        if (c.get("wave_turns"), c.get("baseline_turns")) != (int(wt), int(bt)):
            bad.append(f"turns {c} != wave {wt} baseline {bt}")
        spec = json.loads(raw)
        n_turn = sum(1 for e in rep["events"] if e[1] == "turn")
        if n_turn > spec["max_turns"]:
            bad.append(f"{n_turn} turns ran, budget {spec['max_turns']}")
        if not ordering_ok(spec, rep["events"]):
            bad.append("a subtask started before a dependency finished")
        if not overlap_ok(rep["events"]):
            bad.append("wave members did not overlap in event order")
        for s in spec["subtasks"]:
            r = rep["results"][s["id"]]
            if r["status"] == "ok" and r["output"] != s["expect"]:
                bad.append(f"{s['id']} marked ok but output {r['output']!r} != expect")
        if verdict == "PASS":
            outs = {i: r["output"] for i, r in rep["results"].items()}
            if rep["baseline_outputs"] != outs:
                bad.append("baseline outputs differ from wave outputs")
            if rep["baseline_max_concurrent"] != 1:
                bad.append("baseline was not sequential")
    line = (f"{name} {rep['verdict']} code={rep['code'] or '-'} failed={','.join(got_failed) or '-'} "
            f"wave_turns={(rep['compare'] or {}).get('wave_turns', '-')} "
            f"baseline_turns={(rep['compare'] or {}).get('baseline_turns', '-')}")
    return bad, line


def checkpoint_scenarios():
    base = json.loads((CASES / "turn-budget-1.json").read_text())
    base["max_turns"] = 3
    short = json.dumps(dict(base, max_turns=1)).encode()
    full = json.dumps(base).encode()
    with tempfile.TemporaryDirectory() as d:
        ck = str(Path(d) / "ck.json")
        first = run_spec(short, ckpt=ck)
        check("checkpoint: budget halt leaves a checkpoint after wave 1",
              first["code"] == "TURN_BUDGET" and Path(ck).exists() and not Path(ck + ".tmp").exists())
        second = run_spec(full, ckpt=ck, resume=True)
        started = [e[2] for e in second["events"] if e[1] == "start"]
        check("checkpoint: resume skips the finished subtask and runs the rest",
              second["verdict"] == "PASS" and second["resumed"] == ["a"] and started == ["b", "c"],
              json.dumps([second["verdict"], second["resumed"], started]))
        run_spec(short, ckpt=ck)
        doc = json.loads(Path(ck).read_text())
        doc["body"]["turns"] = 0
        Path(ck).write_text(json.dumps(doc))
        t = run_spec(full, ckpt=ck, resume=True)
        check("checkpoint: edited file (hash mismatch) is refused and nothing runs",
              t["code"] == "CHECKPOINT_TAMPERED" and not [e for e in t["events"] if e[1] == "start"], str(t["code"]))
        body = doc["body"]
        body["turns"], body["done"]["a"] = 1, "team-evil"
        Path(ck).write_text(json.dumps(dict(body=body, sha256=checkpoint.digest(body))))
        t = run_spec(full, ckpt=ck, resume=True)
        check("checkpoint: forged file with a valid hash fails re-verification", t["code"] == "CHECKPOINT_TAMPERED", str(t["code"]))
        run_spec(short, ckpt=ck)
        other = dict(base, subtasks=base["subtasks"][:2])
        t = run_spec(json.dumps(other).encode(), ckpt=ck, resume=True)
        check("checkpoint: file from another spec is refused", t["code"] == "CHECKPOINT_MISMATCH", str(t["code"]))
        t = run_spec(full, ckpt=str(Path(d) / "absent.json"), resume=True)
        check("checkpoint: resume with no file fails closed", t["code"] == "CHECKPOINT_MISSING", str(t["code"]))


def mk(subs, **over):
    return json.dumps(dict(dict(goal="g", max_turns=9, char_budget=64, subtasks=subs), **over)).encode()


def lk(i, delay=None, **kw):
    args = dict(table="records.json", key="R1", field="region")
    if delay is not None:
        args["delay"] = delay
    return dict(id=i, domain="lookup", instruction="look up", depends_on=[], args=args, expect="eu-1", **kw)


def rl(i):
    return dict(id=i, domain="rule", instruction="check", depends_on=[],
                args=dict(rule="name_length", value=5), expect="ok")


def sub_code(raw, key="a"):
    r = run_spec(raw)
    return r["code"] or r["results"][key]["code"] or r["verdict"]


def limit_scenarios():
    """Each limit is tested at the limit (accepted) and one past it (refused)."""
    check("limit: output of exactly char_budget characters passes", sub_code(mk([lk("a")], char_budget=4)) == "PASS")
    check("limit: output one character over char_budget fails", sub_code(mk([lk("a")], char_budget=3)) == "OUTPUT_OVER_BUDGET")
    check("limit: 50 subtasks accepted", run_spec(mk([rl(f"s{n}") for n in range(50)]))["verdict"] == "PASS")
    check("limit: 51 subtasks refused", run_spec(mk([rl(f"s{n}") for n in range(51)]))["code"] == "OVERSIZE")
    one = mk([lk("a")])
    check("limit: spec of exactly 65536 bytes accepted", run_spec(one + b" " * (65536 - len(one)))["verdict"] == "PASS")
    check("limit: spec of 65537 bytes refused", run_spec(one + b" " * (65537 - len(one)))["code"] == "OVERSIZE")
    for value, want in (("60", "PASS"), ("60.5", "BUDGET_INVALID"), ("0", "BUDGET_INVALID"), ("1e999", "BUDGET_INVALID")):
        got = sub_code(mk([lk("a", timeout_s="TMO")]).replace(b'"TMO"', value.encode()))
        check(f"limit: timeout_s {value} gives {want}", got == want, got)
    check("limit: a 0.2 s worker passes under the default timeout", sub_code(mk([lk("a", delay=0.2)])) == "PASS")
    check("limit: delay over 60 is refused as a worker error", sub_code(mk([lk("a", delay=61, timeout_s=0.3)])) == "WORKER_ERROR")
    check("limit: boolean delay is refused as a worker error", sub_code(mk([lk("a", delay=True, timeout_s=0.3)])) == "WORKER_ERROR")
    path = mk([dict(lk("a"), domain="count", args=dict(file="../fixtures/events.log", pattern="WARN"), expect="3")])
    check("limit: a path outside fixtures/ is refused", sub_code(path) == "WORKER_ERROR")
    for ch in "\u2800\u3164\u034f\u115f\u1160\uffa0":
        check(f"limit: goal made of U+{ord(ch):04X} is blank", run_spec(mk([lk("a")], goal=ch * 3))["code"] == "SPEC_EMPTY")


def resume_scenarios():
    base = json.loads((CASES / "turn-budget-1.json").read_text())

    def raw(**over):
        return json.dumps(dict(base, **over)).encode()

    def attempt(data, ck):
        try:
            r = run_spec(data, ckpt=ck, resume=True)
        except Exception as exc:
            return f"CRASH {type(exc).__name__}", []
        return r["code"] or r["verdict"], [e[2] for e in r["events"] if e[1] == "start"]

    sha = spec_sha(validate(raw()))
    with tempfile.TemporaryDirectory() as d:
        ck = str(Path(d) / "ck.json")
        run_spec(raw(max_turns=1), ckpt=ck)
        got = attempt(raw(max_turns=1), ck)
        check("resume: recorded turns count against max_turns", got == ("TURN_BUDGET", []), str(got))
        got = attempt(raw(max_turns=2), ck)
        check("resume: one turn left runs one wave then halts", got == ("TURN_BUDGET", ["b"]), str(got))
        got = attempt(raw(goal="other"), ck)
        check("resume: a changed goal is a different spec", got[0] == "CHECKPOINT_MISMATCH", str(got))
        good = dict(spec_sha=sha, turns=1, done={"a": "team-red"})
        forged = {
            "boolean turns": dict(good, turns=True),
            "negative turns": dict(good, turns=-1),
            "non-string output": dict(good, done={"a": "team-red", "b": 3}),
            "extra key": dict(good, extra=1),
            "non-ASCII digit count": dict(good, done={"a": "team-red", "b": "²"}),
            "4300+ digit count": dict(good, done={"a": "team-red", "b": "9" * 5000}),
            "done entry with an unfinished dependency": dict(good, done={"b": "3"}),
        }
        for label, body in forged.items():
            Path(ck).write_text(json.dumps(dict(body=body, sha256=checkpoint.digest(body))))
            got = attempt(raw(max_turns=3), ck)
            check(f"resume: forged checkpoint ({label}) is refused", got == ("CHECKPOINT_TAMPERED", []), str(got))
        for label, exp in (("leading zero", "03"), ("non-ASCII digit", "²")):
            other = json.dumps(dict(base, max_turns=3, subtasks=[
                dict(s, expect=exp) if s["id"] == "b" else s for s in base["subtasks"]])).encode()
            body = dict(spec_sha=spec_sha(validate(other)), turns=1, done={"a": "team-red", "b": exp})
            Path(ck).write_text(json.dumps(dict(body=body, sha256=checkpoint.digest(body))))
            got = attempt(other, ck)
            check(f"resume: a recorded count with a {label} is refused even when the spec expects it",
                  got == ("CHECKPOINT_TAMPERED", []), str(got))
        run_spec(Path(CASES / "verify-failed.json").read_bytes(), ckpt=ck)
        check("checkpoint: a failed output is not recorded as done", "a" not in json.loads(Path(ck).read_text())["body"]["done"])
        sub = Path(d) / "folder"
        sub.mkdir()
        r = run_spec(raw(), ckpt=str(sub))
        check("checkpoint: a directory path is refused by name and leaves no .tmp",
              r["code"] == "CHECKPOINT_PATH" and not Path(str(sub) + ".tmp").exists(), str(r["code"]))
        r = subprocess.run([sys.executable, "-I", str(ROOT / "run.py"), str(CASES / "turn-budget-1.json"),
                            "--checkpoint", str(Path(d) / "nodir" / "x.json"), "--resume"], capture_output=True, text=True)
        check("run.py: a checkpoint path in a missing folder exits 2 with a named code",
              r.returncode == 2 and "CHECKPOINT_PATH" in r.stdout and "Traceback" not in r.stderr, r.stdout + r.stderr)


def cli_smoke(rows):
    # a child that was handed a flag must not spawn another child (no unbounded recursion)
    if len(sys.argv) == 1:
        r = subprocess.run([sys.executable, "-I", str(ROOT / "verify.py"), "--bogus"],
                           capture_output=True, text=True, timeout=120)
        check("verify.py with an unknown flag exits 2 and prints a usage line",
              r.returncode == 2 and r.stdout.startswith("usage:"), r.stdout)
    r = subprocess.run([sys.executable, "-I", str(ROOT / "run.py"), str(CASES / "clean-fanout.json")],
                       capture_output=True, text=True)
    row = rows["clean-fanout"]
    want = f"turns (counted): wave={row[5]} baseline={row[6]}"
    check("run.py prints counted turns for both runners and exits 0 on PASS",
          r.returncode == 0 and want in r.stdout.splitlines(), r.stdout)
    r = subprocess.run([sys.executable, "-I", str(ROOT / "run.py"), str(CASES / "worker-error.json")],
                       capture_output=True, text=True)
    check("run.py exits 1 on FAIL", r.returncode == 1 and "verdict: FAIL" in r.stdout, r.stdout)


def main():
    if len(sys.argv) > 1:
        print("usage: python3 verify.py   (takes no arguments; CASES_DIR picks another case folder)")
        return 2
    rows, why = load_expected()
    if rows is None:
        check("case list", False, why)
        print(f"VERIFY {ok}/{total}")
        return 1
    listed = set(rows)
    on_disk = {p.stem for p in CASES.glob("*.json")}
    check("every case file is listed and every listed case exists", listed == on_disk,
          f"unlisted={sorted(on_disk - listed)} missing={sorted(listed - on_disk)}")
    if listed != on_disk:
        print(f"VERIFY {ok}/{total}")
        return 1
    check("at least 12 cases", len(rows) >= 12, str(len(rows)))
    seen = {r[2] for r in rows.values()} | {c.split(":")[1] for r in rows.values() for c in split(r[3])}
    check("every named failure code has a case", NAMED <= seen, f"missing={sorted(NAMED - seen)}")
    clean = 0
    baselines, waves = set(), set()
    for name in sorted(rows):
        bad, line = run_case(name, rows[name])
        check(f"case {name}", not bad, "; ".join(bad))
        if not bad:
            print(f"ok   {line}")
            if rows[name][1] == "PASS":
                clean += 1
                waves.add(rows[name][5])
                baselines.add(rows[name][6])
    check("clean cases exist and their turn counts are not one constant",
          clean >= 3 and len(baselines) > 1 and len(waves) > 1, f"clean={clean}")
    fan = run_spec((CASES / "clean-fanout.json").read_bytes())
    check("independent subtasks overlapped and the baseline did not",
          fan["max_concurrent"] == 3 and fan["baseline_max_concurrent"] == 1,
          f"{fan['max_concurrent']} {fan['baseline_max_concurrent']}")
    check("wave runner used fewer counted turns than the baseline on the fan-out case",
          fan["compare"]["wave_turns"] < fan["compare"]["baseline_turns"])
    checkpoint_scenarios()
    limit_scenarios()
    resume_scenarios()
    cli_smoke(rows)
    print(f"VERIFY {ok}/{total}")
    return 0 if ok == total and total > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
