"""Strict, fail-closed spec validation. One named code per refusal."""
import json
import re
import unicodedata

from .workers import DOMAINS

MAX_SPEC_BYTES = 65536
MAX_SUBTASKS = 50
MAX_TEXT = 500
MAX_TIMEOUT_S = 60
FILLERS = "\u2800\u3164\u034f\u115f\u1160\uffa0"  # braille blank, hangul fillers (incl. jungseong and halfwidth), combining grapheme joiner
TOP_KEYS = {"goal", "max_turns", "char_budget", "subtasks"}
SUB_KEYS = {"id", "domain", "instruction", "depends_on", "args", "expect"}
ID_RE = re.compile(r"[A-Za-z0-9_-]{1,32}", re.ASCII)


class SpecError(Exception):
    def __init__(self, code, msg=""):
        super().__init__(f"{code}: {msg}")
        self.code = code
        self.msg = msg


def is_blank(text):
    """True for strings that show nothing: whitespace, control and zero-width characters."""
    return all(c.isspace() or c in FILLERS or unicodedata.category(c) in ("Cf", "Cc", "Zs", "Zl", "Zp") for c in text)


def _pairs(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise SpecError("SPEC_TYPE", "duplicate key in JSON object")
    return dict(pairs)


def _const(name):
    raise SpecError("SPEC_TYPE", f"non-finite number {name}")


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def parse(raw):
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if not isinstance(raw, (bytes, bytearray)):
        raise SpecError("SPEC_TYPE", "spec must be bytes or str")
    if len(raw) > MAX_SPEC_BYTES:
        raise SpecError("OVERSIZE", "spec file too large")
    if not raw.strip():
        raise SpecError("SPEC_EMPTY", "empty file")
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_const)
    except SpecError:
        raise
    except (ValueError, RecursionError):
        raise SpecError("SPEC_TYPE", "not valid UTF-8 JSON")
    return doc


def check_acyclic(subs):
    left = {s["id"]: set(s["depends_on"]) for s in subs}
    for _ in range(len(left) + 1):
        if not left:
            return
        ready = [i for i, deps in left.items() if not deps]
        if not ready:
            raise SpecError("DEP_CYCLE", "dependency cycle")
        for i in ready:
            left.pop(i)
        for deps in left.values():
            deps.difference_update(ready)


def validate(raw):
    doc = parse(raw)
    if doc is None or doc in ({}, [], ""):
        raise SpecError("SPEC_EMPTY", "nothing to run")
    if not isinstance(doc, dict):
        raise SpecError("SPEC_TYPE", "top level must be an object")
    if set(doc) != TOP_KEYS:
        raise SpecError("SPEC_TYPE", "top-level keys must be exactly " + ", ".join(sorted(TOP_KEYS)))
    if not isinstance(doc["goal"], str):
        raise SpecError("SPEC_TYPE", "goal must be a string")
    if is_blank(doc["goal"]):
        raise SpecError("SPEC_EMPTY", "goal is blank")
    if not _is_int(doc["max_turns"]) or not _is_int(doc["char_budget"]):
        raise SpecError("SPEC_TYPE", "max_turns and char_budget must be integers")
    subs = doc["subtasks"]
    if not isinstance(subs, list):
        raise SpecError("SPEC_TYPE", "subtasks must be a list")
    if not subs:
        raise SpecError("SPEC_EMPTY", "no subtasks")
    for s in subs:
        if not isinstance(s, dict) or not SUB_KEYS <= set(s) <= SUB_KEYS | {"timeout_s"}:
            raise SpecError("SPEC_TYPE", "subtask keys must be " + ", ".join(sorted(SUB_KEYS)) + " plus optional timeout_s")
        if not all(isinstance(s[k], str) for k in ("id", "domain", "instruction", "expect")):
            raise SpecError("SPEC_TYPE", "id, domain, instruction and expect must be strings")
        if not ID_RE.fullmatch(s["id"]):
            raise SpecError("SPEC_TYPE", "id must be 1-32 of A-Z a-z 0-9 _ -")
        if not isinstance(s["args"], dict):
            raise SpecError("SPEC_TYPE", "args must be an object")
        if not isinstance(s["depends_on"], list) or not all(isinstance(d, str) for d in s["depends_on"]):
            raise SpecError("SPEC_TYPE", "depends_on must be a list of strings")
        if "timeout_s" in s and (isinstance(s["timeout_s"], bool) or not isinstance(s["timeout_s"], (int, float))):
            raise SpecError("SPEC_TYPE", "timeout_s must be a number")
        if is_blank(s["instruction"]):
            raise SpecError("SPEC_EMPTY", "instruction is blank")
    if (len(subs) > MAX_SUBTASKS or len(doc["goal"]) > MAX_TEXT
            or any(len(s["instruction"]) > MAX_TEXT for s in subs)):
        raise SpecError("OVERSIZE", "goal, instruction or subtask count over the limit")
    if doc["max_turns"] <= 0 or doc["char_budget"] <= 0 or any(s.get("timeout_s", 1) <= 0 for s in subs):
        raise SpecError("BUDGET_INVALID", "max_turns, char_budget and timeout_s must be positive")
    if any(not s.get("timeout_s", 1) <= MAX_TIMEOUT_S for s in subs):
        raise SpecError("BUDGET_INVALID", f"timeout_s must be finite and at most {MAX_TIMEOUT_S}")
    ids = [s["id"] for s in subs]
    if len(ids) != len(set(ids)):
        raise SpecError("DUP_ID", "duplicate subtask id")
    if any(s["domain"] not in DOMAINS for s in subs):
        raise SpecError("DOMAIN_UNKNOWN", "domain not in " + ", ".join(sorted(DOMAINS)))
    if any(d not in set(ids) for s in subs for d in s["depends_on"]):
        raise SpecError("DEP_UNKNOWN", "depends_on names an id that does not exist")
    check_acyclic(subs)
    return doc
