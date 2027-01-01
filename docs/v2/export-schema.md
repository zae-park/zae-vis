# Markdown 내보내기와 공개 JSON Schema — 참고 구현

2027-01-01 · 브랜치 `feat/export-schema` · 이슈 [#7](https://github.com/zae-park/zae-vis/issues/7)(A14, C1)

별도 세션의 구현이 참고할 수 있게 먼저 만든 **참고 구현**이다. `dev`에는 합치지 않는다. DB, migration, 공개 API, `ports/collector.py`(P6 작업 중인 파일)는 바꾸지 않았다.

## A14 · 정본의 읽기 전용 Markdown 사본

`backend/src/zaevis/infrastructure/markdown_export.py` · `export_markdown(executor, actor, scope, target, generated_at=…)`

- **사람이 읽는 거울**: 지식 자산마다 Markdown 파일 하나를 만든다. 읽고, diff하고, git에 보관할 수 있다. **거울일 뿐**이라 이 파일을 고쳐도 정본에 반영되지 않고, 다시 가져오는 경로도 없다. 다시 넣으려면 수집 경로(collector)를 거쳐야 한다. 정본은 그대로 SQLite다.
- **권한**: `executor.read(actor, scope, …)` 한 번의 권한 검사된 스냅샷에서 읽는다. READ 권한이 없으면 `PermissionError`를 내고 아무 파일도 쓰지 않는다. 정확히 그 범위의 자산만 내보내고, 하위 범위는 따라가지 않는다(범위마다 따로 내보낸다).
- **결정적 출력**: 같은 저장소와 같은 `generated_at`이면 바이트까지 똑같다. 키와 파일 순서를 정렬하므로 git diff에는 실제 변경만 나온다.
- **구성**:
  ```
  <target>/
    index.md                                  # 목록, 범위, 만든 시각, 보관 제외 수
    manifest.json                             # 파일별 asset_id, revision, sha256
    procedural.instruction/<asset_id>.md
    project.decision/<asset_id>.md
  ```
  - 파일 머리말: id, type, schema_version, revision, lifecycle, epistemic_state, valid_from/until, reviewed_at, workspace/project id, sources(event/artifact version id, locator, observed_hash)
  - 본문: 내용 JSON을 정렬해 코드 블록으로 넣는다.
- **안전하게 쓰기**:
  - 대상 폴더는 **아직 없어야** 한다. 있는 폴더에는 쓰지 않는다. 폴더는 0700, 파일은 0600이다.
  - 파일 이름은 검증된 type id와 UUID로만 만들고, 내용에서 가져오지 않는다.
  - 코드 블록 울타리는 내용 안의 가장 긴 백틱보다 길게 잡는다. 머리말 값은 JSON 문자열로 넣어서, 저장된 글이 머리말이나 블록을 깨고 나올 수 없다.
- 기본으로 보관된(archived) 자산은 빼고, `include_archived=True`로 넣을 수 있다. 목록 페이지(최대 101)를 넘겨도 끝까지 가져온다. 상한은 10만 개다.

## C1 · 수집 형식의 공개 JSON Schema

`backend/src/zaevis/interfaces/contract_schemas.py` · 결과: [`docs/v2/schemas/collector.v1.envelope.schema.json`](schemas/collector.v1.envelope.schema.json)

- 외부 도구(내보내기 도구, 에이전트, 브라우저)가 zaevis를 import하지 않고도 collector.v1 봉투를 검사할 수 있다.
- `ports/collector.Envelope`(Pydantic)에서 생성하고, 생성된 파일을 저장소에 커밋한다. **둘이 어긋나면 테스트가 실패한다.** 기존 `tests/fixtures/agent-v1.*.schema.json`이 에이전트 계약을 고정하는 방식과 같다.
  ```bash
  python -m zaevis.interfaces.contract_schemas --check docs/v2/schemas
  python -m zaevis.interfaces.contract_schemas --write docs/v2/schemas
  ```
- **안정성 표시** (`x-zaevis-stability`): `stable`은 새 계약 판(collector.v2)에서만 바뀐다는 뜻이고, `proposed`는 같은 판 안에서도 바뀔 수 있다는 뜻이다. collector.v1 봉투는 `stable`이다.
- **스키마로 표현하지 못하는 것** (`x-zaevis-not-covered`): 비밀 문자열 검사, digest·locator와 실제 바이트의 일치, 전체 크기 1MiB, 중복 JSON 키와 깊이, producer 등록 확인. 이것들은 서버가 계속 검사한다.

## 검증

- `tests/test_markdown_export.py` 5개
  - 실제 SQLite에 승인된 규칙·결정으로 파일·머리말·출처·권한 비트 확인
  - 같은 입력 → 같은 바이트
  - 다른 프로젝트 제외, 권한 없는 사용자는 거절되고 아무것도 쓰지 않음
  - 있는 폴더 거절, 내용으로 머리말·블록을 깨는 시도
  - 105개로 페이지 넘김
- `tests/test_contract_schemas.py` 4개: 커밋된 스키마 = 생성 결과, Draft 2020-12 유효성, 실제 봉투 통과와 잘못된 봉투 거절(추가 필드, 다른 판, 빈 항목, 모르는 채널, 필수 누락), 어긋남 감지
- 로컬 전체 백엔드 996 passed / 10 skipped(Linux, Python 3.13), Ruff·Pyright 0건

## 남은 일 (연결 단계에서)

1. CLI나 설정 화면에 "Markdown으로 내보내기"를 붙인다. 출력 폴더는 사용자가 고르고, 선택으로 git 커밋까지 한다.
2. 내용 JSON을 유형별로 사람이 읽기 좋은 문장으로 보여 준다(예: `procedural.instruction`은 instruction과 적용 조건). 지금은 정렬된 JSON만 넣는다.
3. 수집 계약이 바뀌면(P6-02 이후 collector.v2 등) `--write`로 스키마를 다시 만들고, 판을 올리면 새 파일을 추가한다. Agent 1.2 계약의 스키마도 같은 목록으로 옮길지 정한다.
4. 내보낸 사본을 나중에 다시 가져오는 경로가 필요하면, 사본 자체를 import하지 말고 portable JSON(collector) 형식으로 따로 내보내는 안을 검토한다.
