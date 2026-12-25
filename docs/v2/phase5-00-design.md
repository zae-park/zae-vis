# P5-00 — 현재 근거 무결성과 인계 기반 보강

설계 (2026-12-22 KST). 선행 작업/독립 검수 게이트. Phase 4의 기존 로컬 범위 PASS를 변경하지 않는다. 착수 기준과 이력은 [인계 문서](../handoff/CURRENT.md)를 따른다.

[Phase 5](phase5-design.md) · [관찰 자산화 확장 경계](agent-observation-boundary.md) · [출처 효력 ADR-0011](adr/0011-evidence-current-validity.md) · [Task ADR-0006](adr/0006-task-revision-handoff.md) · [Command ADR-0007](adr/0007-command-transaction.md) · [Context ADR-0023](adr/0023-context.md)

## 1. 배경과 확인할 코드 경계

P5의 외부 작업 명령을 열기 전, 기존 정본의 증거 참조가 실제 관리 원본과 현재 효력을 보장하는지 확인한다. 기존 Phase 4 종료 범위와 신규 인계 요구는 구분한다. 다음은 정적 검토에서 발견한 보완 후보이며, 구현자는 최신 dev에서 실패 재현 또는 이미 충족된 테스트 근거를 먼저 기록한다.

- `backend/src/zaevis/interfaces/agent_access.py`의 `verify_sources`: Scope/READ, 상태, provenance 및 storage 메타데이터를 확인하지만 그 자체에서 관리 원본 파일을 읽거나 bytes-range 관찰 해시를 확인하지 않는 경로가 있다.
- `backend/src/zaevis/infrastructure/extraction.py`의 `source_storage`, `verified_managed_bytes`, `verify_observation`: 기존 실제 바이트/경로/digest/locator 검증을 재사용할 후보이며, 추출 전용 제한과 공통 근거 크기 정책을 구분한다.
- `backend/src/zaevis/infrastructure/work.py`의 `_validate_artifacts`, `_validate_criteria`, `_write_checkpoint` 및 offer/accept: 참조 해석과 권한 확인 외에 현재 유효성/관리 파일 무결성을 신규 근거 사용 시 확인하는지 대조한다. 기존 Command Service와 HTTP에서도 우회가 없어야 한다.
- P4 Context의 mandatory/optional 근거 검증, 현재 권한·스냅샷 재확인, 오류/예산 정책을 보존한다. 기존 Agent v1.0/1.1 및 HTTP 조회 계약의 공개 필드와 호출 이름을 바꾸지 않는다.

## 2. 목표 계약

```mermaid
flowchart TD
    E[Existing Event / Artifact Version] --> V[Shared evidence validation]
    V --> A[Scope / READ / provenance]
    V --> B[Current validity / redaction]
    V --> C[Managed bytes / digest / locator]
    A --> G{Usable current evidence?}
    B --> G
    C --> G
    G -->|Yes| T[Context / Task / Checkpoint / Handoff]
    G -->|No| R[Block required use or omit optional reference]
    E --> H[Immutable historical records]
    H --> I[Authorized historical metadata]
```

이 그림은 목표 계약이며 신규 공개 API나 구현 완료를 의미하지 않는다.

- 현재 근거 사용 검증은 ID/type/version, 정확한 계보 및 소유 Scope/조상 READ, 현재 정정·철회·redaction, 실제 관리 파일 digest, 지원 locator와 관찰 해시를 독립적으로 확인한다. 모든 명시적 provenance를 bounded traversal하며 cycle/한도 초과/미확인 필수 참조는 안전하게 실패시킨다. 경로 이탈/symlink 및 파일 누락·손상·같은 크기의 바이트 변경을 거절한다.
- 관리 파일은 기존 안전한 파일 접근/해시 검증을 재사용하고 전체 digest와 `whole` 또는 지원되는 `bytes:start:end` 관찰 범위를 확인한다. 미지원 locator 및 불일치 관찰 해시는 증거로 인정하지 않는다. 한도는 기존 지원 파일 크기 및 Context 예산과 대조하여 문서화하며 큰 파일은 bounded/streaming 접근을 고려한다. 관리 데이터 전체를 메모리에 무제한 로드하지 않는다.
- 외부 URL, 미확인/외부 storage_ref, legacy opaque metadata는 허가된 이력/참고 참조로 보존 가능하나 원본 바이트 검증이나 주장의 사실성 증명으로 표시하지 않는다. 실제 증거가 필요한 mandatory Context/criterion passed/finish 등에서는 검증 불가능을 성공으로 취급하지 않는다. 기존 메타데이터 조회·과거 이력은 삭제/수정하지 않으며 허용된 범위만 조회할 수 있다. 외부 fetch/자동 다운로드/임의 경로 읽기는 추가하지 않는다.
- 출처 유효성은 정본 상태의 현재 판정이다. digest 일치는 저장된 바이트의 무결성을 의미할 뿐 사실 여부, 주장 뒷받침, 사용자 승인이나 현재 외부 페이지 내용의 정확성을 의미하지 않는다. 기존 Knowledge 검토/검증/Revision 계약을 유지한다.
- Context 필수 근거 실패는 기존 실패/차단 의미론을, 선택적 근거 실패는 기존 안전한 제외 의미론을 사용한다. 응답 공개 직전 권한/현재효력/참조 변경을 기존 스냅샷 정책에 맞게 재확인한다. 숨은 ID·개수·경로·다른 actor Grant를 오류로 노출하지 않는다. 역사적 조회와 새로운 근거 사용 경계를 구분한다.
- Task 진행/criterion passed·완료, Checkpoint, Offer 및 Accept에서 신규로 의존하는 근거와 해당 명령이 새로 확정하는 현재 근거를 검증한다. 특히 offer 이후 철회/권한 회수/파일 손상 시 accept는 실패해야 한다. 수락자는 자신의 현재 READ/Scope 정책을 적용한다. 기존 stale evidence는 불변 이력에 보존하고, 무효 근거 제거·교체·재검수까지 blanket validator로 막지 않는다. 단순 과거 이력 조회를 새 완료로 간주하지 않는다.
- 공통 명령의 잠금/권한 순서 및 트랜잭션 경계 안에서 현재 DB 상태를 재검증한다. 바이트 검증은 실제 사용 시점과 최대한 결합하며, 동시 외부 파일 변경까지 SQLite가 원자화한다고 주장하지 않는다. 실패 시 기존에 명세된 별도 종료 효과를 제외하면 Task/Revision/Checkpoint/Offer/Receipt/Audit/Outbox의 새 효과 없이 롤백한다. 기존 성공 Receipt의 동일 키 재시도는 현재 공개 권한을 재확인한 후 replay하며 재실행·새 현재 승인을 의미하지 않는다.
- 구현은 제품/도구/채널에 독립적이어야 한다. 기존 허가된 등록 경로를 이용한 합성 문서·구조화 관찰 자료를 Task/Checkpoint/Offer에 연결한다. Git commit/test output은 가능한 예시일 뿐 일반 작업의 필수 필드가 아니다. 기존 수동 파일 등록 경로를 사용하되 신규 에이전트 업로드/수집/원격 파일 접근을 도입하지 않는다.

## 3. 독립 검수 수용 기준 (E00–E08)

| ID | 테스트 및 합격 조건 |
|---|---|
| E00 | 기존 기준선과 위 세 경계의 재현/코드 대조. 이미 충족된 항목은 기존 테스트 근거, 미충족 항목은 수정 전 실패와 수정 후 성공을 기록. |
| E01 | 관리 원본의 정상 whole/bytes-range, 잘못된 locator/관찰 해시, 파일 누락/손상/같은 길이 변조, 경로 이탈/symlink, 크기·계보 한도 검증. 정상 지원 크기 회귀 없음. |
| E02 | 직접/파생 출처 정정·철회·redaction, Scope/조상 READ 및 권한 회수. 다른 범위의 참조/ID·개수·경로 비노출. 외부/미확인 참조는 허용 이력과 실제 증거 사용을 구분. |
| E03 | P4 mandatory 실패/optional 안전 제외, 권한 및 효력 재확인, read-only/no mutation, 예산·기존 v1.0/1.1 계약 회귀. |
| E04 | 기존 로컬 Command/HTTP 경로의 criterion passed/완료 및 Checkpoint/Offer/Accept에서 불량 근거 사용 거절, offer 이후 철회/손상/수신자 READ 회수 검증. 과거 이력 보존과 무효 근거를 정상 근거로 교체·재검수 가능. |
| E05 | 두 독립 연결에서 출처 변경/명령 경합, 강제 실패 주입, 새 정본 효과/Receipt·Audit·Outbox 전체 롤백, 성공 receipt 재조회와 새 요청 구분, 재시작 후 동일 판정. 실제 파일 변경과 SQLite의 원자성 한계를 기록. |
| E06 | 합성 비코딩 문서와 JSON 관찰 결과를 기존 허용 방식으로 등록하고 Task→Checkpoint→Offer→Accept→완료 및 근거 회수 검증. Git·코드·테스트 실행을 일반 도메인 필수 조건으로 두지 않음. 실제 Computer Use 성공으로 세지 않음. |
| E07 | 기존 migration SQL/체크섬과 공개 계약 보존, locked Ruff/Pyright Strict, Python 3.12/3.13 pytest, Chromium 통합 및 레거시 테스트. 동일 구현 SHA의 Python·Architecture CI 및 레거시 CI 확인; 미실행/대기/실패는 그대로 표시. |
| E08 | 코드·테스트·정확 SHA·CI·제약을 결과/독립 리뷰에 각각 기록. 심각한 미해결 결함, 미검증 핵심 기준 또는 CI pending이면 PASS 불가. |

## 4. 후속 연결 및 제외 범위

P5-01은 이 기준을 Agent 1.2에 맞는 근거 참조/제한 조회 계약 및 권한 매트릭스로 명세한다. P5-04는 evidence attach와 기준별 현재 검증을 재사용하고, P5-05는 수락 시 수신자 검증을 이어받는다. P5-06은 허가된 artifact 내용/참조 조회가 필요할 경우 제한된 동일 Application Service를 HTTP/CLI/MCP로 노출하고 계약/제한을 검증한다. 무제한 파일 접근이나 새로운 ingestion은 금지. P5-07은 최신 Context·근거 실패 시 재개 차단을 검증한다. 기존 P5-01~10 및 H01~H12는 유지한다.

P5-00 범위 밖: 새로운 Task capability/Agent 1.2 구현, API 변경, 자동 에이전트 실행, Computer Use/외부 모델 통합, screenshot/OCR/신규 locator, collector, 멀티모달, 동기화, 운영 restore, purge. 새 테이블/type 및 migration은 기본적으로 추가하지 않으며 불가피한 구조 변경은 별도 설계 검토를 요청한다. 실제 개인정보나 외부 계정 없이 합성 데이터만 사용한다.

구현자는 context-handoff skill을 따르고 결과를 `docs/handoff/results/P5-00-<implementation-short-sha>.md`에 기록한다. 리뷰어는 별도 리뷰와 PASS/FAIL/BLOCKED를 기록한다. 사용자 착수 승인 및 CURRENT 활성화 이후에만 구현하며, P5-00 독립 PASS 전 P5-01을 시작하지 않는다. Phase 5 전체 완료 후 기존 블로그 인계 및 Phase 6 별도 승인 규칙을 유지한다.

## 5. 구현 시 선택한 경계

- 현재 근거는 기존 관리 파일 열기와 추출의 locator 해석을 공유한다. 파일을 열었을 때의 크기만큼 최대 1 MiB씩 읽고 조기 EOF와 뒤에 추가된 바이트를 검사한다. 추출 입력 상한 1 MiB와 Context 기본 8192바이트는 원본 파일 상한으로 사용하지 않는다. 기존 8 MiB 텍스트·128 MiB 오디오도 전체 읽기가 가능하다. bytes의 양 끝은 기존 7자리 무부호 정수 표현이고 끝은 제외한다.
- 검증 호출당 경로 깊이 32, 중복 포함 256개 참조까지 허용한다. 각 소유 범위의 READ를 확인하고 각 노드의 직접 정정·철회 판정을 검사해 상위 무효화를 전파한다. 더 큰 파일과 중복 계보는 읽기 시간과 쓰기 잠금 시간을 늘릴 수 있다. 파일 시스템의 동시 외부 수정까지 SQLite가 원자적으로 보호하지 않는다.
- 신규 legacy import는 원본 전체를 관찰하므로 whole을 기록한다. 기존 경로 locator의 동일 항목 재시도와 이력은 보존한다. 기존 경로·package-event처럼 관찰 범위를 확인할 수 없는 메타데이터는 현재 증거로 승격하지 않는다. 새 근거로 다시 등록해야 한다. 해시 일치는 주장이나 문서 내용의 사실성 판정에 쓰지 않는다.
- 새 작업 상태에 남는 근거와 체크포인트가 고정하는 근거, 제안과 수락 시점의 근거를 검사한다. 과거 판에만 있는 무효 근거는 교체를 막지 않는다. 기존 권한과 영수증 재생 경계를 유지한다.
- 출처의 position이 0부터 연속인지 확인한다. 원래 개수나 별도 서명이 없는 기존 스키마에서는 마지막 행만 제거되거나 순번까지 다시 작성된 손상을 순번 검사만으로 식별할 수 없다. 불변 트리거를 우회한 저장소 전체 변조에 대한 보장은 제공하지 않는다.
