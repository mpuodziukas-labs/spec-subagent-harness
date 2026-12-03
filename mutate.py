"""Mutation check: copy the source to .tmp/, prove the control is GREEN, apply single-change
mutants one at a time, and require verify.py to go RED on each.

Last line: `mutants killed K/K`."""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WORK = ROOT / ".tmp"
COPY = ["harness", "cases", "fixtures", "verify.py", "run.py"]
TIMEOUT_S = 180

MUTANTS = [
    ("turn budget checked once, before the second turn only", "harness/engine.py",
     "if max_turns is not None and turns >= max_turns:",
     "if max_turns is not None and turns == 1 and turns >= max_turns:"),
    ("failure isolation removed", "harness/engine.py",
     "except Exception:", "except AssertionError:"),
    ("verifier replaced by always-true", "harness/workers.py",
     'return VERIFIERS[st["domain"]](output, st["expect"])', "return True"),
    ("dependency ordering ignored", "harness/engine.py",
     'all(d in done for d in s["depends_on"])', "True"),
    ("cycle check removed", "harness/spec.py",
     "if not ready:", "if False:"),
    ("checkpoint hash check removed", "harness/checkpoint.py",
     'if digest(body) != doc["sha256"]:', "if False:"),
    ("baseline turn count replaced by a constant", "harness/engine.py",
     '"baseline_turns": count_turns(base_rep["events"]),', '"baseline_turns": 7,'),
    ("wave members run one after another", "harness/engine.py",
     'outs = await asyncio.gather(*(run_one(s, spec["char_budget"], events, clock) for s in runnable))',
     'outs = [await run_one(s, spec["char_budget"], events, clock) for s in runnable]'),
    ("worker timeout removed", "harness/engine.py",
     'timeout=st.get("timeout_s", DEFAULT_TIMEOUT_S)', "timeout=None"),
    ("output char budget check removed", "harness/engine.py",
     "if len(out) > budget:", "if False:"),
    ("dependents of a failed subtask still run", "harness/engine.py",
     'if any(d not in ok_ids for d in by_id[i]["depends_on"]):', "if False:"),
    ("resume re-runs finished subtasks", "harness/engine.py",
     "todo = [i for i in wave if i not in results]", "todo = [i for i in wave]"),
    ("duplicate id check removed", "harness/spec.py",
     "if len(ids) != len(set(ids)):", "if False:"),
    ("a failed subtask no longer fails the verdict", "harness/engine.py",
     '"PASS" if halt is None and all_ok else "FAIL"', '"PASS" if halt is None else "FAIL"'),
    ("resume trusts recorded outputs without re-verifying", "harness/engine.py",
     "if i not in by_id or not verify_output(by_id[i], out):", "if i not in by_id:"),
    ("checkpoint spec match check removed", "harness/engine.py",
     'if body["spec_sha"] != spec_sha(spec):', "if False:"),
    ("blank goal check weakened to empty string only", "harness/spec.py",
     'if is_blank(doc["goal"]):', 'if not doc["goal"]:'),
    ("zero-width characters no longer count as blank", "harness/spec.py",
     '("Cf", "Cc", "Zs", "Zl", "Zp")', '("Zs",)'),
    ("output budget boundary off by one", "harness/engine.py",
     "if len(out) > budget:", "if len(out) >= budget:"),
    ("checkpoint spec hash ignores the goal", "harness/engine.py",
     '("goal", "char_budget", "subtasks")', '("char_budget", "subtasks")'),
    ("resume forgets the recorded turns", "harness/engine.py",
     'done, turns0 = body["done"], body["turns"]', 'done, turns0 = body["done"], 0'),
    ("checkpoint stores outputs that did not pass", "harness/engine.py",
     'if r["status"] == "ok"}\n            checkpoint.write', 'if r["output"] is not None}\n            checkpoint.write'),
    ("fixture allowlist off", "harness/workers.py",
     "name not in {p.name for p in FIXTURES.iterdir()}", "False"),
    ("count verifier accepts non-ASCII digits", "harness/workers.py",
     "output.isascii() and ", ""),
    ("count verifier accepts a leading zero", "harness/workers.py",
     '(output == "0" or output[0] != "0")', "True"),
    ("delay upper bound off", "harness/workers.py",
     "or not 0 <= delay <= MAX_DELAY_S", "or not 0 <= delay"),
    ("boolean delay allowed", "harness/workers.py",
     "if isinstance(delay, bool) or not", "if not"),
    ("subtask cap 51", "harness/spec.py", "MAX_SUBTASKS = 50", "MAX_SUBTASKS = 51"),
    ("spec byte cap plus one", "harness/spec.py", "MAX_SPEC_BYTES = 65536", "MAX_SPEC_BYTES = 65537"),
    ("zero timeout valid", "harness/spec.py", 's.get("timeout_s", 1) <= 0', 's.get("timeout_s", 1) < 0'),
    ("timeout cap removed", "harness/spec.py", "MAX_TIMEOUT_S = 60", "MAX_TIMEOUT_S = float('inf')"),
    ("timeout cap plus one", "harness/spec.py", "MAX_TIMEOUT_S = 60", "MAX_TIMEOUT_S = 61"),
    ("blank filler characters no longer blank", "harness/spec.py", "c in FILLERS or ", ""),
    ("hangul jungseong and halfwidth fillers no longer blank", "harness/spec.py", "\\u115f\\u1160\\uffa0\"", "\\u115f\""),
    ("checkpoint tolerates boolean turns", "harness/checkpoint.py",
     'or isinstance(body["turns"], bool)', "or False"),
    ("checkpoint tolerates negative turns", "harness/checkpoint.py",
     'or body["turns"] < 0', "or False"),
    ("checkpoint allows non-string outputs", "harness/checkpoint.py",
     "or not all(isinstance(v, str) for v in done.values())", "or False"),
    ("checkpoint allows extra keys", "harness/checkpoint.py",
     'set(body) != {"spec_sha", "turns", "done"} or', "False or"),
    ("recorded subtask with an unfinished dependency accepted", "harness/engine.py",
     'if any(d not in body["done"] for d in by_id[i]["depends_on"]):', "if False:"),
    ("checkpoint path check removed", "harness/engine.py",
     "if ckpt and (os.path.isdir(ckpt) or", "if False and (os.path.isdir(ckpt) or"),
    ("default worker timeout 0.0001 s", "harness/engine.py",
     "DEFAULT_TIMEOUT_S = 2.0", "DEFAULT_TIMEOUT_S = 0.0001"),
    ("event clock turn count restarts at zero", "harness/engine.py",
     "events, clock, turns, halt = [], itertools.count(1), turns0, None",
     "events, clock, turns, halt = [], itertools.count(1), 0, None"),
    ("verify.py ignores an unknown flag", "verify.py", "if len(sys.argv) > 1:", "if False:"),
    ("run.py exits 1 on a bad checkpoint path", "run.py",
     'fail = 2 if rep["code"] == "CHECKPOINT_PATH" else 1', "fail = 1"),
]


def verify(tree):
    try:
        r = subprocess.run([sys.executable, "-I", str(tree / "verify.py")],
                           capture_output=True, text=True, timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    last = (r.stdout.strip().splitlines() or [""])[-1]
    return r.returncode, last


def fresh(name):
    # copies overwrite an earlier run's files; .tmp/ is gitignored
    tree = WORK / name
    tree.mkdir(parents=True, exist_ok=True)
    for item in COPY:
        src = ROOT / item
        if src.is_dir():
            shutil.copytree(src, tree / item, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(src, tree / item)
    return tree


def main():
    if len(sys.argv) > 1:
        print("usage: python3 mutate.py   (takes no arguments)")
        return 2
    control = fresh("control")
    crc, cline = verify(control)
    print(f"control: rc={crc} {cline}")
    if crc != 0:
        print("MUTATION FAIL: control is not GREEN")
        return 1
    killed = 0
    for i, (name, rel, old, new) in enumerate(MUTANTS):
        tree = fresh(f"mutant-{i:02d}")
        target = tree / rel
        text = target.read_text()
        if text.count(old) != 1:
            print(f"MUTATION FAIL: could not isolate mutant '{name}' ({text.count(old)} matches)")
            return 1
        target.write_text(text.replace(old, new))
        mrc, mline = verify(tree)
        dead = mrc != 0
        killed += dead
        print(f"{'killed  ' if dead else 'SURVIVED'} {name}: rc={mrc} {mline}")
    print(f"mutants killed {killed}/{len(MUTANTS)}")
    return 0 if killed == len(MUTANTS) else 1


if __name__ == "__main__":
    sys.exit(main())
