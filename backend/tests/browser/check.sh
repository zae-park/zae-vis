#!/usr/bin/env bash
set -euo pipefail

screenshots=$(mkdir -p "${1:?Provide an output directory for screenshots}" && cd "$1" && pwd -P)
backend=$(cd "$(dirname "$0")/../.." && pwd -P)
cd "$backend"
PHASE1_BROWSER_SCREENSHOTS="$screenshots" uv run --locked pytest -q -s tests/test_phase1_integration.py tests/test_review_ui.py::test_review_browser tests/test_review_ui.py::test_decision_feedback tests/test_llm_preview.py::test_llm_browser tests/test_connections.py::test_management_browser tests/test_task_operations.py
