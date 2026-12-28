# P5-09 · 두 제품 인계 실증 절차

**실증 기록 제출 · 독립 검수 대기.** [2026-12-28 관측](phase5-product-proof-20261228.json) 참조. [H11과 H12](phase5-design.md#6-exit-gate-h01h12)는 각각 실제 두 제품의 실행과 ChatGPT 경로 실측을 요구한다. [P5-08 최종 검수](../handoff/reviews/P5-08-04eb126.md) 이후 준비한 검증 도구는 외부 제품을 시작하거나 모델 실행 여부를 판정하지 않는다.

## 환경과 동의

Debian GNU/Linux 13 x86_64에서 Codex CLI 0.172.0-alpha.2의 ChatGPT 로그인 상태만 확인했다. 실제 추론 가능 여부, 모델 버전과 잔여 한도는 미확인이다. Claude Code, Gemini CLI, Ollama는 PATH에 없었다. Claude Code 버전과 인증 상태는 확인할 수 없었다. 이 환경에서 ChatGPT 앱의 계정별 MCP 설정과 호출을 확인하지 못했다. Codex 구독 인증, MCP Inspector, mcporter, GitHub 인계는 각각 별도 경로다.

1. 신뢰할 수 있는 POSIX 환경에서 서로 다른 두 실제 제품의 버전, 사용할 모델, 각 제품 인증과 비용 한도를 사용자가 확인한다. 예시는 Codex와 Claude Code다. 설치가 필요하면 먼저 동의를 받고 로그인은 해당 제품의 공식 화면에서 사용자가 진행한다. 키나 세션 파일을 채팅에 붙이지 않는다.
2. 두 제품 및 ChatGPT로 전달할 합성 자료의 범위와 구독 한도 사용 여부를 각각 확인한다. API 과금·추가 결제·로그인·외부 전송은 허가 전 중단한다. 외부 서비스에서 자동 도구와 저장소 연결을 끈다. 개인 자료나 작업 중인 개발 저장소를 열지 않는다.
3. 사용자와 독립 관측자는 별도 합성 환경에서만 진행한다. 실제 제품에는 아래에서 지정한 짧은 합성 작업 문구만 전달한다. 프로필·인증 키·터미널 전체·이전 대화·테스트 정답이나 검증기 소스를 전달하지 않는다. 원격 서버나 터널은 열지 않는다.

## 오프라인 검증

backend에서 실행한다.

```sh
uv run --locked pytest -qs tests/test_p5_probe.py
uv run --locked pytest -q tests/test_manual_package.py::test_selected_package_roundtrip_and_atomic_retry
```

[회귀 테스트](../../backend/tests/test_p5_probe.py)는 두 단계에 고정 합성 입력을 사용한다. 테스트용 USER와 별도 프로필을 만들고 실제 loopback API로 TaskClient를 호출한다. 두 제품이 작성했다는 증거는 생기지 않는다. Manual Package 왕복은 선택한 Event와 Artifact의 로컬 내보내기·검사·가져오기이며 Task나 권한을 이전하지 않는다.

[독립 검증기](../../backend/tests/p5_probe.py)는 빈 임시 폴더 아래 별도 Git 저장소를 만든다. seed의 TASK.txt, 지정한 SHA의 부모와 순서, 변경 파일 하나, 일반 파일 모드와 최대 1,024바이트 크기를 검사한다. 각 단계의 커밋에서 JSON만 추출해 고정된 Python 검사기에 표준 입력으로 전달한다. 작업 트리의 프로그램을 실행하지 않는다. A는 배송비 일반 입력 두 건, B는 경계 세 건과 A의 기존 두 건까지 재검사한다. 성공한 경우 파일·diff·누적 표준 출력 SHA-256, 종료 상태와 테스트 수를 반환한다. 오류는 근거 등록 전에 중단한다. Git 작성자와 날짜는 재현용 고정값이므로 실제 제품과 시각의 증거로 쓸 수 없다.

독립 재검증은 이번 실행에서 도구가 만든 신뢰된 임시 저장소와 전체 SHA만 사용한다. 아래 명령은 현재 HEAD가 B일 때다. A 직후에는 B 인자를 생략한다. 다른 사람이 보낸 저장소나 개발 저장소를 넣지 않는다.

```sh
uv run --locked python tests/p5_probe.py "$WORK" "$SEED" "$A" "$B"
```

## 명시적인 사용자 중계

실제 호출에 동의한 뒤 전용 로컬 터미널에서 실행한다. 이 파일은 일반 pytest 수집 대상에서 제외된다. 명시한 임시 베이스는 새로 만든 빈 전용 폴더여야 한다. 기존 폴더를 --basetemp로 지정하면 pytest가 내용을 지운다.

```sh
BASE="$(mktemp -d)" && uv run --locked pytest -qs --tb=short --basetemp="$BASE/run" tests/p5_manual.py
```

- [수동 절차](../../backend/tests/p5_manual.py)는 승인 단계마다 멈춘다. 합성 Task 정의와 인수 기준, 권한을 검토한 뒤 승인한다. 두 프로필 모두 격리된 작업공간의 READ가 필요하다. A는 정확한 작업의 claim/update/checkpoint/offer, B는 accept/update만 승인한다. 일반 WRITE는 주지 않는다. 임시 등록부와 비밀 저장소는 로컬 테스트 경계 안에 둔다.
- 현재 Context, 프로필, 세대, 요청 전체와 키, 판, fence, 점유 기간을 확인한다. YES만 진행한다. 취소·만료·불일치 시 중단하고 기존 [영수증 확인 절차](phase5-client.md)를 따른다. 이 일회성 fixture는 세션 재개나 자동 재시도를 제공하지 않는다. 기존 fixture가 사용하는 고정 시각과 제품의 실제 실행 시각은 구분한다.
- **A**가 점유한 뒤 SYNTHETIC TASK ONLY 구간의 A 문구만 첫 제품에 전달한다. 해당 단계의 단일 JSON 배열만 요청한다. 답을 수정하지 말고 전달한다. 사용자가 승인하면 로컬 도구가 ordinary.json을 커밋하고 재검사한다. USER가 검증 보고서를 Event와 그 Event를 출처로 갖는 Artifact Version으로 등록한다. A의 진행, 체크포인트, 인계를 차례로 검토한다. 작업에 별도 지식 결정은 없다.
- **B**는 같은 Task에서 제안, 원본 체크포인트와 최신 Context를 검토한다. 수락한 뒤 새 점유와 후속 기록을 확인한다. B 문구에는 원본 SHA와 남은 작업 등 zae-vis에서 확인한 정보가 들어 있다. 첫 제품과 대화를 공유하지 않는 두 번째 제품에 이 구간만 전달한다. boundary.json 응답을 그대로 중계한다. 독립 재검사 및 USER 근거 등록 후 B가 기준별 버전을 연결하고 완료한다.
- 제품이 직접 Git이나 MCP를 제어하는 방식은 아니다. 제품은 테스트 데이터를 작성하며 사용자가 중계하고 승인한 로컬 도구가 커밋과 TaskClient 호출을 수행한다. 이 경로로 실제 제품을 사용해도 출력의 manual-input-unattested는 외부 실행을 증명하지 않는다. 각 제품에서 같은 작업을 실제로 이어받았다는 독립 관측과 검수 판단이 추가로 필요하다.
- 종료 후 임시 폴더 아래 work 저장소에서 독립 재검증한다. 합성 출력에서 필요한 증거만 선별하고 임시 자료는 소유자가 정리한다. 실제 제품명·버전·모델·실행 UTC·사용자 승인 범위·입력과 정규화한 응답의 해시·직접/수동 구분을 단계별로 기록한다. 프로필과 Task ID, 두 커밋과 테스트 결과, Event 및 버전, 판과 fence, 원본·후속 체크포인트, 제안 및 7개 영수증의 감사·Outbox 대조 결과를 연결한다. 계정 식별 정보, 원문 대화, 개인 경로, 비밀은 기록하지 않는다.

## ChatGPT 경로

[기존 공식 자료 조사](capabilities.md)와 [OpenAI 도움말](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt), [Apps SDK 연결 절차](https://developers.openai.com/apps-sdk/deploy/connect-chatgpt/)를 참조한다. 이번 환경의 공식 페이지 요청은 HTTP 403이었다. 최신 플랜별 조건은 재확인하지 못했다. 실제 계정에서 앱·개발자 모드, 조직 허용, 읽기와 쓰기 지원 및 서버 도달 조건을 확인해야 한다. 로컬 stdio와 127.0.0.1 전용 서버를 ChatGPT에서 직접 이용할 수 있다고 가정하지 않는다. 직접 MCP는 미실측이며 플랫폼 전체의 미지원 판정도 하지 않는다.

실제 수동 경로는 마지막 단계에서 별도 동의 후 BRIDGE를 선택한다. 표시된 영문 요청 한 줄과 합성 JSON만 새 ChatGPT 대화에 전달한다. 과거 체크포인트 ID·당시 남은 파일·현재 상태·현재 판을 순서대로 반환받아 그대로 입력한다. 검증기가 원본과 현재 DB를 기준으로 대조한다. 응답 일치 여부, 입력·응답 해시와 실제 제품 관측을 구분한다. 응답은 명령으로 적용하지 않는다. 건너뛰면 skipped, 합성 회귀는 synthetic-echo다. 직접 MCP나 자동 동기화의 증거가 되지 않는다.

## 2026-12-28 UTC · WSL 1 실증 관측

위 환경 설명은 최초 준비 당시의 기록이다. 기준 dev `c76f63654b71e1c6d199d18ca69aaea8c9a32338`에서 [제품별 관측과 합성 검증 결과](phase5-product-proof-20261228.json)를 확보했다. 독립 검수 전이다.

Windows의 서로 다른 빈 폴더에서 구독 인증된 CLI를 한 번씩 실행했다. 사용자가 유료 추가 사용 차단을 확인하고 합성 자료 전송, 임시 Ubuntu, 지정 작업의 단계별 검토 및 YES 입력을 위임했다. 운영자인 Codex가 검토·중계했고 두 제품은 배열만 생성했다. CLI가 Git이나 TaskClient를 직접 제어하지 않았다. 키나 추가 결제 수단을 지정하지 않았다. Claude 출력의 costBasis=list는 정가 환산 표시이며 청구 여부는 별도 조회하지 않았다.

- A는 claim 후 Codex exec를 ephemeral, read-only, ignore-user-config, ignore-rules로 실행했다. 웹 검색·셸·앱·플러그인·훅·하위 에이전트를 끄고 CLI의 모델명, 사용 토큰, 응답과 종료를 관측했다.
- B는 accept 후 별도 Claude Code print 세션에서 도구 목록을 비우고 strict MCP, local 설정 범위, 세션 저장 및 슬래시 명령 비활성화로 실행했다. A의 대화 대신 검증기가 출력한 B 문구를 전달했다. 결과 JSON에서 모델명, 사용량, 응답과 성공 상태를 확인했다.
- 입력 해시는 p5_manual.py가 표시한 단계별 prompt 끝에 각각 `Return only the A single JSON array.`, `Return only the B single JSON array.`를 붙인 UTF-8 LF 문자열 기준이다. SPEC 끝의 LF는 유지하고 전송용 마지막 개행은 제외한다. 응답은 공백 없는 JSON 배열의 SHA-256이며 probe의 blob_sha256과 같다. observations, profiles, events, versions 순서는 모두 A, B다. report_sha256은 Event와 Artifact에 사용한 Report.encode()의 SHA-256이다. 기록 시간은 Windows UTC이며 재현용 Git 날짜와 구별한다.
- Windows에서 git archive로 내보낸 backend를 WSL 1 Ubuntu 24.04.5의 전용 디렉터리(0700)에 풀었다. uv 0.14.0의 sync 캐시 이동이 EACCES로 실패해 uv export --locked --no-emit-project 및 가상환경의 pip install --require-hashes로 설치했다. PYTHONPATH=src, uv run --locked --no-sync python -m pytest로 위 테스트를 실행했다. 권한 검사와 소스는 변경하지 않았다.
- 독립 재현 시 새 임시 저장소에 p5_probe.seed를 사용하고 observations의 vectors를 JSON 공백과 마지막 개행 없이 차례로 기록한다. p5_probe.git으로 파일 하나만 add하고 파일명을 메시지로 commit한다. 각 단계 직후 위의 전체 SHA 검증을 실행한다. B 배열은 고정 회귀와 동일하므로 배열만으로 출처를 판별할 수 없다. CLI 관측은 개발자 기록이며 서명된 제품 증명은 없다.
- ChatGPT는 사용자가 수동 중계 단계에서 제공한 한 줄을 그대로 입력했다. 원본 ID, 당시 파일, 현재 상태와 판이 모두 일치했다. bridge_input_sha256은 요청 문장을 제외한 JSON, bridge_reply_sha256은 응답 한 줄 기준이다. ChatGPT 화면·모델·호출 시각은 독립 관측하지 않았다. 직접 MCP, 자동 동기화, 제품별 지원 범위는 미판정이다.
