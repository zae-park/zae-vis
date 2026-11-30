# zae-vis v2 Python backend

Phase 1 development uses Python 3.12 or 3.13. Run these checks from this directory.

```sh
uv sync --locked
uv run --locked ruff check src tests
uv run --locked pyright
uv run --locked pytest
```

Use `uv run --locked python -m zaevis.interfaces.local --help` for the local API and Manual Package commands. The [interface contract](../docs/v2/interface-contract.md#p1-09-실제-http-계약) describes explicit data-directory registration, private identity configuration, and the loopback-only server. The local server serves its OpenAPI schema at `/openapi.json`.
