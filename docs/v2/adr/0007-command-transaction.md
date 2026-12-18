# ADR-0007 — 공통 SQLite 명령 트랜잭션

상태: 채택 (Phase 1, 2026-11-30).

`CommandService`는 인증된 Actor와 타입이 있는 요청을 받아 `SQLiteCommandExecutor`에 위임한다. 실행기는 `BEGIN IMMEDIATE` 이후 같은 연결에서 Grant를 조회하고 신뢰 가능한 UTC 시각을 읽는다. 잠금 대기 이전의 시각을 lease 및 Grant 판단에 재사용하지 않는다. 실행 시각은 잠금 이후 권한 검사를 시작하는 시점이다. 현재 명령은 외부 I/O를 기다리지 않는 짧은 트랜잭션을 전제로 한다.

권한을 먼저 검사한 뒤, Actor·정확한 Scope·Operation·Key의 Receipt를 찾는다. 동일 hash는 원래 Receipt를 반환하고 다른 hash는 충돌이다. Receipt 조회에도 해당 명령의 현재 Grant가 필요하며 다른 Actor의 키를 조회할 수 없다. Scope별 생성 권한은 Project의 경우 Workspace, Task의 경우 부모 Project에서 평가한다. Receipt는 본문 대신 정본 ID와 revision, 결과 참조를 반환한다. 참조를 따라 정본을 읽을 때는 별도의 READ 권한을 평가한다.

명령에 바인딩된 Repository는 동일 연결에서 검증과 변경을 수행한다. 트랜잭션 종료는 실행기만 담당한다. 변경, 성공 Receipt, 확정 결과 Audit, Outbox가 모두 커밋된 이후 응답을 반환한다. 실행 예외의 경우 전부 롤백한다. 권한 거절이나 유효성 검사 예외, 제약 위반, 일시 DB 오류의 실패 Audit를 별도 트랜잭션에 남기지 않는다. 무효 입력과 비즈니스 충돌을 DB busy 같은 재시도 가능한 오류와 구분한다. Proposal의 rejected/conflict/withdrawn이나 Handoff의 expired/rejected/revoked는 성공적으로 기록된 도메인 결과이며, 오류로 롤백된 실행과 구별한다.

메타데이터 이력은 원본, 요청·응답 본문 또는 자격 증명을 복제하지 않는다. 키는 불투명 식별자로 취급하고 민감 값을 넣지 않는다. 감사와 Outbox에 담긴 식별자도 정본의 접근 통제, 보존, 개인정보 삭제 정책에 포함한다. 일반 경로에서 업데이트와 삭제를 차단한다. 감사 조회·보존 기간·삭제 운영은 후속 유지보수 계약에 둔다.

Outbox는 이벤트 본문과 전달 행을 분리한다. 로컬 소비자는 짧은 writer 트랜잭션에서 안정적인 Event ID와 독립 claim token을 임대받고, 커밋 후 처리한다. 수신 확인은 토큰에 바인딩되고 같은 성공 확인은 재실행할 수 있다. 만료 임대는 회수되고 실패 재시도는 지수 백오프(최대 300초)를 적용한다. 처리 후 ACK 전 실패나 백업 복구 이후 중복 전달이 가능하므로 소비자는 Event ID로 중복을 제거한다. 외부 브로커, 분산 워커, exactly-once, 장기 실패 큐는 후속 범위다.

### Lease 회수 후속 계약

별도 회수 명령에 인증된 운영 사용자 전용 Grant와 현재 Task Scope, Expected Revision 및 Expected Fence를 요구한다. 잠금 이후 기준 시각에 lease가 만료됐는지 확인한다. 회수·재획득은 완료나 취소로 해석하지 않는다. 새 소유권 부여와 fence/revision 증가, 이전 Offer 무효화, Receipt/Audit/Outbox는 동일 트랜잭션을 사용한다. 완료 기준은 이전 소유자의 지연 쓰기·오래된 fence·만료 전 회수·권한 위반·동시 회수 경쟁·강제 실패 전체 롤백의 테스트다. 이번 단계에는 회수 명령을 제공하지 않는다.

### Valid Time과 출처 정정·철회

현재 Valid Time fallback은 승인된 과거 Revision의 역사적 근거를 그대로 반환한다. 정정·철회 뒤 과거 Revision이 선택되더라도, 그 역사적 출처가 현재도 승인된 근거라는 뜻으로 해석할 수 없다. 과거 valid-time 진술을 보존하면서 현재 근거 유효성을 투영할 별도 정책이 필요하다. 후속 설계에서 source별 정정/철회 효력 범위, 현재 근거 제외, 권한 회수와 개인정보 Purge의 적용을 확정한다. 이 작업에서는 기존 Revision 선택 또는 출처 이력을 변경하지 않는다.
