# ADR-0001 — 정본 저장소와 실행 스택 후보

상태: 제안, 부분 실증 완료. 2026-11-29.

## 요구사항
정본은 모델/검색 독립, 원자적 변경, revision 검사, 재시도 멱등성, 출처와 변경 이력, 백업/복구를 지원해야 한다. 여러 에이전트가 접근한다고 해서 여러 DB writer 프로세스가 필요한 것은 아니다.

| 선택 | 장점 | 제약 | 판단 |
|---|---|---|---|
| SQLite + 단일 서비스 writer | 설치 간단, 로컬과 단일 원격 서버에서 동일 모델, ACID | writer 경합, 다중 노드 공유 및 동기화 별도, 암호화 별도 | MVP 우선 후보 |
| PostgreSQL | 다중 접속, 서버 운영 및 동시 트랜잭션 확장 | 초기 운영 및 배포 복잡성 | 다중 writer/HA 요구 발생 시 후보 |
| Markdown/JSON 파일 | 사람이 읽기 쉬움 | 정본의 트랜잭션/동시성/제약 직접 구현 필요 | 원본/투영/내보내기만 |
| TypeScript/Node 24 | 현 repo CI/CLI/MCP SDK 활용 가능, UI 계약 공유 가능 | 동기 SQLite 호출은 event loop에 영향; worker/queue 필요성 측정 | backend 우선 후보 |
| Python/FastAPI | ML 처리 생태계와 통합 편리 | 신규 런타임 및 배포 경로, 핵심 CRUD에는 큰 이점 미확인 | 처리 engine 또는 대안 |
| Flutter | 기존 desktop/web UI 및 배포 인프라 | 신규 화면 구조 재작성 및 web UX 비교 필요 | 후보 |
| React 기반 web UI | 브라우저/iPad 접근, headless 서비스와 분리 | desktop 기능/배포 별도 | 후보; UI PoC 후 결정 |

## 실험
server/test/v2-storage-spike.test.ts. 합성 데이터만 사용하는 disposable schema이며 제품 스키마가 아니다.
실행: Node 24의 `node --test test/v2-storage-spike.test.ts` (server 디렉터리). 이번에는 로컬 격리 환경 Node v22.16.0에서 `node --experimental-strip-types --test /tmp/v2-storage-spike.test.ts`로 동일 코드 실행, 3/3 통과. Node 24 CI 및 전체 앱 테스트 결과는 아직 미확인.

- event 재처리: 동일 ID/동일 payload는 no-op, 동일 ID/다른 payload는 충돌 거부.
- handoff: 대상 actor 불일치 거절, 중간 실패 rollback, 성공 후 retry no-op, 두 연결에서 stale revision 거절, checkpoint/ownership 원자적 갱신.
- 재시작 및 백업: 파일 reopen, VACUUM INTO 백업의 task/event 복구, integrity/foreign-key 검사.

검증 범위: 두 연결의 순차적인 경합 시뮬레이션이며 병렬 부하/프로세스 crash, 실제 인증, migration, 백업 암호화, 파일 artifact 포함 복구, PostgreSQL 비교 성능은 미검증. SQLite 파일을 네트워크 공유 디스크나 클라우드 동기화 폴더에 그대로 두는 방식은 채택하지 않는다.

## 권장 방향
MVP는 TypeScript + SQLite + 단일 authoritative service를 우선 검토하고, repository 계약으로 저장 구현을 분리한다. 외부 기기/에이전트 접근은 동일 API를 통해 가능하게 한다. PostgreSQL은 서비스 replica 또는 실제 write contention/운영 요구가 확인될 때 전환 검토. 초기 로컬 개발 및 별도 상시 서버 배치는 양립 가능하다. 프론트 기술과 최종 ADR 승인은 추가 PoC 이후 결정한다.

## CI 검증 업데이트
2026-11-29: dev 6721ac64의 push CI run 46176054083 success 확인. Node 24 서버 3 OS, Flutter app 및 macOS/Windows desktop 성공, release job은 skipped. 해당 CI에는 storage spike가 포함된다. 이전 두 커밋의 run은 취소됨. PostgreSQL 비교 및 최종 UI/스택 선택은 여전히 미완료.
