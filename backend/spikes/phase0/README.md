# Phase 0 synthetic spike

From repository root: `uv run --with pytest --with 'pydantic>=2,<3' --with 'sqlalchemy>=2,<3' --with jsonschema pytest -q backend/spikes/phase0/test_phase0.py`.

Executed in isolated Python 3.13.5 with installed dependencies: 3 tests passed. This is not production code or complete migration/authorization/MCP verification. Production dependencies and lockfile will be established in P1-01.
