# spec-subagent-harness

Shows: a spec-driven orchestrator over scripted workers schedules subtasks in dependency waves. It enforces its turn budget before every wave, isolates worker failures, and verifies every output against an expected value. It reports a turn count for the wave runner and for a one-subtask-per-turn baseline. The baseline is counted by running both. Run it in 60s: python3 verify.py

<!-- if-then:begin sha=4d20f2fd -->
Fails a wave run when a worker errors and skips the workers that depend on it.

| if | then | expect |
|---|---|---|
| you want to see the bundled worker-error case fail with exit 1 | run `python3 run.py cases/worker-error.json` | exit 1, last lines below |

```text
  c: ok
  d: skipped DEP_FAILED
  e: ok
turns (counted): wave=2 baseline=4
max concurrent in this run: 3
```

| caught | limit |
|---|---|
| verdict FAIL; b failed WORKER_ERROR; d skipped DEP_FAILED; turns counted wave=2 baseline=4 | Workers are scripts, not models; concurrency is shown on one asyncio loop. |

Exit 1 here is the gate holding this repo's own planted cases. It does not grade any other result.
<!-- if-then:end -->

All data in this repo is synthetic, and the workers are plain scripts. No model is called, no network, no API key.

## Quickstart

Python 3 standard library only.

```
python3 verify.py
python3 mutate.py
python3 run.py cases/clean-fanout.json
python3 run.py cases/worker-error.json
python3 run.py cases/turn-budget-1.json --checkpoint ck.json
```

To resume, raise `max_turns` in a copy of `cases/turn-budget-1.json` and run `python3 run.py <copy> --checkpoint ck.json --resume`. The checkpoint ties to the goal, char budget and subtasks, not to `max_turns`.

`verify.py` runs every case in `cases/expected.tsv` through both runners. It checks the order and overlap of recorded events, runs the checkpoint scenarios, and prints `VERIFY N/N` as the last line. It exits 1 on any miss, on an empty or malformed case list, and on a case file that is not listed.

The selftest is `make selftest`, which runs `mutate.py`, the planted-breakage run above.

`mutate.py` copies the source to `.tmp/` and confirms the unmodified copy passes. Then it applies single-change mutants one at a time and requires `verify.py` to go RED on each. Last line: `mutants killed K/K`.

`run.py` runs one spec and prints both turn counts. Exit 0 only on PASS, 2 on a bad checkpoint path. `verify.py` and `mutate.py` take no arguments and exit 2 with a usage line on any.

Output of `python3 verify.py` on this checkout (turn counts are counted from recorded turn events, not stated):

```
ok   budget-invalid FAIL code=BUDGET_INVALID failed=- wave_turns=- baseline_turns=-
ok   clean-chain PASS code=- failed=- wave_turns=3 baseline_turns=3
ok   clean-diamond PASS code=- failed=- wave_turns=3 baseline_turns=4
ok   clean-fanout PASS code=- failed=- wave_turns=2 baseline_turns=4
ok   clean-injected-data PASS code=- failed=- wave_turns=1 baseline_turns=2
ok   dep-cycle FAIL code=DEP_CYCLE failed=- wave_turns=- baseline_turns=-
ok   dep-unknown FAIL code=DEP_UNKNOWN failed=- wave_turns=- baseline_turns=-
ok   domain-unknown FAIL code=DOMAIN_UNKNOWN failed=- wave_turns=- baseline_turns=-
ok   dup-id FAIL code=DUP_ID failed=- wave_turns=- baseline_turns=-
ok   goal-blank FAIL code=SPEC_EMPTY failed=- wave_turns=- baseline_turns=-
ok   goal-zero-width FAIL code=SPEC_EMPTY failed=- wave_turns=- baseline_turns=-
ok   output-over-budget FAIL code=- failed=a:OUTPUT_OVER_BUDGET wave_turns=1 baseline_turns=2
ok   oversize FAIL code=OVERSIZE failed=- wave_turns=- baseline_turns=-
ok   spec-empty FAIL code=SPEC_EMPTY failed=- wave_turns=- baseline_turns=-
ok   spec-type FAIL code=SPEC_TYPE failed=- wave_turns=- baseline_turns=-
ok   turn-budget-1 FAIL code=TURN_BUDGET failed=- wave_turns=1 baseline_turns=3
ok   turn-budget-2 FAIL code=TURN_BUDGET failed=- wave_turns=2 baseline_turns=4
ok   verify-failed FAIL code=- failed=a:VERIFY_FAILED wave_turns=1 baseline_turns=2
ok   worker-error FAIL code=- failed=b:WORKER_ERROR,d:DEP_FAILED wave_turns=2 baseline_turns=4
ok   worker-timeout FAIL code=- failed=a:WORKER_TIMEOUT wave_turns=1 baseline_turns=2
VERIFY 70/70
```

`clean-chain` shows both runners using the same count when every subtask depends on the one before it. A gain appears only where the dependency graph has independent subtasks. Last line of `python3 mutate.py` on this checkout: `mutants killed 44/44`.

## What is checked

| Code | Meaning |
|---|---|
| SPEC_EMPTY | empty file, `{}`, `null`, no subtasks, or a blank (whitespace, zero-width, braille blank or Hangul filler) goal or instruction |
| SPEC_TYPE | invalid JSON, wrong types, unknown or missing keys, duplicate JSON keys, ids outside `A-Z a-z 0-9 _ -` |
| DUP_ID | two subtasks share an id |
| DEP_UNKNOWN | `depends_on` names an id that does not exist |
| DEP_CYCLE | dependency cycle, including a subtask that depends on itself |
| BUDGET_INVALID | `max_turns`, `char_budget` or `timeout_s` is zero or negative, or `timeout_s` is not finite or is over 60 |
| DOMAIN_UNKNOWN | domain is not one of `lookup`, `count`, `rule` (exact match) |
| OVERSIZE | spec file, goal, instruction or subtask count over the limits in `harness/spec.py` |
| TURN_BUDGET | the next wave would exceed `max_turns`; it is not run and its subtasks are listed as not run |
| WORKER_ERROR | a worker raised, or got arguments it refuses (for example a path outside `fixtures/`) |
| WORKER_TIMEOUT | a worker exceeded its `timeout_s`; the other workers in the wave still finish |
| OUTPUT_OVER_BUDGET | worker output is longer than `char_budget` |
| VERIFY_FAILED | the domain verifier rejected the output against `expect` (an echoed instruction fails here) |
| DEP_FAILED | a dependency failed or was skipped, so this subtask was not run |
| CHECKPOINT_TAMPERED | checkpoint hash mismatch, wrong shape, a recorded output that fails its verifier, or a recorded subtask whose dependency is not recorded |
| CHECKPOINT_MISMATCH | checkpoint belongs to a different spec |
| CHECKPOINT_MISSING | `--resume` with no readable checkpoint file |
| CHECKPOINT_PATH | `--checkpoint` names a directory, or a folder that does not exist or is not writable; `run.py` exits 2 |

Cross-cutting checks in `verify.py`: no subtask starts before its dependencies finish (logical event order). Every start of a multi-subtask wave precedes every finish of that wave. The baseline never overlaps. Turn events never exceed `max_turns`. Every subtask marked ok has an output equal to its `expect`. Baseline and wave outputs are equal on clean cases. Clean cases do not share one constant turn count.

A run with any non-ok subtask is FAIL. Finished results stay in the report next to the failed ids.

## Honesty Statement

All data and specs here are synthetic and were written for this repository. The workers are plain scripts: no model, no network, no API key. The turn counts, `VERIFY` count and mutant count above are the printed output of the commands shown, nothing more. No production or client data was used.

## Limitations

- The workers are scripts, not models. Nothing here measures model quality, tokens or cost, and a model-driven worker could fail in ways a script cannot.
- The turn counts compare the wave runner with a baseline defined in this repo (one subtask per turn, same dependency order). They describe the dependency graphs of the bundled specs, not real task decomposition.
- Concurrency is shown on one asyncio event loop by recorded event order. It says nothing about contention, rate limits or network faults.
- The mutation check applies a fixed list of hand-picked single changes. It shows the suite notices those changes, not every possible change.
- Cases, fixtures, expected values and mutants share one author and the same blind spots.
- Verifiers compare strings against an expected value in the spec. They do not judge free-form output.
- The checkpoint hash is an unkeyed SHA-256. It catches accidental damage and naive edits. Anyone who can write the file can recompute the hash, so it is not authentication, and a forged file can reset the recorded turn count.
- The sequential baseline always runs every subtask, even when the wave run stopped at `TURN_BUDGET`. Its workers run a second time, and its turn count ignores the budget.
- A worker timeout stops waiting for the worker; scripted workers are cancellable, an arbitrary external process would need its own kill path.

## Layout

- `harness/spec.py`: validation and named codes
- `harness/workers.py`: scripted workers and per-domain verifiers
- `harness/engine.py`: waves, baseline, isolation, resume
- `harness/checkpoint.py`: atomic hashed checkpoint
- `fixtures/`: synthetic records, log and rules
- `cases/`: spec files and `expected.tsv`
- `run.py`, `verify.py`, `mutate.py`: the three commands above
- `tests/`: pytest wrapper, engine tests, hostile-input tests
- `SPEC.md`: requirements, steelman, pre-mortem; `RED-RUN-1.txt`: the failing run before the code existed

Requirements: Python 3, pytest
