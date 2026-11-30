"""Atomic, hashed checkpoint files. A file that does not hash true is refused."""
import hashlib
import json
import os

from .spec import SpecError


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def digest(body):
    return hashlib.sha256(canonical(body).encode("ascii")).hexdigest()


def write(path, spec_sha, done, turns):
    body = {"spec_sha": spec_sha, "turns": turns, "done": done}
    doc = {"body": body, "sha256": digest(body)}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def load(path):
    """Return the body, or raise CHECKPOINT_MISSING / CHECKPOINT_TAMPERED."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        raise SpecError("CHECKPOINT_MISSING", "no checkpoint to resume from")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise SpecError("CHECKPOINT_TAMPERED", "checkpoint is not valid JSON")
    if not isinstance(doc, dict) or set(doc) != {"body", "sha256"} or not isinstance(doc["body"], dict):
        raise SpecError("CHECKPOINT_TAMPERED", "checkpoint structure is wrong")
    body = doc["body"]
    if digest(body) != doc["sha256"]:
        raise SpecError("CHECKPOINT_TAMPERED", "checkpoint hash mismatch")
    done = body.get("done")
    if (set(body) != {"spec_sha", "turns", "done"} or not isinstance(body["spec_sha"], str)
            or isinstance(body["turns"], bool) or not isinstance(body["turns"], int) or body["turns"] < 0
            or not isinstance(done, dict) or not all(isinstance(v, str) for v in done.values())):
        raise SpecError("CHECKPOINT_TAMPERED", "checkpoint body has the wrong shape")
    return body
