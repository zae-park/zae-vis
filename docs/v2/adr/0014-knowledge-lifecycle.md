# ADR-0014 검증 배치와 기존 Proposal의 연결

상태 **Accepted** · Phase 2 P2-04

## 적용 경계와 상태

내부 Python 서비스 `local_lifecycle(executor, registry)`는 수동 사실 원본 전체를 표준 v1 설정으로 추출·검증한다. Draft와 전체 ValidationReport는 미리 보기 자료다. 제출 시 동일한 전체 원본에서 다시 생성하고 미리 보기 및 선택과 대조한다. 클라이언트가 다시 구성한 fingerprint는 인증이나 승인에 사용하지 않는다. 발췌 범위는 P2-02/03 읽기에서 지원하며 이번 쓰기 정책의 단위는 전체 관리 파일이다.

| 권고 | 제출 정책 |
|---|---|
| CREATE | 기존 활성 Fact Identity가 없을 때 기존 CREATE Proposal을 제출한다. |
| ADD_EVIDENCE | 정확한 대상 Asset과 현재 Expected Revision을 선택한다. 보존 정책으로 남길 출처도 다시 검증한다. |
| NO_CHANGE | 새 Proposal 생성을 막는다. |
| REVIEW_CONFLICT | 배치 내 충돌과 원본 불일치는 보류한다. 명시적 대상·Revision·정정 사유를 가진 지원된 단일 정본 충돌은 변경 Proposal로 검토할 수 있다. |
| HOLD / BLOCK | 새 자료 또는 명시적 결정으로 전체 배치를 다시 준비한다. 개별 후보만 재포장해 적용할 수 없다. |

정정·철회로 기존 출처를 변경하려면 이유와 기존 USER 검토가 필요하다. 철회된 출처가 포함된 채로 승계할 수 없다. 이전 Revision의 검증 상태도 승계하지 않는다. 새 검토에서 근거를 명시적으로 확인한 경우에만 기존 승인 규칙이 `verified`를 부여한다. Archive도 이유·대상·Expected Revision을 지정한 Proposal로 진행한다.

기존 Proposal의 pending → approved / rejected / withdrawn / conflict 상태를 사용한다. USER 승인과 작성자 철회는 기존 Grant 규칙을 따른다. 정책이나 정본이 변한 경우 Lifecycle은 적용을 거절하고 pending을 보존한다. 작성자는 철회할 수 있고 검토자는 반려할 수 있다. 새 배치는 재검증 후 다른 Proposal로 제출한다.

기존 수동 Proposal에서 관리 사실 레코드나 관리 바이트 범위를 직접 지정하면 409를 반환한다. 관리 Semantic Fact의 기존 수동 입력은 최대 1 MiB, 정확한 파일 digest 및 whole 관찰 해시를 요구한다. 일반 수동 입력과 기존 타입의 Proposal 계약을 유지한다. 출처 이력이 없는 별도 기록 사이에서 의미상 동일성을 추정하는 기능은 후속 범위다.

## 일관성과 저장

최종 검증에서 입력 출처와 모든 반환 비교 대상을 하나의 SQLite 읽기 스냅샷에서 확인한다. 그 전에 회수된 READ 권한은 해당 Asset과 Revision, 본문, 개수를 결과에서 제외한다. 권한이 확인된 시점 이후의 철회를 호출자가 이미 받은 응답에 소급 적용할 수는 없다.

추출과 검증은 쓰기 트랜잭션 밖에서 실행한다. CommandService는 제출 및 승인 시 같은 writer 스냅샷에서 현재 Grant와 Scope, 명시적 provenance의 권한·효력, locator·관찰 해시, 파일 digest, 정책과 fingerprint, 정본 비교 및 Expected Revision을 검사한다. 파일 확인은 출처 16개 및 파일당 1 MiB로 제한한다. 바뀐 정본 포인터, 같은 정체성의 신규 Asset, 기간·비교 변경은 새 검토가 필요하다. 숨겨진 정체성의 ID나 내용을 공개하지 않는다.

v9의 append-only `knowledge_lifecycle_binding`은 기존 Proposal ID에 정책 버전과 선택 fingerprint, 전체 배치·정본 비교·Proposal의 digest를 결합한다. 제출 시 확정한 배치 정책은 원본 바이트의 불변 digest와 정책 버전으로 묶는다. 제출과 승인 시에는 최대 256 KiB의 로컬 사실 문법을 다시 대조해 동일한 배치와 충돌 경계를 확인한다. Proposal·Binding·Receipt·Audit·Outbox는 기존 Command 트랜잭션에 함께 커밋된다. 미제출 배치와 전체 검증 보고서는 영구 저장하지 않으므로 원본에서 다시 준비한다. 제출 후에는 기존 Proposal, 검토와 처리 이력 및 정책 메타데이터가 재시작을 넘어 보존된다.

## 읽기 모델

`reader.pending`과 `reader.proposal`은 현재 Scope와 원본·파생 계보 READ를 확인하고 기존 Proposal과 처리·승인 이력, 제출 당시 검증 단계, 현재 근거 상태와 비교 결과, 호출자에게 가능한 행동을 반환한다. 숨겨진 Proposal과 비교 정보를 페이지에서 제외하고 숨겨진 수를 주지 않는다. Proposal을 쓰는 명령은 다시 권한을 확인한다. HTTP 추출·검증 경로, UI, 실제 LLM 및 Concept 활성화는 후속 범위다.
