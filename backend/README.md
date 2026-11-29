# zae-vis v2 Python backend

Phase 1 foundation. Python 3.12/3.13. From this directory:

```sh
uv sync
uv run pytest
uv run ruff check src tests
uv run pyright
uv run uvicorn zaevis.interfaces.http:app --host 127.0.0.1 --port 4720
```

Health endpoint only. The default v2 data location is ~/.zaevis-v2; startup does not create it or modify legacy data. The Node service and Flutter app are not connected to this skeleton. Do not expose this unauthenticated development endpoint remotely. The Phase 0 spike is disposable test code, not a production schema.

Dependency ranges are defined in pyproject.toml; the first CI run generates an environment without a committed lockfile. P1-01 remains open until uv.lock is generated in a trusted environment and locked CI passes.
