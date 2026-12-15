PYTHON ?= python3
MUTANTS_PY ?= mutate.py
PYFILES := $(shell git ls-files '*.py')

.PHONY: test mutants regen check selftest

test:
	@$(PYTHON) -c "import pytest" 2>/dev/null || { echo "need: pip install pytest"; exit 1; }
	$(PYTHON) verify.py
	$(PYTHON) -m pytest -q -p no:cacheprovider tests/

# every defined mutant must be killed; fewer than 3 defined is a failure
mutants:
	@$(PYTHON) -c "import runpy,sys; sys.exit(0 if len(runpy.run_path('$(MUTANTS_PY)', run_name='probe')['MUTANTS']) >= 3 else 1)" || { echo "mutants: fewer than 3 mutants defined"; exit 1; }
	$(PYTHON) $(MUTANTS_PY)

# no generated files in this repo, so a cold clone stays clean
regen:
	@echo "regen: nothing generated in this repo"

check:
	@test -n "$(PYFILES)" || { echo "check: no tracked python files"; exit 1; }
	@$(PYTHON) -c "import sys; [compile(open(f, encoding='utf-8').read(), f, 'exec') for f in sys.argv[1:]]" $(PYFILES)
	@test -f SPEC.md || { echo "check: SPEC.md missing"; exit 1; }

selftest: mutants
