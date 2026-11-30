"""Wave scheduler, sequential baseline, failure isolation, checkpoint and resume."""
import asyncio
import hashlib
import itertools
import os

from . import checkpoint
from .spec import SpecError, validate
from .workers import run_worker, verify_output

DEFAULT_TIMEOUT_S = 2.0


def compute_waves(subs):
    """Group subtask ids into waves by dependency order. One wave is one turn."""
    done, pending, waves = set(), list(subs), []
    while pending:
        wave = [s for s in pending if all(d in done for d in s["depends_on"])]
        if not wave:
            raise SpecError("SCHEDULER_STUCK", "no subtask is ready")
        waves.append([s["id"] for s in wave])
        done.update(s["id"] for s in wave)
        pending = [s for s in pending if s["id"] not in done]
    return waves


def sequential_waves(subs):
    """The baseline: the same dependency order, one subtask per turn."""
    return [[i] for wave in compute_waves(subs) for i in wave]


def count_turns(events):
    return sum(1 for e in events if e[1] == "turn")


def max_concurrent(events):
    running = peak = 0
    for _, kind, _ in events:
        running += (kind == "start") - (kind == "finish")
        peak = max(peak, running)
    return peak


def failed(code, output=None):
    return {"status": "failed", "code": code, "output": output}


def judge(st, out, budget):
    if not isinstance(out, str):
        return failed("WORKER_ERROR")
    if len(out) > budget:
        return failed("OUTPUT_OVER_BUDGET")
    if not verify_output(st, out):
        return failed("VERIFY_FAILED", out)
    return {"status": "ok", "code": None, "output": out}


async def run_one(st, budget, events, clock):
    events.append([next(clock), "start", st["id"]])
    try:
        out = await asyncio.wait_for(run_worker(st), timeout=st.get("timeout_s", DEFAULT_TIMEOUT_S))
        res = judge(st, out, budget)
    except asyncio.TimeoutError:
        res = failed("WORKER_TIMEOUT")
    except Exception:
        res = failed("WORKER_ERROR")
    events.append([next(clock), "finish", st["id"]])
    return res


async def execute(spec, waves, max_turns, done=None, turns0=0, on_wave=None):
    """Run waves in order. max_turns None means no budget (baseline measurement)."""
    by_id = {s["id"]: s for s in spec["subtasks"]}
    results = {i: {"status": "ok", "code": None, "output": o} for i, o in (done or {}).items()}
    resumed = sorted(results)
    events, clock, turns, halt = [], itertools.count(1), turns0, None
    for index, wave in enumerate(waves):
        todo = [i for i in wave if i not in results]
        ok_ids = {i for i, r in results.items() if r["status"] == "ok"}
        runnable = []
        for i in todo:
            if any(d not in ok_ids for d in by_id[i]["depends_on"]):
                results[i] = {"status": "skipped", "code": "DEP_FAILED", "output": None}
                events.append([next(clock), "skip", i])
            else:
                runnable.append(by_id[i])
        if not runnable:
            continue
        if max_turns is not None and turns >= max_turns:
            halt = "TURN_BUDGET"
            for later in waves[index:]:
                for i in later:
                    results.setdefault(i, {"status": "not_run", "code": None, "output": None})
            break
        turns += 1
        events.append([next(clock), "turn", str(index + 1)])
        outs = await asyncio.gather(*(run_one(s, spec["char_budget"], events, clock) for s in runnable))
        for s, r in zip(runnable, outs):
            results[s["id"]] = r
        if on_wave:
            on_wave(results, turns)
    ordered = {s["id"]: results[s["id"]] for s in spec["subtasks"]}
    all_ok = all(r["status"] == "ok" for r in ordered.values())
    return {
        "verdict": "PASS" if halt is None and all_ok else "FAIL",
        "code": halt,
        "waves": waves,
        "results": ordered,
        "turns": turns,
        "events": events,
        "resumed": resumed,
        "not_run": [i for i, r in ordered.items() if r["status"] == "not_run"],
        "max_concurrent": max_concurrent(events),
    }


def spec_sha(spec):
    keep = {k: spec[k] for k in ("goal", "char_budget", "subtasks")}
    return hashlib.sha256(checkpoint.canonical(keep).encode("ascii")).hexdigest()


def invalid(err):
    return {"verdict": "FAIL", "code": err.code, "msg": err.msg, "waves": [], "results": {},
            "turns": 0, "events": [], "resumed": [], "not_run": [], "max_concurrent": 0,
            "compare": None, "baseline_outputs": None}


def load_resume(spec, path):
    if not path:
        raise SpecError("CHECKPOINT_MISSING", "resume needs a checkpoint path")
    body = checkpoint.load(path)
    if body["spec_sha"] != spec_sha(spec):
        raise SpecError("CHECKPOINT_MISMATCH", "checkpoint belongs to a different spec")
    by_id = {s["id"]: s for s in spec["subtasks"]}
    for i, out in body["done"].items():
        if i not in by_id or not verify_output(by_id[i], out):
            raise SpecError("CHECKPOINT_TAMPERED", "recorded output fails the verifier")
        if any(d not in body["done"] for d in by_id[i]["depends_on"]):
            raise SpecError("CHECKPOINT_TAMPERED", "a recorded subtask has a dependency that is not recorded")
    return body


def run_spec(raw, ckpt=None, resume=False):
    """Validate, run the wave runner and the sequential baseline, return one report."""
    try:
        spec = validate(raw)
        folder = os.path.dirname(os.path.abspath(ckpt)) if ckpt else None
        if ckpt and (os.path.isdir(ckpt) or not os.path.isdir(folder) or not os.access(folder, os.W_OK)):
            raise SpecError("CHECKPOINT_PATH", "checkpoint path is a directory, or its folder is missing or not writable")
        waves = compute_waves(spec["subtasks"])
        done, turns0 = None, 0
        if resume:
            body = load_resume(spec, ckpt)
            done, turns0 = body["done"], body["turns"]
    except SpecError as err:
        return invalid(err)

    def on_wave(results, turns):
        if ckpt:
            ok = {i: r["output"] for i, r in results.items() if r["status"] == "ok"}
            checkpoint.write(ckpt, spec_sha(spec), ok, turns)

    wave_rep = asyncio.run(execute(spec, waves, spec["max_turns"], done, turns0, on_wave))
    base_rep = asyncio.run(execute(spec, sequential_waves(spec["subtasks"]), None))
    wave_rep["compare"] = {
        "wave_turns": count_turns(wave_rep["events"]),
        "baseline_turns": count_turns(base_rep["events"]),
    }
    wave_rep["baseline_outputs"] = {i: r["output"] for i, r in base_rep["results"].items() if r["status"] == "ok"}
    wave_rep["baseline_max_concurrent"] = base_rep["max_concurrent"]
    return wave_rep
