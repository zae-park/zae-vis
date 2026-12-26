# ADR-0025 정확한 Task 권한과 내부 영수증 경계

P5-02 구현 결정. [계약](../phase5-01-design.md)과 [ADR-0024](0024-agent-task-contract.md)를 따른다. 독립 검수 대기.

## 허가 단위

서버가 인증한 활성 Agent 프로필의 현재 세대와 실제 workspace/project/task가 일치해야 한다. 기존 READ 상속으로 세 범위를 각각 확인하며, 자료의 실제 소유 범위와 현재 근거는 P5-00 검증기를 사용한다. PROPOSE는 기존 지식 제안에만 적용한다. 아래 권한은 정확한 Task 하나에만 부여한다.

| 요청 | 내부 영수증 연산 | 추가 권한 |
|---|---|---|
| claim_task, renew_task, reacquire_task | task.claim, task.renew, task.reacquire | task_claim |
| update_task, finish_task | task.progress, task.finish | task_update |
| create_checkpoint | task.checkpoint | task_checkpoint |
| offer_handoff | task.offer | task_offer |
| accept_handoff | task.accept | task_accept |
| end_handoff | task.end | task_end |

get_receipt는 원 연산과 같은 권한을 요구한다. 범용 WRITE를 합성하지 않는다. 기존 Operation과 별개인 TaskOperation은 기존 executor와 HTTP 응답에서 거부한다. 1.0/1.1 capabilities는 기존 READ/PROPOSE와 1.1의 context_eligible만 반환한다. USER 관리, 복구, 목표 변경, 지식 승인 권한은 부여되지 않는다.

## 사설 등록부의 수명

등록된 운영 DB 경로는 서버 설정에서 주입한다. 관리 USER가 활성 프로필과 두 권한 집합의 전체 snapshot을 확인해 교체할 때만 profiles.sqlite3에 task_permissions를 추가한다. 기존 permissions와 한 트랜잭션에서 비교·교체하며, 중복과 실패는 모두 롤백한다. 테이블이 없으면 권한은 0이다. Task 행이 있으면 기존 nonempty 교체는 충돌로 거절하고 빈 교체는 두 집합 모두 삭제한다. 키 회전과 프로필 폐기는 Task 행을 삭제한다. 폐기된 프로필의 기존 권한도 사용할 수 없다. 정본 migration v1–11, checksum, dependency lock과 도메인 백업 범위는 유지한다.

구버전은 별도 행의 존재를 모르므로 READ를 지웠다가 복원할 수 있다. 따라서 활성 승인 표시는 메모리에서만 유지하고 PID, 서버 등록부 인스턴스, 운영 DB 경로, 프로필 세대 및 전체 snapshot에 결합한다. **서버 재시작, 새 인스턴스, 재업그레이드마다 관리 USER가 전체 목록을 다시 확인하고 명시적으로 교체해야 한다.** 조회, 기존 READ 복원, 인증만으로 활성화하지 않는다. 만료된 Task 행은 재승인 때 제거하거나 만료 시각을 새로 지정한다. 버전 변경 전 기존 서버를 종료해야 한다. 구버전과 신버전의 동시 운영, 복수 서버 간 승인 공유, 실행 중 DB 파일 교체는 지원하지 않는다.

## 실행 순서와 범위

도메인 BEGIN IMMEDIATE 후 등록부 BEGIN IMMEDIATE를 한 번 얻는다. 인증 및 세대를 확인하고 잠금 안에서 서버 UTC를 읽어 만료 경계 이상은 거부한다. 작업 중 별도 등록부 연결을 다시 열지 않는다. 도메인 커밋 또는 롤백이 끝나야 등록부 잠금을 해제한다. 테스트는 같은 프로세스의 별도 스레드 및 SQLite 연결을 사용한다. 독립 프로세스 경합과 강제 종료 복구는 실증하지 않았다.

기존 actor·scope·operation·key 조회와 Receipt/Audit/Outbox 기록 함수를 공유한다. 현재 접근 가능한 판과 체크포인트, 인계 역할 및 연결 근거를 확인한 뒤 1.2 해시가 다르면 IDEMPOTENCY_CONFLICT를 반환한다. 숨은 참조, 회수, 부재는 UNAVAILABLE로 통일한다. 재생은 현재 소유권이나 lease를 요구하지 않으며 다시 기록하지 않는다. 성공 결과는 현재 실행 허가를 의미하지 않는다.

운영 코드에서 신규 전이는 전부 거부한다. 합성 쓰기와 강제 실패는 pytest 전용이다. 실제 lease, 복구, 진행, 체크포인트, 인계 전이와 상대 프로필 검증은 P5-03–05에서 각각 검수한다. 1.2 전송·광고, UI, 모델 연결은 이번 범위에 없다.

## 독립 검수 후 보완한 근거 검증 순서

인증, 세대, 만료, 정확한 작업 계보와 조상 READ, 명령 권한은 모든 요청에서 같은 잠금 안에 확인한다. 그 다음 영수증 키를 먼저 찾는다. 새 요청만 현재 판을 읽어 다음 정책을 적용한다.

| 경로 | 새 요청의 근거 검사 | 영수증 조회·재생 시 검사 |
|---|---|---|
| update_task | 현재 판 번호와 기준 ID 전체 및 순서를 맞추고 요청에서 유지·추가하는 모든 자료를 검증한다. 저장된 결과 판의 목표와 기준 정의·결과·근거를 대조한다. | 이전 판은 같은 Task에 실제로 존재해야 한다. 제거된 자료의 현재 효력은 요구하지 않는다. 결과 판의 모든 근거는 계속 검증한다. |
| end_handoff | 같은 Task의 열린 offer와 그 판 번호, 당사자와 서버 시각을 검사한다. 현재 판이 바뀌어도 해당 offer의 판을 기준으로 한다. | offer와 연결 체크포인트의 소속, 작성자, 판, 종료 상태와 역할을 검사한다. 만료는 처리 시각 기준이다. Task 자료와 체크포인트 내용의 유효성은 요구하지 않으며 자료와 체크포인트 ID를 반환하지 않는다. |
| 나머지 | 현재 판의 근거를 검증한다. 제안·수락은 연결 체크포인트도 검증한다. | 해당 결과의 전후 판과 참조된 체크포인트, 인계 연결 및 근거를 검증한다. |

만료 시각과 관계없이 revoked 요청은 송신자만, rejected 요청은 수신자만 할 수 있다. 명시적 expired 요청은 서버 시각이 만료 시각과 같거나 그 이후일 때 양 당사자에게 허용한다. 이때 역할이 맞는 revoked·rejected 요청도 expired로 기록할 수 있다. 과거 종료 이후 시간이 지나도 기록 시각을 사용한다. 메타데이터 검사는 근거의 승인이나 효력을 보증하지 않는다. 과거 영수증에 무관한 최신 판의 자료 오류, 소유자 변경과 lease 만료는 재생 조건에서 제외한다. 원 결과의 가시성을 확인한 뒤에만 해시 충돌을 알린다. 실제 상태 전이는 여전히 차단한다.
