"""Run one spec: python3 run.py SPEC.json [--checkpoint PATH] [--resume] [--json]

Runs the wave runner and the sequential baseline on the same spec and prints
both turn counts, counted from recorded turn events. Exit 0 only on PASS."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness.engine import run_spec  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("spec")
    ap.add_argument("--checkpoint", help="write a checkpoint here after each wave")
    ap.add_argument("--resume", action="store_true", help="skip subtasks finished in the checkpoint")
    ap.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = ap.parse_args(argv)
    try:
        raw = Path(args.spec).read_bytes()
    except OSError as err:
        print(f"verdict: FAIL code=SPEC_UNREADABLE {err.strerror}")
        return 1
    rep = run_spec(raw, ckpt=args.checkpoint, resume=args.resume)
    fail = 2 if rep["code"] == "CHECKPOINT_PATH" else 1
    if args.json:
        print(json.dumps(rep, indent=2, sort_keys=True))
        return 0 if rep["verdict"] == "PASS" else fail
    print(f"verdict: {rep['verdict']}" + (f" code={rep['code']}" if rep["code"] else ""))
    if rep.get("msg"):
        print("reason: " + json.dumps(rep["msg"]))
    for n, wave in enumerate(rep["waves"], 1):
        print(f"wave {n}: " + " ".join(wave))
    for i, r in rep["results"].items():
        print(f"  {i}: {r['status']}" + (f" {r['code']}" if r["code"] else ""))
    if rep["resumed"]:
        print("resumed from checkpoint: " + " ".join(rep["resumed"]))
    if rep["not_run"]:
        print("did not run: " + " ".join(rep["not_run"]))
    if rep["compare"]:
        c = rep["compare"]
        print(f"turns (counted): wave={c['wave_turns']} baseline={c['baseline_turns']}")
        print(f"max concurrent in this run: {rep['max_concurrent']}")
    return 0 if rep["verdict"] == "PASS" else fail


if __name__ == "__main__":
    sys.exit(main())
