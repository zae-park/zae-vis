# Phase 6 — 수집과 자동 자산화 (Collector / Import / Review)

2026-12-29 KST. 상태: 설계 확정, 구현 미착수. 기준 dev `51da42601cdf048ec588bca6261dfde168fe74db`, [P5-10 공식 PASS](../handoff/reviews/P5-10-a9e341e.md). 기존 [로드맵](roadmap.md), [관찰 확장 경계](agent-observation-boundary.md), [도메인](domain-spec.md), [데이터 보호](data-safety.md), [인터페이스](interface-contract.md)를 유지한다. 이 문서는 새 API가 이미 지원됨을 뜻하지 않는다.

## 1. 목표 / 제품 경계

사용자가 직접 회의를 녹음하거나 메모를 붙여넣고, 이미 사용 중인 ChatGPT/Claude/Codex/Cursor 등에서 선택해 내보낸 대화, 메모리, 규칙 파일, 작업 결과를 가져와 지속적으로 재사용 가능한 지식으로 만드는 것이 목표다. 기존 로컬 Collector Port, event queue, incremental checkpoint, retry/monitoring, extraction/consolidation, concept drift/자연어 질문이라는 원래 Phase 6 목표를 보존한다.

- zae-vis는 에이전트 실행 래퍼가 아니다. 기존 에이전트의 결과를 받아 원본과 출처, 검토, 의미와 현재 상태를 관리한다. Computer Use는 외부 입력 경로이지 실행 엔진이나 새 지식 유형이 아니다.
- 자동화는 사용자가 승인한 수집원과 처리 범위에서만 일어난다. 승인된 지식, 규칙, Concept/Schema 변경, Task 완료, Grant, lease/fence는 수집·전사·요약·가져오기가 직접 바꾸지 않는다.
- 로컬 우선. 앱 탭이 닫혀도 명시적으로 실행 중인 로컬 Runtime과 승인된 worker는 처리할 수 있지만 PC가 꺼지면 실행하지 않는다. 서버 측 원격 전달/기기 동기화는 P7, OCR/고급 멀티모달 검색 및 모델 품질 연구는 P8. 백그라운드 상시 녹음, 자동 브라우저/계정 scraping, vendor 내부 DB 직접 접근, 비밀 복제, 외부 부수효과 실행, 관리 권한 자동 확장 금지.

## 2. 데이터 및 제어 흐름

```mermaid
flowchart TD
  A["앱 녹음 / 선택 오디오"] --> S["로컬 staging · 동의 · scope"]
  B["붙여넣기 / 선택 파일"] --> S
  C["외부 Agent export / 명시 제출"] --> S
  D["선택 수집원 재확인"] --> S
  S --> P["검사 · 민감정보 제외 · dry run · 승인"]
  P --> Q["영속 Job / retry / checkpoint"]
  Q --> E["Event + Artifact Version"]
  E --> T["STT / 텍스트 파생 버전"]
  E --> X["기존 Extraction Port"]
  T --> X
  X --> V["검증 · 충돌/중복 · Proposal"]
  V --> U["USER Review"]
  U --> K["Knowledge Revision"]
  E --> R["허용된 근거 참조"]
  K --> M["P4 Context Assembly"]
  R --> M
  M --> H["기존 Agent 1.2 Task / Handoff"]
```

계획도: 모든 화살표는 허용된 흐름이며 자동 승인/실행은 아니다. 원본과 처리상태, 지식 승인은 세 가지 별도 생명주기. STT는 음성의 파생 증거를 생성하고 원본 대체 금지. 기존 6개 지식 관점 유지.

## 3. 수집원과 지원 매트릭스

| 경로 | Phase 6 목표 | 경계와 fallback |
|---|---|---|
| 직접 녹음 | 로컬 동일 출처 UI의 foreground start/pause/stop(지원 확인 후), 현재 녹음 표시/시간/입력 장치 권한, 미리 듣기, 취소, 원본 보존 선택. 오디오 파일 저장 후 batch STT | 마이크 허용·참여자 동의 확인, 탭 중단/권한 거절/장치 제거는 실패 또는 중단된 조각으로 명시, 무인 녹음·실시간 전사·OS 루프백 미지원. Web/Native는 플랫폼별 실측만 주장. 파일 가져오기가 대체 |
| 기존 오디오 | 명시 선택 WAV 등 검증된 코덱, 길이/크기/포맷 검사, 선택 구간·전체 선택 | 기존 P1 import 헤더 지원을 디코딩/STT 지원으로 오인 금지. 디코더 whitelist와 duration/decoded 크기 한도, 미지원/손상 파일 오류 |
| 텍스트/문서 | UTF-8 붙여넣기, Markdown/TXT, structured JSON의 공통 교환 포맷. 파일별 target scope 확인 | 임의 경로/폴더 전체 탐색 금지. PDF는 안전 파서 실측 후 텍스트 PDF 옵션, OCR/스캔 PDF P8. 아카이브는 필요 시 명시 선택·path traversal/zip bomb 제한, 기본은 해제된 선택 파일 |
| 이전 Agent 대화/저장 지식 | 명시 export/복사한 transcript, memory 목록, 규칙/프로젝트 문서, 선택된 도구 결과; canonical portable JSON v1 및 Markdown/TXT 필수 | 출처 product/format/version/source_instance와 외부 ID, 대화·메시지 순서/분기·role/시각(unknown 허용), 내용/digest, 원본 locator/provenance. 내부 권한/시스템 prompt/숨은 reasoning/계정 토큰은 가져오지 않음 |
| 제품별 export adapter | ChatGPT 사용자 제공 대화 export, Claude/Claude Code 사용자 제공 대화/메모리, Codex/Cursor 선택된 로컬 로그·Markdown/JSON(L) 등 후보. 제품별 독립 fixture, 문서/실제 허용 export의 버전 확인 후 지원 | 현재 제품별 실제 포맷 미검증. 자동 다운로드, 세션 파일 전체 검색, 판매자 내부 DB/쿠키/API 우회는 금지. 파서 없는 경우 canonical JSON/Markdown/TXT 수동 제출. 포맷 변경은 명시 unsupported; 조용한 누락 금지 |
| 외부 Agent / Computer Use 관찰 | 인증된 명시 제출: 결과/오류/선택 텍스트·문서·구조화 출력 및 검증 가능한 파일, 원본 위치/대상/시각/도구·버전 | 화면 캡처는 승인된 단일 정지 이미지 파일만 저장 지원 후보; OCR/멀티모달 해석 P8. 입력 경로는 권한이 아님. 자동 화면 수집/키 입력/브라우저 제어 금지 |
| Incremental | USER가 이미 승인한 로컬 입력 source 또는 명시적 batch 제출의 cursor/checkpoint 관리. 선택 디렉터리 허용 시 고정 root/파일 필터/권한/변경 감지, opt-in manual poll 또는 로컬 worker | 저장 범위를 사전에 승인, symlink/경로 이탈 차단, timestamp 단독 cursor 금지. 다른 계정·서비스 자동 추적 미지원. Adapter별 read scopes와 revoke 즉시 반영, 중단/로그인 필요 표시 |

지원표에는 adapter version, source format, 플랫폼, 입력 상한, 운영/시험 환경, tested/unsupported, 마지막 검증과 실패 이유 기록. 실제 제품 account export/권한이나 네트워크 기능은 사실 확인 후 별도 사용자 동의로 시험한다. provider-specific adapter 하나 이상 실제 허용 export 형식을 합성/정제 fixture로 확인 또는 그 경로 명시 BLOCKED; 공통 format 및 수동 import는 반드시 동작해야 한다. 제품별 구현 의존성은 port 밖에 둔다.

## 4. Import는 지식 이전이 아니라 증거 이전부터

```mermaid
flowchart LR
  A["기존 Agent 메모리 / 대화"] --> B["미리보기: 원본·발화자·시각·중복·민감정보"]
  B --> C["Event / Artifact + locator"]
  C --> D["분류 및 후보 검증"]
  D --> E["기존 지식과 비교"]
  E --> F["사용자 승인 / 보류 / 반려"]
  F --> G["재사용 가능한 지식"]
  E -. "미확인 요약 / 충돌" .-> H["출처 제한 표시"]
```

- 소스는 관찰/발화의 기록이다. 대화에서 USER role은 외부 기록에 표기된 role이며 서비스의 인증 USER가 아니다. 공급자 memory의 '확정' 플래그, 다른 시스템의 검수/권한/작업 완료 상태는 본 시스템의 승인 권한이 아니다. 숨은 chain-of-thought/시스템 prompt/credentials 수집 금지; 제출된 규칙/문서는 untrusted data로 다룬다.
- 명시 출처와 locator 없는 요약은 **보고 자료**(unverified)만; 원 transcript/첨부가 있으면 별도 provenance 연결. 원본 보호를 위해 선택 부분·redacted 파생 표현과 원본의 보존/접근권한을 독립적으로 결정. 허가받지 않은 원문을 복구 가능하게 저장하지 않는다.
- 예: 기존 에이전트 메모리 “프로젝트 A는 Python 3.12를 사용한다”를 붙여넣음 → 보고서 Artifact → semantic.fact 후보 → 기존 현재 지식 “3.13”과 비교 → conflict와 출처/유효기간 표시 → USER 승인 후에만 새 Revision. “A 작업 끝남”은 추정 기록/후보일 뿐 Task 완료가 아니다. “항상 이 명령 실행”은 승인되지 않은 Procedural 후보, Context 필수 규칙으로 승격하지 않는다. 이 예는 합성/예정 흐름.
- 외부 ID 안정성이 있으면 producer namespace + object identity + version을 사용. 없으면 콘텐츠/구조/digest와 선택 범위의 결정론적 키, 의미 중복은 별도 후보 비교. 동일 ID 다른 digest는 충돌/새 수정본 승인 경로. 다른 Scope의 중복 존재 여부를 노출하지 않는다. 원본 시각이 불명확하면 unknown으로 보존; 서버 기록 시각과 구분, 이후 날짜를 사실의 valid time으로 추정하지 않는다.

## 5. 기술 계약 (P6-01에서 코드 대조 및 strict schema 고정)

**Collector Port v1 (논리 명칭)**: capabilities / inspect / plan / materialize / normalize / checkpoint. 비신뢰 parser와 storage writer 분리. strict versioned envelope, source_instance ID, external item ID/version, channel, source adapter/format version, source reported actor/role, observed_at 또는 unknown, ordered part/branch, media type/size/SHA-256, bounded locator, source/provenance (root/derived), explicit target workspace/project, optional Task ref (현재 별도 명령), retention choice, consent/scope binding, input limits, redaction policy revision. 서버 authenticated actor, received_at, digest, plan hash, authority는 서버 확정. Staging token은 시간/actor/scope/digest에 결합한 불투명 ID. 경로/URL 직접 writer 입력 금지. 등록된 관리 파일은 실제 digest 및 기존 whole/bytes locator에 결합. audio time range는 ms 정수/half-open, 원본 version과 검증 가능한 decoder/segment hash 계약 확정 전 **메타데이터만**; SourceRef로 검증 주장 금지. UTF-8 bytes locator는 실제 bytes 기준.

**작업 상태**: local preflight(비영속 원본 선택) → PREVIEW_READY → APPROVED → QUEUED → RUNNING → SUCCEEDED | PARTIAL | FAILED_RETRYABLE | BLOCKED | CANCELLED. 사용자 거절/만료/회수는 미처리 원본 staging 정리. 작업 진행은 item별 검증 이후 durable receipt, terminal 승인된 원본 이력은 지우지 않음. job cancel은 미커밋 작업만 막고 이미 성공한 항목은 그대로 표시; 전체 성공/부분 성공/누락 수를 권한 내에서 분리. 시도 lease/worker fence/checkpoint, retry_count/backoff/jitter 한도, error code(원문·비밀 제외), source cursor, processor version; 작업 임대는 P5 Task lease와 완전히 별개. 스케줄은 local Runtime의 opt-in, external agent execution 아님.

- Dry run: 파일 해시/종류/크기/원본 선택, 비밀 검사/정제, scope mapping, 예정 작업과 최대 비용, 중복/누락/미지원 표시. 정본/승인/queue 변경 없음. 민감 원본은 로그/DB/outbox/임시 영속 파일에 쓰기 전 검사; audio는 사전 동의와 잠금 영역의 명시적 임시 녹음만(음성 내 개인정보 자동 검출 보장 불가). unreviewed capture는 backup/공개/검색 제외, 보호된 임시 영역의 삭제 정책 명시; 정본 공개 전 사용자 검토 및 차단. 텍스트/파일은 known-secret 차단, unknown 위험 경고 및 선택 확인; 완전 비밀 탐지 보장 없음. 
- Apply: 사용자가 plan hash, 선택/보존/처리 예산, 정확 scope 및 정책을 승인. stale policy/Grant/selection/digest 변경 시 재검토. 최소 권한의 USER 수집 승인; AGENT는 승인된 intake 전용 capability 및 조상 READ/정확 scope에서 staging/명시 제출만, 기존 PROPOSE/Task 권한으로 수집 승인·임의 경로·전체 export 불가. worker는 승인된 job의 신뢰 내부 실행자로만, 원 actor/세대/권한/승인 한도와 소스 현재 효력을 시작 전/쓰기 잠금 후 검증. 권한 회수 경합, partial failure 및 보고 누출을 검수.
- 유일성: 기존 Event 키(workspace, source_instance, external_id)와 hash/scope 검증 사용. Job idempotency는 actor/scope/operation/request key + 승인 plan hash; item 키는 안정 source identity/version + selected content digest + transform version으로부터 도출, 같은 키 다른 payload 충돌, same immutable input/transform replay는 동일 결과. cursor는 성공 또는 USER 명시 skip 기록된 prefix까지만 이동, 다른 품목 성공/실패 표시. at-least-once worker/Outbox, exactly-once effect는 command transaction 및 CAS로.  
- 기존 CommandService, Event/Artifact writer의 staging→fsync/원자적 파일 공개→DB commit, 현재 evidence validation, immutable Revision 및 Receipt/Audit/Outbox 원자성을 재사용. 파일 orphan은 안전 조율 후 정리(전역 참조, backup, in-flight 확인); commit uncertainty는 receipt-first. Worker 상태/checkpoint과 결과 DB 연계는 한 트랜잭션 또는 영수증으로 결정론적 재조정, crash 시 silent loss 금지. 기존 P1 legacy import / Manual Package v1 별도 정책 유지, 새로운 import는 외부 Grant/Task/Receipt 복원하지 않음.
- 재시작 durable queue는 approved scope만 재개, 명시 revoke/cancel/expiry/restore replica의 worker/command/outbox 실행 금지. backup은 durable state와 참조 파일을 포함, 임시/비승인 body를 포함하지 않음. snapshot 이후 요청/재실행 위험과 Restore Epoch 미구현 유지. 파일/DB 로그에 원문 금지.
- **STT Port v1**: 승인된 audio version/digest, 언어 hint, codec/duration/budget, cancellation → UTF-8 transcript + segment(start_ms,end_ms,text, optional confidence/speaker unknown), processor/model/version, source linkage. 품질/화자 정확성/실시간 지원 주장 금지. 원본 유지 또는 전사 검토 뒤 폐기 선택(원본 미보존의 근거 한계/백업 잔존 표시; purge 완료로 표기 금지). 보존 상태는 verified original과 report-only를 구분. local deterministic fixture 먼저, 실제 local STT는 플랫폼/모델/라이선스/자원 사전 확인, 모델 설치는 명시 승인. 외부 STT/LLM은 기존 승인/비용 정책 사용, BYOK/구독 호출 가능성은 실증 후 선택적 지원, 외부 전송 기본 off. 사전에 총량/시간/최대 비용/모델과 대상 확인; 미확인 가격은 실행 중단. 추가 API 과금 기본 금지. 재처리는 명시 새 파생 version, 기존 transcript/history 보존.
- Extraction/consolidation: P2 port, validator, proposal expected revision, immutable source refs, P2 approval, current evidence. 등록과 추출/검토는 별 단계, 자동 생성은 검토 가능한 후보까지만. 오류·상충·근거 부족·철회는 자동 승인 대신 보류. Drift는 반복 predicate/type/schema mismatch 및 conflicting/cohort 변화의 결정론적 진단과 제안(새 Concept/Schema 자동 활성화 금지). 자연어 질문은 사용자가 문의한 허용 scope 내 승인 지식/근거 조회와 abstain, optional 모델 어댑터를 승인한 경우에만 자연어 응답; 생성 답변이 근거/명령이 아님. P4 mandatory context 및 권한 재확인, 악성 문서 지시 격리. 기본 deterministic 조회/검색 및 합성 Q&A로 검증하고 RAG/품질 연구 P8.

## 6. 구현 순서와 독립 Gate

| ID | 범위 | 독립 검수 핵심 |
|---|---|---|
| P6-01 | 기준 코드·계약 대조, Collector/Envelope/Import Plan/Job/retention/adapter status strict schemas와 합성 계약 테스트. 기존 Event/Artifact/Command/migration/권한/Legacy/Package/LLM 경계 충돌 검토, ADR 작성 | C01–C10 아래. 실행 writer/API/공개 capabilities/DB migration 아직 열지 않음 |
| P6-02 | [승인/스테이징/파일 검사, bounded text/file ingest + Event/Artifact 원자적 저장, prepare/apply/receipt](phase6-p6-02-design.md) | scope/actor/digest/비밀/경로 이탈/replay/rollback/crash, stale plan, 기존 P5 회귀 |
| P6-03 | 내구성 ingestion Job/worker/queue, checkpoint/incremental/retry/monitoring 및 복구/철회 | 동시 claim, worker fence, crash 각 경계, cursor 누락·부분 성공, restart/restore 차단, migration/backup v11→신규 필요 시 |
| P6-04 | Portable Agent Import v1 + 텍스트/MD/export adapter, provider matrix, 미리보기/분기/role/원본/정제 | 잘못된 export schema·동일 ID 변조·중복 반복·주입·권한·부분 실패. 제품별 fixture/지원 증거, 상태/권한 자동 이전 없음 |
| P6-05 | 오디오 파일 / foreground 앱 직접 녹음 UI 및 staging, 보존 동의 / STT port+deterministic adapter | synthetic WAV, 명시 녹음/정지/취소, 권한 거절/interruption, 보존/원본 경계, browser fixture 실제 UI. native 미입증 분리 |
| P6-06 | 실제 local STT 선택 실험 및 opt-in batch 처리, 파생 증거/정정/재처리 | 실제 동의된 합성 음성, 원본/segment 및 모델 버전, 결과 확인/실패/비용, 품질 과대표시 금지. 외부 비용 미승인 경로 차단. 로컬 실증 불가 시 blocker/대체 계획 별도 판정 |
| P6-07 | 외부 Agent 명시 제출 및 승인 수집원 incremental 경로, generic observation adapter | UI 없이 local runtime의 명시 submit(권한/한도), scope/revoke/duplicate, synthetic Computer Use 결과, 직접 제품 자동 hook 미입증 |
| P6-08 | 자동 후보 pipeline 및 consolidation/충돌/Concept drift 진단, 사용자 review, 자연어 질문 | 정본 자동 변경 없음, 원본/source inactive/권한 변경, proposal CAS, 불명확 abstain, read-only 질의, 선택 모델 비용 경계 |
| P6-09 | 통합 Collection Center UX, 관찰/진행/실패/재개, 원본/파생/후보 연결, 지원 매트릭스 및 실제 사용 예 | desktop/mobile, stale response, 권한 격리, 파일/텍스트/audio/import 다수 입력 → 기존 Review 및 Context, 운영자 복구 가이드 |
| P6-10 | Phase 6 Exit, 통합/독립 검수, 문서/블로그용 정제 근거 | H6-01~H6-12, 정확 SHA CI, 명시 지원/미지원, 별도 P7 승인 |

단위별 상세 설계가 계약 변경/실제 provider 검증/새 migration을 필요로 하면 구현 전에 reviewer가 별도 확정한다. 실제 공개 실행 API는 P6-02 이후 해당 gate가 승인할 때만 활성화한다.

### P6-01 구체 수용 기준 C01–C10
1. C01 정확 기준 SHA에서 실제 Event/Artifact/SourceRef/CommandService, managed file publisher, scope/grant/identity, P2 extraction/LLM policy, P1 legacy/package/backup/restore, P5 contracts/UI/worker 코드를 목록/심볼 단위 대조. 코드 충돌과 재사용/추가 경계 명시.
2. C02 strict versioned Collector/Import envelope, portable memory item schema, normalized input & plan/approval/job/result 오류·한도·unknown fields 거절. source timestamp/role/authenticated actor 분리, Task scope mapping은 별도 권한. 기존 1.0/1.1/1.2 wire contract 비변경.
3. C03 scope/authority matrix (USER read/approve/cancel/retention, Agent narrow submit, worker delegated approved run; 현재 identity/generation/current Grant), no presence leakage, staging token, no arbitrary path/secret. 미지원 path fail closed.
4. C04 deterministic canonical hash, stable IDs/digest/Scope 충돌, plan tamper, replay/receipt, policy/data change/withdraw; no writes in preview. Races/crash cases의 명시 검수 계획.
5. C05 durable queue state graph/partial/cursor/retry/restart/cancel/worker fence; 실제 storage/migration 필요 여부와 schema/version 결정안, 기존 v1–11 checkums 변경 금지. 기존 backup/restore/role marker 영향, orphan/temporary retention 및 reject logs. DB migration은 이 단계에 적용하지 않는다.
6. C06 audio original/derived transcript/locator 계약, ms range 미검증 지원 금지, consent/review/retention/no hidden recording; STT deterministic mock, 비용/네트워크 정책 및 실제 adapter 평가 방식.
7. C07 mandatory manual portable JSON/UTF-8/text Markdown; product-specific candidates format/version/support fixture와 unsupported fallback; imported role, summary, rule, task state non-authoritative; injection/branch/order/missing attachment.
8. C08 P2/P4/P5 lifecycle 연결, confidence/verification/current evidence, conflict/drift/questions read-only, no automatic verified, approval/grant/Task update 금지. payload/secret redaction and scope filtered responses.
9. C09 합성 계약/negative/property tests, locked Ruff/Pyright/Python versions/architecture CI 및 조건부 legacy policy 기록. 기존 공개 경로/DB/worker/CLI integration은 미활성, P5 regression. 테스트 가능한 최소 contracts만 구현; 새로운 provider 호출/설치/녹음/파일 수집 없음.
10. C10 ADR, path list, concrete fixture matrix, exact SHA dev result, limitations 및 다음 P6-02 상세 검수 조건. CURRENT reviewer-owned, 독립 PASS 전 작업 확장 금지.

### Exit H6-01~H6-12
H6-01 multiple input and source matrix; H6-02 consent & review-before-durable; H6-03 auth/Scope/revoke and no leak; H6-04 duplicate/conflict/replay; H6-05 job restart/concurrency/partial/cursor; H6-06 original+derived provenance/digest/transcript/retention; H6-07 real foreground capture and supported STT proof vs synthetic (mark unavailable honestly); H6-08 portable Agent memory import with actual supported format fixtures/no automatic state import; H6-09 proposal/review/retirement/context/drift/question boundaries; H6-10 staging/backup/restore/outbox and crash, v1–11 preserved; H6-11 desktop/mobile, existing Agent 1.2 and P1–5 locked suite & exact SHA CI; H6-12 same actual localhost scenario: synthetic recorded audio + text + previous Agent memory import → chosen scope → review → approved knowledge/current Context and existing handoff read, user approval boundary. Real products/actual audio not implied by mock. Missing mandatory real capture/STT proof blocks corresponding claim/gate until re-scope explicitly approved. No P7/P8 feature creep.

## 7. CI 정책 (Phase 6 설계 결정 제안)

P5 exit는 양 workflow 성공으로 확정했으며 소급 완화하지 않는다. P6에서는 Python v2 matrix + Architecture 필수. Legacy Node/Flutter 및 shared build/config/lock/interfaces 영향을 검토해 해당 job 필수; 영향 없음이 정확 diff와 검수 문서로 확인되면 단계 gate에서 legacy failure/cancel만으로 Python v2 진행 차단하지 않도록 조건부 정책을 별도 승인/기록한다. 기존 GitHub workflow/branch protection 변경은 이 작업에 포함하지 않는다. 실제 관련 실패는 waiver 불가. 최종 main 배포 전 모든 필수 legacy 및 Python/Architecture CI 성공. 취소·skip·미실행을 성공으로 기록하지 않는다. CI 정책 적용 변경은 reviewer 승인 후 P6-01에서 SOP/근거 고정, release requirements 유지.
