# P2-09 권한 보완 개발 결과

- 기준 dev `5b715177b5886e6ab45c6708cd705d13acab6745`
- 구현 [dad58fedc92ce790323760035029bf4c2f36f15f](https://github.com/zae-park/zae-vis/commit/dad58fedc92ce790323760035029bf4c2f36f15f)
- [종합 검수 지적](../reviews/P2-09-2e9ad20.md)과 [검증 매트릭스](../../v2/phase2-exit.md)

## 변경 근거

- R1 · backend/src/zaevis/application/commands.py에서 새 결정의 쓰기 트랜잭션 안에서 READ를 재확인한다. ports/lifecycle.py, infrastructure/lifecycle.py, infrastructure/lifecycle_reader.py에서 조회와 결정의 출처·계보·대상 Revision 검사를 공유한다. 승인 시 효력 검사는 유지한다. 반려와 작성자 철회는 읽을 수 있는 비활성 출처에서도 가능하다.
- R2 · 범위 READ가 없으면 대상 조회 전에 거부한다. 범위 READ가 있지만 관련 출처가 숨겨진 경우 부재와 같은 오류로 처리한다. 기존 결정 권한과 영수증 재전송 순서는 유지한다.
- backend/tests/test_review_access.py에서 범위·상위 출처·보관 대상의 근거 접근 회수를 승인·반려·철회별로 대조했다. 새 서비스 요청 거절, 실제 HTTP 공개 오류, 전체 SQLite 논리 상태 불변 및 비활성 출처 정리와 영수증 재전송을 확인했다. docs/v2/phase2-exit.md의 I01·I06 및 docs/v2/progress.md를 갱신했다.

## 로컬 결과

- backend에서 `uv run --locked pytest -q tests/test_review_access.py`에 해당하는 11건 중 수정 전 7건 실패. 수정 후 `uv run --locked pytest -q tests/test_review_access.py tests/test_phase2_integration.py` 14건 통과.
- Python 3.12·3.13 각각 `uv sync --locked`, `uv run --locked ruff check src tests`, `uv run --locked pyright`, `uv run --locked pytest -q` 통과. 시스템 Chromium과 스크린샷 출력을 활성화해 각각 204건 통과.
- `uv build --wheel --out-dir "$d"` 및 `uv run --locked python tests/browser/check_wheel.py "$d"` 통과. `bash tests/browser/check.sh <출력 디렉터리>`는 전체 검사와 중복되는 8건 통과. server의 `npm test` 199건 통과.

## 동일 구현 SHA의 원격 검증

- [python-v2](https://github.com/zae-park/zae-vis/actions/runs/50278699446) 성공. architecture 및 세 OS의 두 Python 버전 총 7건 성공.
- [ci](https://github.com/zae-park/zae-vis/actions/runs/50278699571) 성공. 앱, 서버 3개 OS와 데스크톱 2개 OS 총 6건 성공. 배포 관련 3건은 건너뛰었다.
- 최초 macOS Python 3.12와 서버가 실행기 배정 없이 취소됐다. 동일 SHA에서 해당 작업 재실행 후 두 워크플로의 성공을 확인했다. 전용 Chromium 검사는 Linux에서 수행했다.

합성 자료 범위의 검증이다. 운영 인증·Purge·이미 전달된 사본의 회수는 포함하지 않았다. 다음 단계는 기존 반례 및 잠금 대기 중 권한 변화를 별도로 재검수하는 것이다.
