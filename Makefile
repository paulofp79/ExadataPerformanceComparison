# ExaCompare - developer tasks
PY      ?= python3
VENV    := .venv
VPY     := $(abspath $(VENV))/bin/python

.PHONY: venv frontend test test-backend test-frontend sim dev-backend dev-frontend clean

venv:            # Python 3.11+ virtualenv with the backend installed in editable mode
	$(PY) -m venv $(VENV)
	$(VPY) -m pip install -q --upgrade pip
	$(VPY) -m pip install -q -e 'backend[dev]'

frontend:        # rebuild the committed UI after changing frontend/src (Node 20+), then commit frontend/dist
	cd frontend && npm ci --no-audit --no-fund && npm run build

test: test-backend test-frontend

test-backend:
	cd backend && $(VPY) -m pytest -q

test-frontend:
	cd frontend && npm test

# Built UI + demo data on http://127.0.0.1:8050 (no database needed)
sim:
	cd backend && $(VPY) -m app --demo --open

# Live-reload development: run these two in separate terminals, open http://127.0.0.1:5173
dev-backend:
	cd backend && $(VPY) -m uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port 8050

dev-frontend:
	cd frontend && npm run dev

clean:           # frontend/dist is committed: it is not removed here
	rm -rf run backend/*.egg-info backend/.pytest_cache
