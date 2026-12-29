# P6-01 — Collector Port / Agent Import 계약 및 기준선 검증

상태: ACTIVE (계약 구현만 허용). Phase 5 [최종 PASS](reviews/P5-10-a9e341e.md), [보존 지시](tasks/P5-10.md), [블로그 인계 #16](https://github.com/zae-park/zae-park.github.io/issues/16). Phase 6 설계 기준 Runtime dev `51da42601cdf048ec588bca6261dfde168fe74db`, 착수 문서 기준 dev `0f2ecef5f5ed508b8281d63a4c31a3c40b77f86f`. [Phase 6 설계 및 C01–C10](../v2/phase6-design.md#p6-01-구체-수용-기준-c01c10) / [로드맵](../v2/roadmap.md) / [관찰 경계](../v2/agent-observation-boundary.md).

## 구현 범위

- 최신 dev의 실제 코드와 Phase 6 설계 C01–C10을 대조하고, public contract/producer identity/permissions/managed storage/backup/restore/current evidence/Proposal 및 Phase 5 Task 계약 충돌 여부를 파일·심볼 단위 기록.
- 내부 strict versioned Collector Port, Portable Agent Import envelope/plan/job/result/error/retention/adapter status 및 STT port contract, canonical hash/selection/consent/scope binding, typed logical job state와 실패·replay 모델을 비실행형 타입/결정론적 합성 fixture로 구현. 실제 import parsing/provider adapter/file writer/worker/recording/전사/LLM 호출은 금지. 스키마/권한 변경 및 필요 migration은 설계/ADR에 기록만. 기존 Agent 1.0/1.1/1.2 parser/capabilities/CLI/MCP/UI 및 실제 DB 변경 금지.
- 공개 제품별 포맷과 platform capability는 확인되지 않은 경우 후보/unsupported 표시. 지원 필수의 portable JSON/Markdown/TXT, 이전 메모리/대화 role·source version·branch/order·unknown timestamp, 원본/요약 구분 및 외부 권한·Task 상태 비승계. 합성 데이터만.
- 새 계약의 strict/negative 테스트(C01–C10). 기존 locked Ruff/Pyright/Python 3.12/3.13, Architecture 및 exact SHA CI, 레거시 영향 diff를 보고. Phase 6 조건부 Legacy gate 정책 제안을 검토하고 reviewer 승인 전 현재 workflow 보호 및 최종 main 배포 규칙을 바꾸지 않는다. 실패/취소/미실행 구분.
- ADR 및 구현 경계/파일/테스트/결과를 progress와 separate results에 기록. 독립 검수 전 P6-02 미착수. Phase 5 이전 SQL/migration v1–11/checksum/lock/타입 계약 보존. 실제 운영 파일/계정/녹음/외부 API/모델 설치/비용/비밀 및 main 배포 금지.

## 독립 검수 수용 기준

Phase 6 설계의 C01–C10 전부. P6-02 실행 설계(원자적 ingest, 권한·보존 정책, 실제 migration 필요 여부 포함)는 구현 결과의 code review 이후 별도 확정. C09 기존 기능 회귀 및 정확 SHA CI, C10 독립 리뷰 게이트 필수. [인계 규칙](README.md).
