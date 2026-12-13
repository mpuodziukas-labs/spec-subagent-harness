# SPEC: spec-subagent-harness

Problem: show that a spec-driven orchestrator over scripted deterministic workers groups subtasks into dependency waves, enforces a turn budget before every wave, isolates worker failures, verifies every output against an expected value, and reports a turn comparison against a one-subtask-per-turn baseline that is counted by running both, never stated.

Audience: a reviewer who wants to run one command and see the result.

Workers are plain Python functions over synthetic fixture files. No model is called. Python standard library only.

## Requirements (each is pass or fail)
- R1. A spec is a JSON file with `goal`, `max_turns`, `char_budget` and `subtasks`; each subtask has `id`, `domain`, `instruction`, `depends_on`, `args`, `expect` and an optional `timeout_s`. Validation is strict and fails closed with one named code: `SPEC_EMPTY`, `SPEC_TYPE`, `DUP_ID`, `DEP_UNKNOWN`, `DEP_CYCLE`, `BUDGET_INVALID`, `DOMAIN_UNKNOWN`, `OVERSIZE`. Nothing runs when validation fails.
- R2. The scheduler groups subtasks into waves by dependency order. One wave is one turn. A subtask never starts before every subtask it depends on has finished.
- R3. Independent subtasks in a wave run concurrently. This is proven by the recorded logical event order (every start of a wave precedes every finish of that wave), not by a clock threshold.
- R4. The turn budget is checked before every wave that has work to do. A spec that needs more waves than `max_turns` halts with `TURN_BUDGET` before running the wave that would exceed it, and the report lists the subtasks that did not run. The turn events recorded never exceed `max_turns`.
- R5. Each worker has a timeout. A worker failure is isolated: finished results are kept, the failed id is reported with `WORKER_ERROR`, `WORKER_TIMEOUT`, `OUTPUT_OVER_BUDGET` or `VERIFY_FAILED`, every subtask that depends on a failed one is skipped with `DEP_FAILED`, and the run verdict is `FAIL`. A run with any non-ok subtask is never `PASS`.
- R6. Each worker output is checked by a deterministic verifier for its domain against the `expect` value in the spec. Workers compute over fixture data (record lookup, line count, rule check), so an output that merely echoes the instruction fails with `VERIFY_FAILED`.
- R7. The same spec is run by a sequential baseline (one subtask per turn) and by the wave runner in one command. Both turn counts come from counting recorded `turn` events. On clean specs both runners produce identical outputs.
- R8. After every wave a checkpoint is written (JSON, temp file plus `os.replace`). `--resume` skips subtasks already finished and re-runs the rest. A checkpoint whose hash does not match, whose structure is wrong, or whose recorded outputs fail the verifier is refused with `CHECKPOINT_TAMPERED`. A checkpoint for a different spec is refused with `CHECKPOINT_MISMATCH`.
- R9. `cases/` holds at least 12 specs with expected outcomes in `cases/expected.tsv`: clean ones and at least one per failure code. `python3 verify.py` runs them all, prints `VERIFY N/N` as the last line, and exits 1 on any miss, on an empty or malformed case list, or on a case file that is not listed.
- R10. `python3 mutate.py` copies the source to `.tmp/`, confirms an unmodified copy passes (control), then applies single-change mutants and asserts verify goes RED on each. Its last line is `mutants killed K/K`.
- R11. Hostile input (empty, wrong types, oversize, unicode-padded or zero-width strings, duplicate ids, zero and negative budgets, an instruction injected into a spec field or into fixture data, path traversal in worker args) fails closed with a named code and never changes a verdict.

## Out of scope
Any model call, token or cost accounting, real subagents, network access, real data, a retry policy, persistent queues.

## Steelman (what this does NOT prove)
A skeptical reviewer would say: the workers are deterministic scripts, so the repo shows the scheduler and the checks work, not that a model-driven worker would stay inside a budget or produce a verifiable output; the sequential baseline is the author's own definition of "one subtask per turn", so the counted gap measures the dependency graph of each bundled spec and nothing about real task decomposition; the specs, fixtures, expected values and mutants share one author and blind spots; concurrency is shown on a single asyncio event loop, which says nothing about contention, rate limits or partial network failure; and a green `VERIFY N/N` shows the cases were classified as written, not that the written expectations are the right ones for any real workload.

## Pre-mortem (three ways it fails in real use)
- A real worker returns structured or large output; the per-subtask char budget and the string comparison here are too crude, and a verifier that is easy to satisfy lets a wrong answer through. Mitigation: verifiers are per domain and compare against an independent expected value, and a mutant that makes the verifier always true must die.
- A real dependency graph is deep and narrow, so the wave runner uses as many turns as the baseline. Mitigation: the report prints both counts for every run, including cases where they are equal, so a flat gain is visible instead of hidden.
- A crash between waves leaves a checkpoint that is half trusted. Mitigation: the checkpoint is written atomically, hashed, and its recorded outputs are re-verified on resume; a tampered or foreign file is refused instead of resumed.

## Commands

| step | command | what it proves |
|---|---|---|
| oracle | `python3 verify.py` | runs every case in cases/expected.tsv plus the cross-cutting checks, exits 1 on any miss |
| tests | `make test` | the steps in the Makefile test target pass; it prints `need: pip install pytest` and exits 1 when pytest is missing |
| mutants | `make mutants` | exit 1 if any mutant survives or if fewer than 3 are defined |
| regen | `make regen` | nothing is generated, a cold clone stays clean |
| check | `make check` | every tracked python file compiles and SPEC.md exists |
