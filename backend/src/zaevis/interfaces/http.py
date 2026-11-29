"""Minimal HTTP composition root; no knowledge or state API yet."""
from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(title="zae-vis v2", version="0.1.0")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "zaevis-v2", "phase": "1"}

    return app


app = create_app()
