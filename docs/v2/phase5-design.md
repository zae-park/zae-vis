# Phase 5 — 에이전트 작업 인계와 검증 가능한 재개

2026-12-26 KST 갱신 · 초기 설계 기준 dev `43eafe31c85e99d3e5192135107cacb25c163d3e`, P4 구현 `21a4900554528f16940761834bc90e4135dfd8fb`. [P5-00 독립 PASS](../handoff/reviews/P5-00-41e29bd.md), [P5-01 상세 계약 확정](phase5-01-design.md). P5-01은 비실행 계약과 합성 검증만; 실제 Agent 1.2 공개는 P5-06. 기존 P5-01~P5-10/H01–H12 유지.

[로드맵](roadmap.md) · [P4 종료](phase4-exit.md) · [P4 클라이언트](phase4-client.md) · [작업 정본 ADR-0006](adr/0006-task-revision-handoff.md) · [명령 ADR-0007](adr/0007-command-transaction.md) · [Agent Grant ADR-0021](adr/0021-agent-grants.md) · [Context ADR-0023](adr/0023-context.md) · [P4 독립 검수](../handoff/reviews/P4-09-21a4900.md)

[에이전트 실행과 관찰 자산화 확장 경계](agent-observation-boundary.md) · Computer Use 등 외부 실행 결과는 기존 정본에 연결하며 실제 수집 어댑터는 P6 이후 계획이다.

## 1. 목표와 문제

여러 에이전트가 같은 지식에 접근하는 P3, 필수 규칙·현재 상태를 조립하는 P4만으로는 협업이 끝나지 않는다. 다음 담당자가 실제로 작업을 이어받고 완료 근거를 남기며, 이전 담당자의 늦은 쓰기를 거절해야 한다. Phase 1의 내부 Task/Checkpoint/Offer/Lease/Fence와 Receipt를 다시 만들지 않고 실제 클라이언트·권한·UI에 연결한다. Working Memory는 별도 요약 Asset이 아니라 Task와 Checkpoint의 View다. 지식 제안과 사용자 승인 정책은 유지한다.

합성 실증: 사용자 U가 테스트 추가 Task와 검수 기준을 정하고 두 개의 별도 프로필 A/B를 승인한다. A(Codex 후보)는 테스트 초안을 작성하고 증거를 연결해 checkpoint를 만든다. B(Claude Code 후보)는 명시적 offer를 검토하고 수락, 최신 규칙·상태·artifact를 읽고 남은 테스트를 실행한다. 같은 task ID로 완료한다. 실제 제품의 지원 경로를 시험한 후 선택하며, 임의의 다른 실제 에이전트 제품도 근거가 있으면 대체 가능하다. 단순 MCP 전송 도구 또는 두 mock 호출은 실제 모델 실증으로 세지 않는다. 비용이 발생하거나 사용자 로그인이 필요한 경우 사전 동의/수동 검증 경로를 사용한다.

```mermaid
sequenceDiagram
    participant U as USER
    participant A as Agent A
    participant S as ZAE-VIS Local Runtime
    participant B as Agent B
    U->>S: Task 및 두 프로필의 최소 권한 설정
    A->>S: Claim + Context 조회
    A->>S: 진행/근거 + Checkpoint
    A->>S: Offer (현재 Revision)
    B->>S: Offer 조회 및 명시적 Accept
    S->>S: CAS + Owner/Lease/Fence + Checkpoint + Receipt/Audit/Outbox
    A->>S: 오래된 쓰기
    S-->>A: 거절
    B->>S: 현재 Context 다시 조회
    B->>S: 검수 근거 기록 및 완료
    U->>S: 완료 근거/이력 확인
```

그림은 계획이며 외부 제품의 자동 호출·세션 전송을 의미하지 않는다. 실제 Git checkout, 파일 편집, 테스트 실행은 각 에이전트의 환경에서 수행된다. ZAE-VIS의 Fence는 자체 정본 쓰기만 방어하며 외부 Git/파일/셸의 부수효과를 통제하지 않는다. 이를 명시하고 실증에서는 격리된 공유 합성 저장소, commit SHA 기반 checkout과 작업 디렉터리 분리를 사용한다.

### 에이전트 독립적 작업 인계

zae-vis는 에이전트를 실행하거나 화면/키보드/브라우저를 제어하는 래퍼가 아닌 지식 및 상태 관리 서비스다. 코딩은 실제 모델 PoC의 첫 사례일 뿐 도메인 제약이 아니다. 조사·문서 작업·Computer Use 같은 외부 작업 역시 동일 Task/Checkpoint/Handoff와 기존 Event/Artifact 근거 참조로 표현한다. 수집 채널·도구/제품 이름·media type으로 지식 유형이나 권한을 결정하지 않는다. Observation은 Event의 표현이며, 원본 Evidence는 Artifact Version, 검토된 의미는 기존 Knowledge Asset Revision에 대응한다. 세 층의 구현 계약과 수집/보존 범위는 [확장 경계](agent-observation-boundary.md)를 따른다.

P5에서 신규 Computer Use schema, 자동 수집, 화면 저장/제어 또는 멀티모달 추출을 구현하지 않는다. 기존 허가된 등록/참조 경로를 재사용하고, 비코딩 합성 문서/구조화 관찰 결과로 동일 인계 계약을 회귀 검증한다. 이미지 등 지원되지 않는 입력 형식은 P5에서 억지로 지원하지 않고 제한을 표시한다.

## 2. 권한과 계약

- P3 Agent 1.0/1.1 요청 및 기존 HTTP 계약을 그대로 유지한다. 제안 버전 1.2에서만 Task 명령을 좁게 공개한다. P5-01에서 구현 경로와 정확한 이름/스키마/최대 크기/오류/지원 목록을 고정하고 ADR로 기록한다. HTTP·CLI·MCP는 동일한 Application Service를 공유한다.
- 프로필 등록부의 현재 USER 관리 Grant를 재사용한다. READ, PROPOSE와 별도로 Task claim/update, checkpoint, offer/accept/terminate, evidence attach 등 **작업 명령에 한정된 허용 능력**을 설계한다. 기존 범용 WRITE를 그대로 외부에 열지 않는다. 기존 도메인의 WRITE 요구와 새 허용 능력 사이의 매핑은 정확한 task 범위·연산별 정책으로 제한한다. Task 생성/목표·검수 기준 정의, Grant 관리, 지식 승인·Registry 적용, 강제 회수 및 복원 활성화는 USER에 남긴다. 에이전트가 완료 기준 자체를 완화하거나 자신에게 권한을 부여하지 못한다.
- 인증은 서버 등록부 기준. actor/시간/Grant/fence 발급 값은 요청으로 위조할 수 없다. 새 쓰기는 SQLite 쓰기 잠금 후 신원 세대와 Grant 재확인, 커밋까지 잠금 순서 유지(ADR-0021). 대상/조상 READ, 실제 계보, 현재 출처 효력, actor와 task 소유권은 별도 검사한다. READ 없이 존재·개수·owner·offer·경합 정보를 유추할 수 없게 한다.
- Task/Offer 선택은 신뢰된 ID로 한다. USER가 승인한 같은 workspace의 명시적 대상 Actor에게만 offer한다. 전체 프로필 탐색/다른 프로젝트 열거 금지. 수신자 전용 목록/조회는 접근 가능한 task의 제안만 제한·페이지 처리한다. 수락 전 B가 task/context/필요한 artifact에 READ 및 작업 권한을 가졌는지 확인하되, 다른 actor의 Grant 세부 사항은 반환하지 않는다.
- get_context는 지금처럼 읽기 전용이고 소유권·실행 승인을 부여하지 않는다. 현재 owner 전용 lease 상태 조회에서 필요한 fence/revision/만료 시각을 제공하며 다른 actor에게는 비공개. 권한 확인 후 Receipt 재조회/응답 재구성 시에도 현재 공개 범위를 검증한다. 이미 반환된 사본 회수는 불가능하다.

### 제안 명령 그룹 (정확한 명칭은 P5-01에서 고정)

| 연산 그룹 | 필수 입력/권한 및 효과 |
|---|---|
| claim / renew / reacquire | task ID, expected revision, 기존 소유권 필요 시 fence, 제한된 lease 요청, idempotency key; 서버 시계로 계산, 현재 Grant |
| update / finish | task ID, expected revision, fence, next action·blockers·criterion 결과와 versioned evidence, key; 목표/기준 정의 변경 금지; 완료는 모든 기준 passed + 유효한 근거 |
| checkpoint | task ID, expected revision/fence, 짧은 작업 요약과 artifact version 참조, key; 불변 revision 고정, 완료 의미 없음 |
| offer / accept / end | task/offer ID, expected revision, offer 시 현재 checkpoint·fence·명시적 target, key; 수락은 인증된 target + 권한 + 만료 + 현재 revision |
| handoff inbox / own lease / receipt | 읽기 전용, 명시적 범위·현재 권한, 필요한 최소 필드; 기존 receipt replay와 새 키 거절 구분 |

버전 1.2의 JSON 필드·strict parsing·error mapping과 1.0/1.1 회귀를 첫 단위에서 확정한다. 기존 공개 계약에 없는 임의 파일 접근, 자유 명령, 모델 이름을 권한으로 쓰는 경로는 금지한다.

## 3. Lease와 인계

기존 Task 상태 전이를 존중한다. offer 자체는 소유권 변경이 아니다. 현재 revision의 Checkpoint만 허용하고, 이후 진행 갱신/Lease renew로 revision이 변하면 기존 offer는 stale로 간주한다. offer 종료/재제안 가능성을 명시한다. 제안 중 heartbeat가 offer를 무효로 하는 경우 사용자에게 안내하며 예약된 takeover를 가정하지 않는다. B가 수락하면 새 owner·lease·revision·fence, 후속 Checkpoint, offer accepted, Receipt·Audit·Outbox를 같은 트랜잭션에서 확정한다.

- lease는 서버 UTC 시각에서 계산하고 만료 경계(now >= expiry)에 쓰기 거절. 단조 fence는 최초 획득, 인계, 만료 후 재획득 또는 강제 회수 시 기존 정책과 호환되도록 증가시킨다. 동일 revision/fence 경쟁은 최대 1 성공.
- 만료는 자동 완료/이전이 아니다. 기존 owner의 명시 재획득은 현재 권한·현재 revision·만료 상태 및 재확인으로만, 다른 owner로 넘어가는 만료 복구는 USER가 승인하는 명시적 recovery command로만(세부 상태 전이 및 fence 증가 P5-03 확정). 활성 lease 중 다른 actor가 claim하거나 무단 takeover하는 경로 금지.
- 응답 유실 시 동일 actor·scope·operation·key·request hash로 재시도; 다른 payload는 충돌, 이미 수락된 offer에 다른 key는 거절. 회수/만료 이후 영수증은 현재 권한 정책에 따르며 재실행은 하지 않는다. 오래된 fence가 남은 외부 프로세스는 ZAE-VIS 변경 불가. 백업 복구본의 Command/Outbox 차단 유지; Restore Epoch와 운영 활성화는 범위 밖.
- 선택적 client renew는 실제 진행 중 또는 명시 호출에만 수행하고 idle daemon을 설치하지 않는다. 오류/응답 유실/권한 회수는 사용자에게 보여주고 현 상태를 다시 확인한다. 일시 실패를 새 요청으로 재실행하지 않는다.

## 4. 작업 근거, 사용자 화면과 복구

작업 재개 자료: 현재 Task revision/목표/검수 기준 및 상태 + P4 승인 규칙/결정 + 명시 Checkpoint(과거) + 접근 가능한 Artifact Version/commit ID/test output. 참고 메모의 지시를 명령으로 실행하지 않는다. 수락 후 반드시 새 Context 조회, 이전 owner snapshot을 현재 것으로 사용하지 않는다. 예산 초과 시 중단하고 더 큰 허용 용량 또는 수동 확인 경로를 제공한다.

Artifact: 기존 관리 파일 digest·provenance·Scope 모델을 재사용한다. 외부 Git commit은 immutable identifier와 별도 접근/검증 상태를 표시하고 URL만으로 실제 내용이나 테스트 성공을 인정하지 않는다. 실제 출력·commit을 묶은 합성 manifest와 비코딩 합성 문서/관찰 자료를 사용하여 파일/해시/크기/참조를 검증한다. 검수 기준 및 checkpoint는 Git commit 또는 test output 필수 필드를 일반 작업에 강제하지 않는다. Artifact Version의 가용성·provenance·현재 READ를 동일하게 확인하며, 보고만 존재하는 경우 근거의 의미 검증 또는 Task 완료를 자동 확정하지 않는다. Task 전용 Evidence 저장이 없다면 기존 project 소유 Artifact를 정확히 연결한다. Agent 임의 경로 파일 업로드나 shell 실행은 열지 않는다. 필요 시 USER가 지정한 파일의 제한 ingestion을 별도 승인된 정책으로 구현한다. criterion passed는 관측 결과와 첨부된 증거를 표현하며 일반 작업의 의미상 참/거짓을 자동 증명하지 않는다. 실증의 검증 기준은 별도 독립 runner 실제 테스트로 대조한다.

로컬 UI는 기존 동일 출처 웹 화면을 확장한다. Task 목록/상태, 현재 소유자 및 lease 상태(권한 있는 USER에 한정), 기준별 결과/근거, 체크포인트 타임라인, 송수신 offer와 수락/거절/회수 가능 상태를 제공한다. 대기·만료·stale·권한 부족을 구분 가능한 범위에서 표시한다. Receipt 성공과 화면 갱신 오류를 분리하고 늦은 응답을 폐기한다. 사용자가 의도하지 않은 인계/권한 확장 없이 명시적 확인을 제공한다. 실제 Chromium desktop/mobile과 새로고침·경합 검증.

## 5. 실행 백로그 및 독립 검수

[선행 보완 P5-00 상세 설계 및 E00–E08](phase5-00-design.md)를 먼저 구현·독립 검수한다. 현재 근거 검증 경계를 공통화하고 기존 명령 및 Context 회귀를 검증한다. 기존 H01–H12 및 Phase 4 종료 PASS는 유지한다. P5-00 PASS 전 P5-01은 시작하지 않는다.

| ID | 범위/출력 | 검수 기준 |
|---|---|---|
| P5-00 | 기존 근거 무결성/현재 효력, Context 및 Task/Checkpoint/Handoff 검증 보강 | E00–E08: 실제 파일·locator·권한·계보·철회·경합·롤백 및 비코딩 관찰 자료; 독립 PASS 후 P5-01 |
| P5-01 | [상세 설계 및 A01–A12](phase5-01-design.md), 기준선 대조: 기존 Task/Command/HTTP 및 Agent identity/Grant 코드 분석, ADR, strict 1.2 계약과 합성 request/result schema, 권한 매트릭스 | 기존 1.0/1.1 그대로; 허용 연산 명시; 위조 actor/Grant·목표 변경·범위 누락/미지원 필드 거절; 비코딩 작업의 근거 참조 및 허가된 제한 조회 계약 명시; P5-00 검증 재사용; 실행 경로 아직 열지 않음 |
| P5-02 | 작업 명령 Application adapter와 narrow task capability/Grant, Receipt 조회 | 실제 SQLite; 권한 회수·만료·scope/조상/계보·동시 변경 거절, 허용되지 않은 정본 쓰기 0, 기존 명령 호환 |
| P5-03 | Claim/Renew/Reacquire/USER recovery 및 Fence | 가상 시계 경계, 2 연결 동시 획득/renew/만료/재획득, 오래된 fence 실패; 원자적 롤백·재시작; 완료로 오인 0 |
| P5-04 | 진행·Checkpoint 및 Artifact/검수 근거 | 현재 불변 revision·출처/해시, 증거 없는 passed/완료·기준 변조·옛 근거·타 범위 거절; 합성 비코딩 문서/관찰 참조 인계 및 회수; response-loss replay |
| P5-05 | Offer inbox/view, accept/end 및 변경 감지 | 정확 target만, 동시 수락 최대 1, stale/만료/회수/권한 회수 거절, 새 key 재수락 차단, 원자적 후속 checkpoint 및 전체 롤백 |
| P5-06 | HTTP·CLI·MCP 1.2 공개, capabilities | 같은 합성 자료로 3 경로 의미 일치, 필요 시 허가된 제한 artifact 조회 계약 검증, 버전/오류/출력 제한, 키 비노출, 1.0/1.1 회귀; transport 검증과 모델 검증 분리 |
| P5-07 | 참조 클라이언트 시작/인계/복구 + P4 연결 | Context 재조회, 명시 승인, 선택 세대/지연 응답, credential 회수·lease 상실·응답 유실 이후 행동 차단/재개; 과거 checkpoint 현재 승격 0 |
| P5-08 | 로컬 Task·Handoff 운영 화면 | Chromium desktop/mobile; 명시적 승인 및 Receipt 표시, 검수 기준별 근거, race/reload/권한 오류 및 기존 UI 회귀 |
| P5-09 | 실제 두 에이전트 PoC + ChatGPT 지원 경로 조사/실측 | 두 별도 모델 기반 제품/프로필에서 동일 Task 이어받아 commit/test 결과 남김; 지원되지 않는 제품은 제한과 재현 조건, 합성 전송만으로 PASS 금지 |
| P5-10 | Exit Gate, 재현 문서, 전체 regression 및 독립 검수 | H01–H12, 정확 SHA의 CI 및 외부 실증 증거 확인; 누락/미실행 명시, 운영 지원 범위·블로그 인계 자료; 다음 Phase 자동 시작 금지 |

매 단위는 dev 직접 push, 기존 migration SQL/checksum 유지(필요한 새 migration만 append), locked Ruff/Pyright, Python 3.12/3.13 pytest, Chromium/레거시 회귀 및 동일 SHA CI. 개발 결과와 독립 리뷰를 구분한다. 원격 CI 성공만으로 모델 행동 성공이라 하지 않는다.

## 6. Exit Gate (H01–H12)

| ID | 시나리오 / 관측 |
|---|---|
| H01 | 기존 v1.0/1.1 read/propose, P4 필수 맥락/권한 및 기존 Task HTTP 호환 |
| H02 | 인증 actor·Grant·scope·조상·owner 확인, 숨은 데이터 및 금지 연산 노출 0 |
| H03 | 두 독립 연결에서 claim/renew/accept/recovery 경합, 각각 최대 1 유효 전이 |
| H04 | stale revision/fence, 만료·회수 및 이전 owner 쓰기 거절, 정본 효과 0 |
| H05 | checkpoint/offer가 현재 불변 Task revision에 결합; 다른 target/과거 checkpoint 수락 거절 |
| H06 | 명령 중간 실패 주입 시 Task·Offer·Checkpoint·Receipt·Audit·Outbox 전체 롤백 |
| H07 | 응답 유실·재기동 후 같은 키 동일 receipt, 키 충돌 및 다른 키 중복 거절 |
| H08 | 완료 기준 NOT_RUN/FAILED 또는 잘못된 근거이면 완료 불가; 실증 결과 독립 검증; 비코딩 합성 관찰/문서 참조에도 동일 권한·검수·인계 및 회수 정책 적용, Git 필수 가정 없음 |
| H09 | 수락 후 최신 Context 재조회, 새 규칙·권한 회수·과거 성공/악성 메모·예산 초과 대응 |
| H10 | UI 작업/인계/실패/복구 관측, 결과와 갱신 오류 분리; 복구본 실행 차단 유지 |
| H11 | 모델 기반 Agent A 작업 → checkpoint/offer → Agent B accept → 같은 Task 완료; 실제 CLI/제품 실행 증거, 프로필/OS/버전/조건, 합성 worktree·commit·테스트 digest, 독립 runner 관측 기록. 불가하면 BLOCKED(또는 사용자 승인으로 범위를 명시 축소; 원래 기준 PASS 아님) |
| H12 | ChatGPT 지원 경로(직접 MCP/명시 package/manual bridge 중 실제 가능한 것) 시험, 미지원 및 수동·자동 여부 구분. GitHub 개발 인계는 zae-vis Runtime 증거가 아님. 별도 사용자 동의 없는 유료/API/원격 공개 금지 |

실제 에이전트 실증은 원본 로그 대신 합성 요청/응답의 정제된 관측 자료, task ID/revision/fence 변화, receipt ID, artifact digest, 독립 테스트 결과를 보존한다. 사람이 조작한 단계도 기록한다. 에이전트의 일반적인 규칙 준수율·모델 품질 또는 무인 실행의 보장을 주장하지 않는다.

## 7. 범위 밖 / 사용자 결정

Computer Use 실행 엔진, 원격 화면/입력 제어, 세션 탈취/감시 및 Agent Wrapper는 zae-vis 제품 범위 밖이다. 명시 제출/수집 어댑터(Computer Use 포함), 자동 asset 수집/추출/병합은 P6, 인터넷 서버·동기화·운영 Restore Epoch는 후속 범위, 고급 검색/Graph/모델 최적화 및 멀티모달 locator·추출/검색 품질 확장은 P8. [Phase별 상세 확장 경계](agent-observation-boundary.md#4-phase별-구현-및-검수-경계)를 따른다. 자동 스케줄러, 에이전트 프로세스 기동, 외부 제품 세션 복사, 멀티 에이전트 동시 작업 분할 및 임의 외부 명령 실행은 P5 필수 범위가 아니다. 사용자가 두 제품을 직접 호출해도 H11은 충족 가능하며 자동 여부를 구분한다. 기존 POSIX 저장 범위를 유지하고 Windows ACL 지원은 별도 검토한다.

P5-01의 상세 설계가 신규 task 권한, 별도 프로필 DB additive table(P5-02), 기존 1일 lease 상한, 만료 복구, 엄격한 Agent 1.2 grammar/result, 제한 근거 조회를 확정한다. 외부 제품 실증의 접근 환경 및 사용자 승인 비용/로그인 조건은 P5-09 전에 확인한다. P5-00 독립 PASS 유지; P5-01 구현 및 검수는 별도이며 활성 작업은 CURRENT 기준. P4 dev 로컬 범위 PASS 유지, main release 별도 승인.
