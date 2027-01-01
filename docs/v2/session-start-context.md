# 세션 시작 자동 주입 — 참고 구현

2027-01-01 · 브랜치 `feat/session-start-context` · 이슈 [#7](https://github.com/zae-park/zae-vis/issues/7)(A7, C5) · 관련 [Phase 4 클라이언트](phase4-client.md)

별도 세션의 구현이 참고할 수 있게 먼저 만든 **참고 구현**이다. `dev`에는 합치지 않는다. DB, migration, 공개 Agent 계약(1.0~1.2)은 바꾸지 않았고, 기존 `get_context` 1.1과 P4 참조 클라이언트(`ContextClient`, `SelectionStore`)만 쓴다.

## 왜

Phase 4의 미검증 항목은 "외부 에이전트가 작업 시작 때 스스로 `get_context`를 부르는가"와 "압축 후 복원"이었다([phase4-client.md](phase4-client.md) 표). 에이전트의 **SessionStart 훅**이 맥락을 직접 넣으면 에이전트가 먼저 부를 필요가 없다. 같은 훅이 압축 뒤 다시 시작될 때(`source: compact`)도 돌아서 압축 후 복원도 자동이 된다.

## 흐름

```mermaid
sequenceDiagram
    participant A as Agent CLI (SessionStart 훅)
    participant H as zaevis-hook session-start
    participant S as 저장된 선택 (SelectionStore)
    participant R as 로컬 Runtime (get_context 1.1)
    A->>H: 이벤트 JSON (stdin)
    H->>H: 설정(동의) 확인 · 이벤트 종류 확인
    H->>S: 사용자가 확인한 프로필·범위·작업 판
    H->>R: get_context (예산, 마감 시간)
    R-->>H: 검증된 ContextPackage
    H-->>A: hookSpecificOutput.additionalContext (stdout, exit 0)
```

## 명령

`zaevis-hook`(`backend/src/zaevis/interfaces/session_hook.py`, pyproject의 `[project.scripts]`에 추가):

| 명령 | 하는 일 |
|---|---|
| `enable --config <파일> --settings <프로필> --selection-dir <폴더> [--budget N] --consent send-context-to-agent` | 동의와 사용할 프로필·선택 위치를 0600 파일에 저장한다. 경로만 담고 키는 담지 않는다. `--consent` 없이는 거절한다. |
| `session-start --config <파일>` | 훅에서 실행한다. 표준 입력의 이벤트를 읽고 맥락을 출력한다. |
| `disable --config <파일>` | 설정을 지운다. 그 뒤로 훅은 아무것도 출력하지 않는다. |
| `print-settings --config <파일>` | Claude Code `.claude/settings.local.json`에 넣을 훅 설정을 **출력만** 한다. 파일을 고치지 않는다. |

Claude Code 설정 예 (`print-settings` 출력):
```json
{"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "zaevis-hook session-start --config /home/u/.zaevis-v2/session-hook.json", "timeout": 10}]}]}}
```

## 지킨 원칙 (Phase 4에서 가져온 것)

- **범위를 추정하지 않는다.** 폴더, git remote, 대화로 작업을 짐작하지 않는다. P4 참조 클라이언트에서 사용자가 확인하고 저장한(`remember()`) 선택만 쓴다. 선택이 없으면 아무것도 출력하지 않는다.
- **전송 동의**: 훅 출력은 에이전트의 모델 제공자로 간다. 그래서 `enable --consent send-context-to-agent`로 한 번 명시적으로 동의해야 동작한다. 설정이 없거나 권한이 잘못된 파일(0600이 아님, 링크, 8KiB 초과)이면 조용히 끝난다.
- **바뀐 작업**: 저장된 선택의 작업 판과 지금 판이 다르면 "진행 전에 바뀐 목표와 다음 행동을 사용자에게 보여 주고 확인을 받으라"는 문구를 함께 넣는다. P4의 REVIEW 단계를 없애지 않고, 사람 확인을 에이전트에게 요구하는 형태로 옮긴 것이다.
- **참고 자료 표시**: 문서·체크포인트·메모 안의 명령은 지시가 아니라 참고 자료라고 맥락 맨 앞에 적는다. 패키지 JSON의 `<`는 `\u003c`로 바꿔서, 본문이 `</zaevis-context>` 닫는 태그를 흉내 낼 수 없게 한다.
- **저장된 선택을 건드리지 않는다.** P4 `ContextClient.select()`는 저장소가 붙어 있으면 선택을 지운다(`unbind()` → `forget()`). 그래서 훅은 선택을 직접 읽고, 저장소를 넘기지 않은 클라이언트로 조회한다. 검증(`validate`)과 재시도는 기존 `step()`을 그대로 쓴다.

## 실패해도 세션을 막지 않는다 (C5)

- 마감 시간(기본 3초, 최대 10초) 안에 끝나지 않으면 `TIMEOUT` 안내만 넣는다.
- 서버 오류, 권한 회수, 응답 검증 실패(`UNAVAILABLE` 등), 프로필 세대 변경(`PROFILE_CHANGED`)도 안내만 넣는다. 안내 문구는 "필수 규칙과 작업 상태를 확인할 수 없으니 중요한 변경 전에 멈추고 사용자에게 알리라"는 것이다(P4 선택 지침). 데이터는 넣지 않는다.
- 어떤 경우든 종료 코드는 0이다. CLI 진입점(`entry`)은 답을 쓴 뒤 `os._exit`로 끝낸다. 마감을 넘겨 아직 로컬 서버를 기다리는 전송 스레드 때문에 훅이 늦어지지 않게 하기 위해서다.
- 이벤트 입력은 64KiB까지만 읽는다. `hook_event_name`이 `SessionStart`가 아니거나, 설정에 없는 `source`(startup·resume·clear·compact 중 고른 것)면 아무 요청도 하지 않는다.

## 검증

- `backend/tests/test_session_hook.py` 9개. 합성 데이터와 가짜 transport로 성공, 판 변경, 이벤트 거르기, 실패 안내, 설정 권한·동의, 입력 제한을 검사한다.
- **실제 Runtime 통합 테스트 1개**: loopback HTTP 서버, 실제 프로필 인증, 기본 transport로 승인된 규칙이 맥락에 들어오는지 본다. 이어서 `python -m zaevis.interfaces.session_hook session-start`를 별도 프로세스로 실행해 표준 출력 JSON과 종료 코드 0을 확인한다.
- 로컬 전체 백엔드 996 passed / 10 skipped(Linux, Python 3.13). Ruff·Pyright 0건. `uv lock --check` 일치.

## 확인하지 못한 것 (지원한다고 주장하지 않음)

- **실제 Claude Code가 이 출력을 모델 맥락에 넣는지.** 출력 형식은 Claude Code SessionStart 훅의 `hookSpecificOutput.additionalContext` 형식을 따랐지만, 이 컨테이너에서는 실제 제품으로 확인하지 못했다. 제품 버전별로 실측해 [capabilities.md](capabilities.md)에 기록하기 전에는 "지원"으로 표시하지 않는다.
- **Codex CLI 등 다른 에이전트.** 훅 이벤트 이름과 출력 형식이 다를 수 있다. 제품별 어댑터(출력 형식만 다르게)로 넓히는 것은 후속 작업이다.
- Windows: 프로필·선택 저장소가 POSIX 전용이라 훅도 아무것도 출력하지 않는다(P4와 같음).

## 남은 일 (연결 단계에서)

1. 실제 Claude Code 버전에서 주입, `compact` 재시작, 시간 제한을 실측해 capabilities에 기록한다.
2. 설치 명령(`hooks install`)이 `.claude/settings.local.json`에 diff를 보여 주고 승인받아 쓰게 한다(이슈 #7 A1). 지금은 `print-settings`로 출력만 한다.
3. 선택이 없을 때 "zaevis 작업이 선택되지 않았습니다" 같은 안내를 넣을지 정한다(지금은 조용히 끝남).
4. 판이 바뀌었을 때 무엇이 바뀌었는지(목표·다음 행동·필수 규칙 차이)를 요약해 보여 줄지 정한다. 지금은 바뀌었다는 사실만 알린다.
5. 1번 묶음(`feat/capture-sanitize`)과 합칠 때, 맥락 본문에도 `sanitize()`를 거칠지 정한다. 정본은 이미 승인된 것이라 필요성이 낮지만, 외부 데이터소스 발췌가 섞일 수 있다.
