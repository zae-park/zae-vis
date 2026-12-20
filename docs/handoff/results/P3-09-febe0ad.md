# P3-09 개발 인계

734666b7e339566dcbec5622cb5375111cefa812 → [febe0adde6b3eac3eae3f013da63776cd9d79410](https://github.com/zae-park/zae-vis/commit/febe0adde6b3eac3eae3f013da63776cd9d79410)

내보낼 버전마다 계보의 버전 최대 256개·참조 1024개를 검사한다. 기존 제외 형식과 승인 해시를 유지했다. 변경 전에는 숨은 상위 원본 사례가 분류 오류로 끝났고 변경 후 권한 거부로 끝난다. 패키지는 여전히 서명되지 않은 수동 반입 전용이다.

Linux Python 3.12·3.13 각각 uv sync --locked 후 uv run --locked로 ruff check src tests, pyright, pytest -q 293건 통과. 동일 SHA [python-v2](https://github.com/zae-park/zae-vis/actions/runs/50447532204) 7개와 [ci](https://github.com/zae-park/zae-vis/actions/runs/50447532124) 6개 성공. 릴리스 3개 제외. 다음은 독립 검수다.

## 변경 경로

- backend/src/zaevis/infrastructure/manual_package.py
- backend/tests/test_manual_package.py
- docs/v2/progress.md
