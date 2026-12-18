# ADR-0005 — 초기 SQLite 마이그레이션 원장

상태: 채택 (Phase 1, 2026-11-30).

ADR-0004의 Python/SQLite 선택을 유지한다. 최초 정본 스키마는 infrastructure의 Python `sqlite3` 어댑터에서 관리한다. SQLAlchemy와 Alembic은 초기 스택 후보로 유지하며, 현재 원장을 이중으로 운영하지 않는다. SQLite 온라인 백업과 명시적인 DDL 트랜잭션을 사용하고 저장소 계약은 ports에 둔다.

- 버전은 1부터 연속이다. 적용한 SQL 문 목록의 SHA-256과 UTC 적용 시각을 기록한다. 이전 버전의 SQL을 편집하면 이후 실행이 실패한다. 수정은 신규 버전으로 추가한다.
- 코드를 통해 배포된 스키마 변경만 이 원장의 입력이 된다. `BEGIN IMMEDIATE`로 writer를 직렬화하고 스키마 변경, 데이터 변경, 원장 기록을 함께 커밋한다. 오류 시 같은 실행의 변경을 되돌린다.
- 원장이 없는 비어 있지 않은 DB는 대상으로 거절한다. 기존 DB의 업그레이드는 운영 흐름에서 스냅샷을 먼저 확보한다. 복구는 별도 파일로 수행하고 무결성, 외래 키, 원장 및 업무 데이터를 검증한 뒤 사용한다.
- workspace 저장소는 ID를 유지하고 revision 조건부 갱신을 적용한다. project의 workspace 참조는 SQLite 외래 키로 확인한다.
- DB 스키마 원장과 Concept Evolution의 승인 및 MigrationRun은 별개다. 승인 결과에서 SQL을 읽거나 실행하는 경로는 추가하지 않는다.
- 개별 마이그레이션 SQL에는 SQLite authorizer를 적용한다. 트랜잭션과 savepoint 제어, ATTACH/DETACH, PRAGMA를 거절한다. 외부 트랜잭션과 원장 기록은 실행기만 제어한다.
