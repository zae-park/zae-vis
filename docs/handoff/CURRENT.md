# P6-01 — Collector Port / Agent Import 계약 및 기준선 검증

상태: BLOCKED — F01/F02 독립 재검수 계약 보완 PASS, 정확 SHA `12d9487d09725aab1c09385356390adea2d686f7` 필수 Python macOS 3.13 CI 대기. [최신 독립 재검수](reviews/P6-01-12d9487.md). 아래 보완 지시는 이력으로 유지하며 추가 코드 변경은 요청하지 않는다. [독립 검수](reviews/P6-01-de9f57d.md), [개발 결과](results/P6-01-de9f57d.md), 검수 구현 `de9f57d2bec492d07d60bda57d54576fe0fb064c`. Phase 5 [최종 PASS](reviews/P5-10-a9e341e.md), [보존 지시](tasks/P5-10.md), [블로그 인계 #16](https://github.com/zae-park/zae-park.github.io/issues/16). Phase 6 설계 기준 Runtime dev `51da42601cdf048ec588bca6261dfde168fe74db`, 착수 문서 기준 dev `0f2ecef5f5ed508b8281d63a4c31a3c40b77f86f`. [Phase 6 설계 및 C01–C10](../v2/phase6-design.md#p6-01-구체-수용-기준-c01c10) / [로드맵](../v2/roadmap.md) / [관찰 경계](../v2/agent-observation-boundary.md).

## 구현 범위

- 최신 dev의 실제 코드와 Phase 6 설계 C01–C10을 대조하고, public contract/producer identity/permissions/managed storage/backup/restore/current evidence/Proposal 및 Phase 5 Task 계약 충돌 여부를 파일·심볼 단위 기록.
- 내부 strict versioned Collector Port, Portable Agent Import envelope/plan/job/result/error/retention/adapter status 및 STT port contract, canonical hash/selection/consent/scope binding, typed logical job state와 실패·replay 모델을 비실행형 타입/결정론적 합성 fixture로 구현. 실제 import parsing/provider adapter/file writer/worker/recording/전사/LLM 호출은 금지. 스키마/권한 변경 및 필요 migration은 설계/ADR에 기록만. 기존 Agent 1.0/1.1/1.2 parser/capabilities/CLI/MCP/UI 및 실제 DB 변경 금지.
- 공개 제품별 포맷과 platform capability는 확인되지 않은 경우 후보/unsupported 표시. 지원 필수의 portable JSON/Markdown/TXT, 이전 메모리/대화 role·source version·branch/order·unknown timestamp, 원본/요약 구분 및 외부 권한·Task 상태 비승계. 합성 데이터만.
- 새 계약의 strict/negative 테스트(C01–C10). 기존 locked Ruff/Pyright/Python 3.12/3.13, Architecture 및 exact SHA CI, 레거시 영향 diff를 보고. Phase 6 조건부 Legacy gate 정책 제안을 검토하고 reviewer 승인 전 현재 workflow 보호 및 최종 main 배포 규칙을 바꾸지 않는다. 실패/취소/미실행 구분.
- ADR 및 구현 경계/파일/테스트/결과를 progress와 separate results에 기록. 독립 검수 전 P6-02 미착수. Phase 5 이전 SQL/migration v1–11/checksum/lock/타입 계약 보존. 실제 운영 파일/계정/녹음/외부 API/모델 설치/비용/비밀 및 main 배포 금지.

## 독립 검수 수용 기준

Phase 6 설계의 C01–C10 전부. P6-02 실행 설계(원자적 ingest, 권한·보존 정책, 실제 migration 필요 여부 포함)는 구현 결과의 code review 이후 별도 확정. C09 기존 기능 회귀 및 정확 SHA CI, C10 독립 리뷰 게이트 필수. [인계 규칙](README.md).

## F01/F02 보완 지시 (2026-12-30 KST)

- F01: 동일 원본의 collect→duplicate을 변조 conflict로 처리하지 않도록 효과/내용 identity와 분류 상태를 분리. 신뢰된 기존 receipt 조회로 신규 effect 없는 duplicate 처리, 사용자 승인 skip 및 all-duplicate/all-excluded no-op 종료, cursor와 부분 실패 정합성. 미확인/타 범위/다른 hash 및 정책의 receipt 또는 명령은 거절. 관련 반례 및 regression matrix는 검수 보고서 참조.
- F02: 승인 유효 중 worker lease 만료의 신뢰된 회수/receipt reconciliation 및 재개 전이. 확인된 committed 결과 보존, 확정 미실행만 새 fence로 재개, 불확정 blocked, 이전 worker/권한·정책·승인 만료/복구본 거절. 동시 회수 CAS 계약 및 backoff/retry 경계. 실제 worker DB 구현 금지.
- 기존 C01–C10 유지. 새 정확 SHA Python/Architecture 필수 및 legacy 영향 diff/실행 상태를 분리 보고. 이전 macOS server 취소를 PASS로 표시 금지. 무관한 legacy 실패/취소는 단계 gate의 조건부 적용 권고, 사용자/리뷰어 정책 승인 전 workflow/보호 변경 금지; main 전체 CI 유지. 동일 항목 무한 재시도 금지. 독립 재검수 전 P6-02 착수 금지.

## 최신 독립 재검수 (2026-12-30 KST)

- F01/F02 독립 합성 207개 판정 통과. Python/Architecture 6/7 성공, macOS 3.13 취소 작업 재실행 queued. 조건부 Legacy 단계 gate의 해당 SHA 적용 승인(미실행은 성공 아님, 최종 main 전체 CI 필수). [검수 및 CI 근거](reviews/P6-01-12d9487.md).
- 정확 SHA 필수 Python CI 완료 전 P6-02 금지. 성공 시 reviewer 최종 PASS 및 상세 실행 설계/인계 등록. 추가 코드 변경 없이 CI 상태만 확인한다.

- 추가 재실행도 동일 두 macOS 작업 cancelled 확인(steps 없음). 재실행 반복 중단. 필수 Python 3.13 macOS 성공이 남아 있으며 P6-02 미착수.

## P6-02 상세 설계 사전 확정 (2026-12-30 KST)

사용자 요청에 따라 [P6-02 승인된 입력의 원자적 수집 상세 설계 및 D01–D12](../v2/phase6-p6-02-design.md)를 먼저 확정했다. 설계 커밋 b73a1dc, Runtime 기준 12d9487. 내부 단일 항목 apply, v12 최소 권한/producer/효과 원장, RAM staging, 원자적 저장 및 독립 검수 기준. **CURRENT는 여전히 P6-01 BLOCKED**, P6-02는 구현 허가 전이다. 필수 macOS Python 3.13 정확 SHA CI 성공 후 reviewer 최종 PASS 및 별도 CURRENT 인계 필요. 반복 runner 취소로 추가 재실행 요청은 하지 않았다. 실제 코드/SQL/API/worker 변경 없음.

## CI 운영 개선 (2026-12-30 KST)

사용자 승인에 따라 두 dev CI의 concurrency를 SHA/event별로 분리하고 실행 중 취소를 끈다. main/PR 및 모든 테스트·release·필수 gate 유지. [취소 근거 및 검수](reviews/P6-01-12d9487.md) / [운영 규칙](README.md#ci-operation-exact-sha). 기존 구현 SHA의 Python macOS 3.13 미실행만 선별 재실행할 수 있으며, hosted runner 미배정이 계속되면 반복 재시도하지 않는다. P6-01 BLOCKED 및 P6-02 미착수 유지.
