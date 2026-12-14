PY := .venv/bin/python
DBT := .venv/bin/dbt --no-version-check

.PHONY: all setup extract transform analyze export test serve

all: extract transform analyze export   ## full refresh: API -> warehouse -> stats -> dashboard data

setup:                                  ## create the virtualenv
	python3 -m venv .venv && $(PY) -m pip install -r requirements.txt

extract:                                ## pull both LADBS datasets from data.lacity.org
	$(PY) pipeline/extract.py

transform:                              ## build and test the dbt models
	cd dbt && ../$(DBT) build --profiles-dir .

analyze:                                ## survival analysis, Cox models, forecast + backtest
	$(PY) analysis/survival.py

export:                                 ## marts -> docs/data/*.json and exports/*.csv
	$(PY) pipeline/export.py

test:                                   ## unit tests for the statistics helpers
	$(PY) -m pytest -q tests

serve:                                  ## preview the dashboard at http://localhost:8000
	$(PY) -m http.server 8000 -d docs
