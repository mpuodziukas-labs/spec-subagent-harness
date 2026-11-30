"""Scripted workers and their verifiers. Each worker does a real small computation
over a synthetic fixture file. No worker reads the instruction text."""
import asyncio
import json
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
MAX_DELAY_S = 60


def _read(name):
    if not isinstance(name, str) or name not in {p.name for p in FIXTURES.iterdir()}:
        raise ValueError("fixture file not allowed")
    return (FIXTURES / name).read_text(encoding="utf-8")


def w_lookup(args):
    rows = json.loads(_read(args["table"]))
    for row in rows:
        if row["id"] == args["key"]:
            return str(row[args["field"]])
    raise KeyError("no such record")


def w_count(args):
    pattern = args["pattern"]
    if not isinstance(pattern, str) or not pattern:
        raise ValueError("pattern must be a non-empty string")
    return str(sum(1 for line in _read(args["file"]).splitlines() if pattern in line))


def w_rule(args):
    value = args["value"]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("value must be an integer")
    rule = json.loads(_read("rules.json"))[args["rule"]]
    return "ok" if rule["min"] <= value <= rule["max"] else "violation"


DOMAINS = {"lookup": w_lookup, "count": w_count, "rule": w_rule}


async def run_worker(st):
    delay = st["args"].get("delay", 0)
    if isinstance(delay, bool) or not isinstance(delay, (int, float)) or not 0 <= delay <= MAX_DELAY_S:
        raise ValueError("delay out of range")
    await asyncio.sleep(delay)
    return DOMAINS[st["domain"]](st["args"])


def v_lookup(output, expect):
    return output == expect


def v_count(output, expect):
    canonical = output.isascii() and output.isdigit() and (output == "0" or output[0] != "0")
    return canonical and output == expect


def v_rule(output, expect):
    return output in ("ok", "violation") and output == expect


VERIFIERS = {"lookup": v_lookup, "count": v_count, "rule": v_rule}


def verify_output(st, output):
    return VERIFIERS[st["domain"]](output, st["expect"])
