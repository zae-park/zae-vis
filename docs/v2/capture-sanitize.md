# 자동 수집의 정제와 범위 필터 — 참고 구현

2027-01-01 · 브랜치 `feat/capture-sanitize` · 이슈 [#6](https://github.com/zae-park/zae-vis/issues/6)(결정 1) · [#7](https://github.com/zae-park/zae-vis/issues/7)(A2, A3)

별도 세션의 구현이 참고할 수 있게 먼저 만든 **참고 구현**이다. 어떤 수집 경로에도 아직 연결하지 않았다. DB, migration, 공개 API, collector.v1 계약은 바꾸지 않았다. 실제로 쓰려면 상세 설계와 독립 검수를 거친다.

## 무엇을 만들었나

| 파일 | 역할 |
|---|---|
| `backend/src/zaevis/domain/sanitize.py` | 비밀 마스킹, 제어 문자 제거, 크기 자르기. `Sanitized` 값 타입 |
| `backend/src/zaevis/domain/capture_scope.py` | `.zaevis.toml` marker 해석, ignore 패턴, 수집 허용 판단 규칙 |
| `backend/src/zaevis/infrastructure/capture_scope.py` | 가장 가까운 marker 찾기, 링크·파일 종류 확인, 전역 끄기 스위치 |
| `backend/tests/test_capture_sanitize.py`, `test_capture_scope.py` | 합성 데이터 테스트 50개 |

`domain/`은 표준 라이브러리만 쓴다(`tests/test_boundaries.py` 규칙).

## 정제 (`sanitize`)

- **순서**: 입력이 64KiB를 넘으면 정규식을 돌리기 전에 거절한다(`TooLarge`). 그다음 제어 문자를 지우고(탭·줄바꿈은 유지), 전체 글에서 비밀을 가린 뒤 크기를 자른다. 자른 뒤에 가리면 잘린 경계에서 비밀 조각이 규칙에 안 걸린 채 남을 수 있어서 이 순서로 한다.
- **규칙**: 레거시 `server/src/redact.ts`의 RULES(2026-11-26)를 같은 순서로 옮겼다. 추가로 v2 에이전트 토큰 모양(`zae_agent_…`)과 고엔트로피 문자열 검사를 넣었다.
  - 고엔트로피: 32자 이상이고, 영문 소문자·대문자·숫자가 모두 섞였으며, 문자당 4.3비트 이상인 토큰을 가린다.
  - 순수 16진수(git SHA, digest)는 작업 기록에 자주 나오고 유용하므로 건드리지 않는다.
- **사용자 규칙**: `SanitizePolicy.with_custom()`으로 최대 32개, 각 200자까지 받는다. `[CUSTOM]`으로 가린다. 정규식 실행 시간은 제한하지 않으므로 패턴 검토가 필요하다(후속).
- **크기 등급** (`SizeClass`):
  - `PROMPT` 16KiB: 사용자 요청, 압축 요약
  - `EXCERPT` 2KiB: 도구 출력, 알림, 어시스턴트 답(선택)
  - 앞뒤 절반을 남기고 가운데에 `[... N bytes omitted ...]`를 넣는다. UTF-8 글자 경계에서만 자른다.
- **보고서** (`SanitizeReport`): 규칙 이름과 횟수, 지운 제어 문자 수, 원래 크기, 남긴 크기, 잘라 낸 크기만 담는다. 가린 값은 담지 않는다. `policy_revision`은 collector `Stage.redaction_revision`에 그대로 쓰면 된다.
- **멱등성**: 같은 정책으로 두 번 돌려도 결과가 같고, 두 번째에는 아무것도 가리지 않는다.
- **`Sanitized` 봉인**: `sanitize()`만 만들 수 있다. 봉인은 프로세스마다 새로 만드는 키로 계산한 HMAC이고, 글과 보고서에 묶여 있다. 그래서 직접 생성하거나 `dataclasses.replace()`로 글을 바꾸면 `TypeError`가 난다. 실수를 막는 장치이고, 이 모듈 내부를 일부러 건드리는 코드까지 막지는 않는다.
- `find_secrets()`: 이미 저장된 글을 검사할 때 쓴다. 규칙 이름과 횟수만 돌려준다.

### P6-02 `collector_input.screen`과의 차이
| | 사용자가 직접 넣는 입력 (P6-02) | 자동 수집 (이 구현) |
|---|---|---|
| 비밀이 보이면 | 입력 전체를 **거절** | **가리고 통과** |
| 이유 | 사용자가 보고 다시 고를 수 있다 | 세션 전체를 버릴 수 없다 |

두 방식은 따로 둔다. 자동 수집 경로의 `Item.content`는 `Sanitized`만 받도록 연결하는 것이 다음 단계다.

## 범위 필터 (`scope_for`)

- **허용 목록 방식**: 세션 `cwd`에서 위로 올라가며 가장 가까운 `.zaevis.toml`을 찾는다. **marker가 없으면 수집하지 않는다.**
  ```toml
  capture = "on"          # "on" | "off"
  project_id = "<uuid>"   # 선택. 나중에 등록된 producer와 대조
  ignore = ["secrets/**", "*.sqlite"]
  ```
- **marker 검사**: 모르는 키, 잘못된 타입, 8KiB 초과, 링크로 된 marker는 거절한다(`INVALID_MARKER`). ignore 패턴은 최대 64개, 각 200자까지이고, `..`와 절대 경로는 안 된다.
- **ignore 패턴**: gitignore와 비슷하다.
  - `**`는 여러 폴더, `*`와 `?`는 한 단계 안에서만 맞는다.
  - `/`가 없으면 어느 깊이에서든 이름으로 맞추고, `/`가 있으면 프로젝트 루트 기준이다.
  - 항상 제외하는 기본 목록: `.env*`, `*.pem`, `*.key`, `id_rsa*`, `.netrc`, `.npmrc`, `.git/**`, marker 자체 등
- **링크 이탈**: `cwd`와 대상 경로를 모두 실경로로 풀고, 프로젝트 루트 밖이면 `OUTSIDE`다. 프로젝트 안의 symlink가 밖을 가리켜도 마찬가지다.
- **전역 끄기**: `<상태 폴더>/capture.off` 파일이 있으면 모든 수집을 멈춘다(`KILL_SWITCH`).
- **판정 결과** (`ScopeDecision`): `allowed`, 이유(`Reason`), `project_id`, 프로젝트 안 경로. 이유는 ok, kill_switch, no_marker, invalid_marker, marker_off, outside, ignored 중 하나다.

## 검증

- 새 테스트 50개 통과. 전체 백엔드 테스트 1,037개 통과, 10개 건너뜀(로컬, Linux, Python 3.13).
- `ruff check src tests`와 `pyright`(strict, 전체) 0건.
- 토큰 모양 테스트 값은 실행할 때 이어 붙인다(공개 저장소 비밀 검사 대응).
- Windows에서는 symlink 테스트 권한이 다를 수 있다. CI 결과로 확인한다.

## 남은 일 (연결 단계에서)

1. 자동 수집 경로(훅 spool, drain, anarlog 어댑터)에서 저장 전에 `scope_for` → `sanitize` 순서로 부르고, 수집 Item에는 `Sanitized`만 받게 한다(이슈 #7 A1, B3).
2. marker의 `project_id`를 P6-02의 운영자 등록 producer·정책과 대조한다.
3. 사용자 규칙 정규식의 실행 시간 제한(별도 프로세스나 시간 제한 엔진)
4. 마스킹 규칙 변경 시 `policy_revision`을 올리는 절차와, 이미 저장된 글을 다시 검사하는 명령(레거시 `zaevis redact`에 대응)
5. 가린 비율이 비정상적으로 높은 입력(예: 거의 전부가 고엔트로피)을 알릴지 결정
