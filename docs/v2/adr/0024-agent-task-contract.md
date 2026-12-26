# ADR-0024 · Agent 1.2 작업 인계 계약

[확정 설계 §1–7](../phase5-01-design.md)를 비실행 계약으로 채택한다. 기준 구현 29dd37e, 활성 지시 3ccfcdd. P5-00의 [독립 검수](../../handoff/reviews/P5-00-41e29bd.md)와 동일 구현 SHA의 두 CI 성공을 확인했다. 1.2는 공개 지원 버전이 아니다.

## 대조 결과와 범위

- [ADR-0019](0019-agent-contract.md)와 [ADR-0022](0022-agent-results.md)의 공개 parser, negotiation, 결과 투영과 전송은 그대로 둔다. agent_contract.py의 원문 숫자·중복 키 처리와 ID 형식을 재사용한다. agent_result.py는 영수증을 proposal_id로 표현하고 Task에 소유자 정보를 노출하지 않는다. 새 task receipt와 본인 lease는 별도 DTO다. get_context는 [ADR-0023](0023-context.md)의 패키지 1.0을 유지한다.
- [요청](../../../backend/tests/fixtures/agent-v1.2.schema.json) · [결과](../../../backend/tests/fixtures/agent-v1.2.result.schema.json) · [예제](../../../backend/tests/fixtures/agent-v1.2.examples.json) · [정책 표](../../../backend/tests/fixtures/agent-v1.2.policy.json). agent_contract_v12.request_schema와 agent_result_v12.result_schema가 생성한다. 기존 7개와 신규 13개를 구분한다. 예제는 독립 합성 사례이며 순차 실행 기록이 아니다. 권한 및 capability 예제도 가상 입력이다.
- JSON Schema 2020-12는 구조와 기본 제약을 표현한다. 원문에서 UTF-8, 중복 키, 안전 정수와 소수 정밀도, 정수 토큰, 요청 65536바이트와 응답 1 MiB를 확인한다. 필드의 UTF-8 바이트 수, UUID 정규화 후 중복, locator 순서, UTC, base64 정규형·디코딩 크기 및 관찰 해시, 연산 간 일치 조건은 parser와 check_pair도 함께 검사한다. byte_length는 선택한 범위의 바이트 수로 해석했다. get_knowledge의 payload는 기존 등록 타입별 검증을 거친 JSON 객체가 전제다. DTO가 임의 본문의 비밀 정보나 사실성을 판별하지 않는다.
- [ADR-0006](0006-task-revision-handoff.md)의 TaskChange는 전체 details를 받고 과거 판 checkpoint도 허용한다. 기존 accept 입력에는 expected_revision이 없다. 1.2는 현재 기준 ID 전부를 서버가 대조하고 기존 목표·순서·설명을 유지한다. 새 checkpoint와 offer는 현재 판만 사용한다. accept는 수신자가 보낸 판과 저장 offer 및 현재 판을 대조하고 source fence는 서버에서만 조회한다. 이 대조와 정확한 부모 관계는 후속 실행 단계에서 검증한다.
- domain/work.py의 최대 하루 lease와 만료 후 owner 유지 정책을 따른다. claim은 READY, renew는 활성 본인, reacquire는 만료된 동일 소유자로 한정한다. 만료 시각을 포함해 만료로 판정한다. 소유권 재취득 시 fence를 증가시키고 안전 정수 초과는 거절한다. 만료된 작업의 복구와 무효 근거 제거는 로컬 USER 전용이다. 활성 작업 강제 탈취를 허용하지 않는다. repair 후 BLOCKED에서 USER의 재계획을 거친다. 만료 종료 영수증은 소유권 이전을 뜻하지 않는다.
- 현재 근거는 P5-00 verify_current를 후속 adapter에서 재사용한다. 기준·메모에는 ArtifactVersion UUID를 저장한다. 관찰 범위와 해시는 출처에 연결한다. 현재 근거 검증과 과거 이력 조회를 구분한다. 한 번 연 파일에서 전체와 선택 범위를 검증하고 최대 65536바이트까지 반환하는 동작은 아직 구현하지 않았다. 외부 파일 동시 변경과 마지막 출처 행 소실에 대한 기존 제한은 유지된다.

## 권한과 영수증

[ADR-0021](0021-agent-grants.md)의 READ·PROPOSE 상속을 유지한다. 신규 권한은 정확한 task 한 곳에만 부여한다. 모든 신규 연산에 조상까지의 READ가 필요하다. 정책 표의 빈 대안 배열은 get_evidence의 추가 권한이 없음을 뜻한다. get_handoff는 송신자 task_offer와 수신자 task_accept를 구분한다. end_handoff는 task_end 및 종료 역할을 확인한다. 대상·송신자 활성 상태와 권한 회수, 근거에 대한 별도 READ도 검사해야 한다.

현재 agent_access의 유일한 공개 쓰기는 ProposeKnowledge이고 infrastructure/command의 일반 task 명령은 WRITE를 요구한다. P5-02에서 일반 WRITE를 만들지 않고 연산별 권한을 연결한다. [ADR-0007](0007-command-transaction.md)의 writer 잠금 후 registry 단일 잠금, 서버 시각·권한 확인, 영수증 확인, 신규 요청 검증과 원자적 기록, commit 후 잠금 해제 순서를 사용한다.

일치 기준은 actor·정확 scope·내부 command·key다. hash는 canonical_hash로 key를 제외한 정규화 요청 전체를 계산한다. UUID 대소문자와 객체 키 순서, 기본 배열 생략은 동등하고 배열 순서는 의미가 있다. 응답 유실 시 같은 신원과 키로 먼저 조회한다. replay에도 현재 권한과 결과 참조 가시성이 필요하다. UNAVAILABLE에서 새 키로 재실행하지 않는다. 실패 envelope는 TEMPORARY_FAILURE만 재시도 가능하다. HTTP·CLI·MCP 매핑은 기존 계약을 유지한다.

## 저장소 및 공개 계획

정본 v6의 revision·lease·fence와 checkpoint·handoff, v7의 TEXT operation 및 영수증을 활용한다. v1–11 SQL과 체크섬 및 의존성은 변경하지 않는다. agent_identity의 별도 permissions CHECK가 read/propose만 허용하므로 P5-02에서 설계 §5의 task_permissions를 USER 명시 관리 시에만 추가한다. 테이블 부재는 권한 0개다. 기존 비어 있지 않은 권한 교체로 task 권한이 숨겨지지 않도록 전체 CAS를 요구하고, 빈 교체·프로필 회수는 전체 효력을 없앤다. 이전 버전으로 되돌리면 신규 권한은 사용되지 않는다. 재승인과 관리 표시를 후속 단계에서 시험한다.

P5-01은 DB 접근·DDL·권한 등록·명령·제품 실행을 제공하지 않는다. P5-02–05에서 실행 정책을 구현하고 P5-06에서 공개 여부를 검증한다. H01–H12와 실제 두 모델 실증은 후속 범위다.

## P5-01 독립 검수 후 결과 계약 보완

[검수 반례 F01–F03](../../handoff/reviews/P5-01-ce74cf0.md)를 반영한다. [정상 예제](../../../backend/tests/fixtures/agent-v1.2.examples.json)와 [거절 예제](../../../backend/tests/fixtures/agent-v1.2.rejections.json)는 합성 자료다.

### F01 · 작업 영수증

| 명령과 결과 | before_revision | after_revision | result_ref |
| --- | --- | --- | --- |
| claim, renew, reacquire, update, finish의 applied | 요청 판 | 요청 판 + 1 | null |
| accept의 accepted | 요청 판 | 요청 판 + 1 | 수락 후 체크포인트 |
| create_checkpoint의 applied | null | 고정한 요청 판 | null |
| offer의 offered | null | null | 제안한 체크포인트 |
| accept의 expired, end의 rejected·revoked·expired | null | null | null |

모든 필드를 명시한다. 판은 양의 안전 정수다. 결과 스키마가 명령과 outcome별 필드 타입 및 null 여부를 제한한다. 결과 파서는 두 판 사이의 +1 관계를 직접 응답과 get_receipt 모두에서 검사한다. 원래 쓰기 요청이 있을 때 check_pair가 expected_revision과 대조한다. 체크포인트 생성은 after_revision만 요청 판과 비교한다. 재조회 자체에는 원래 요청 판이 없으므로 그 대조까지 보장하지 않는다.

### F02 · 권한 표시

server_operations는 서버의 지원 목록이다. workspace 또는 project 조회에는 task 권한과 신규 task 연산의 grant_eligible을 표시하지 않는다. 정확한 작업 범위에서도 task 권한 표시는 read를 요구한다. 신규 연산의 grant_eligible은 read와 행렬에 지정된 대안 중 하나를 요구한다. get_evidence는 read만 필요하다. 스키마와 파서가 응답 내부 권한 조건을 확인하고 check_pair가 요청 범위를 확인한다. 다른 주체의 권한이나 실제 실행 가능성을 추론하지 않는다.

### F03 · 수락 전 검토

list_handoffs는 목록 항목만 제공한다. get_handoff에서 available이면 checkpoint 상세가 필수이며 그 ID와 작업 판이 제안과 일치해야 한다. stale·expired·closed는 권한과 현재 근거를 확인할 수 있을 때만 상세 생략을 허용한다. 상세가 있다면 같은 연결 조건을 적용한다. 과거 정보만으로 수락을 승인하지 않는다. 읽기 권한이나 근거 검증이 부족하면 단건은 UNAVAILABLE, 목록은 해당 항목 제외로 처리한다. 상세 생략으로 실패를 숨기지 않는다. 실제 판정과 조회는 P5-05에서 연결한다.
