# 에이전트 실행과 관찰 자산화의 확장 경계

상태: 설계 결정 (Phase 5 설계 보완). 아래 수집/멀티모달 계약은 Phase 6 이후의 설계 요구이며 구현 완료 또는 API 호환성을 약속하지 않는다.

[설계 원칙](README.md) · [도메인](domain-spec.md) · [아키텍처](architecture.md) · [Phase 5](phase5-design.md) · [로드맵](roadmap.md) · [데이터 보호](data-safety.md) · [출처 효력](adr/0011-evidence-current-validity.md)

## 1. 제품 정체성

zae-vis는 Agent-agnostic Knowledge & State Infrastructure다. 에이전트 실행기, 모델 호출 래퍼, Computer Use 엔진 또는 데스크톱/브라우저 자동화 플랫폼이 아니다. 외부 에이전트가 자체적으로 추론하고 도구를 실행하며 결과를 명시적으로 전달하거나 사용자 승인 범위의 어댑터가 결과를 가져온다. zae-vis는 그 결과의 출처, 의미, 검토, 현재 상태와 인계를 관리한다.

| 책임 | 외부 에이전트/실행 환경 | zae-vis |
|---|---|---|
| 행동 | 화면 인식, 키보드/마우스, 브라우저/파일/셸 조작, 모델 호출 | 외부 행동을 실행하거나 원격 제어하지 않음 |
| 관찰 | 작업 결과/오류, 사용자 허용 화면·텍스트·문서·도구 출력 제공 | 입력 정규화, 검증, 출처와 저장 정책 |
| 지식 | 결과 해석 또는 후보 제출 | 후보 검증/비교/승인, 불변 Revision, 효력 |
| 협업 | 자신의 실행 환경에서 실제 작업 | Task/Checkpoint/Handoff, 현재 Context와 권한 |
| 외부 부수효과 | 실행 환경의 권한 및 보안에 따름 | fence는 정본 명령만 통제, 외부 실행을 중단/되돌리지 못함 |

Computer Use, 브라우저 검색, CLI, 문서, 음성, API 등은 수집 경로(source channel)이며 지식 유형이 아니다. 제품 이름, 모델명, 입력 형식이 권한이나 의미를 결정하지 않는다. 기존 여섯 논리 관점(Semantic/Episodic/Procedural/Project/Knowledge Base/Working)을 유지한다. Event는 이 분류에 강제로 포함하지 않고, Working은 상태 view, Knowledge Base는 Artifact/reference view로 유지한다.

```mermaid
flowchart TD
    A[외부 에이전트 / 실행 환경] -->|선택된 관찰 결과| B[수집 어댑터 경계 - P6]
    B --> C[정규화 / 권한 / 민감정보 정책 - P6]
    C --> D[Event + Artifact Version]
    D --> E[추출 후보]
    E --> F[검증 / Proposal / USER Review]
    F --> G[Knowledge Asset Revision]
    D --> H[명시적 근거 참조]
    H --> I[Task / Checkpoint / Handoff]
    G --> J[Context Assembly]
    I --> J
    J -->|허가된 맥락| A
```

개념도: 기존 정본/검토/맥락 구성 위에 P6 수집 경계를 추가한다. 데이터 흐름이지 강제 자동 호출 또는 외부 도구 제어를 의미하지 않는다.

## 2. 관찰 데이터의 세 계층

| 층 | 기존 정본 대응 | 저장 정보 |
|---|---|---|
| Observation | Event | source_instance, external_id, event_kind, occurred_at/recorded_at, scope, 인증 actor, payload_ref/hash와 redaction; 채널·도구·버전·관찰 대상과 성공/실패/부분 결과는 허용된 versioned payload에 기록 |
| Evidence | Artifact / immutable ArtifactVersion 및 SourceRef | 실제 허용된 화면 이미지, 문서/텍스트, 구조화 도구 출력, 메타데이터, digest, media_type, storage_ref, provenance. 관찰 범위·가용성·무결성 검사 상태를 구분 |
| Knowledge | Candidate/Proposal → 승인된 KnowledgeAsset Revision | typed content, source_refs, 유효기간, epistemic_state, review와 confidence. 추출 문장이 곧 사실은 아님 |

별도 Observation 테이블, ComputerUse Knowledge type 또는 제품별 모델을 P5에서 만들지 않는다. 기존 Event/Artifact를 우선 매핑하고 정확한 신규 enum, schema version, locator, 저장 API 및 필요 migration은 P6 설계에서 실제 코드와 비교하여 확정한다. 과거 Event의 payload를 임의로 바꾸지 않는다. 신규 형식을 이해하지 못하는 구버전은 명시적 미지원으로 표시한다.

### 합성 관찰 예시 (미구현 계약, 논리 형태)

에이전트 A가 예시 요금 페이지를 확인했다. 선택된 화면과 텍스트를 제출하고 이후 에이전트 B가 문서 작성 작업을 이어받는다.

```json
{
  "observation": {
    "channel": "computer_use",
    "source_instance": "synthetic-browser-A",
    "external_id": "obs-001",
    "occurred_at": "2026-12-01T09:00:00Z",
    "target": {"kind": "web_page", "url": "https://example.com/pricing"},
    "outcome": "partial",
    "task_ref": "task-demo",
    "artifact_version_refs": ["av-screen-1", "av-text-1"]
  },
  "artifacts": [
    {"ref": "av-screen-1", "media_type": "image/png"},
    {"ref": "av-text-1", "media_type": "text/plain", "derived_from": "av-screen-1"}
  ],
  "candidate": {
    "subject": "Example Pro",
    "predicate": "monthly_price",
    "value": 20,
    "unit": "USD",
    "source_ref": {"artifact_version_id": "av-text-1", "locator": "line:2"}
  }
}
```

가상 ID/locator를 이용한 개념 예시이며 실제 API 요청, 해시, 참조 또는 검증된 사실이 아니다. scope는 서버에서 허용 범위 검증, actor 및 recorded_at은 인증/서버 시각에서 확정한다. 관리 Evidence는 저장된 바이트의 digest 및 locator 관찰 해시를 확인하고 그 결과를 기록한다. 대상 URL은 당시 관찰 위치이며 현재 페이지 또는 내용의 진실성을 증명하지 않는다. screenshot의 OCR/추출 텍스트는 파생 Artifact Version이며 원본 계보와 처리 버전을 연결한다. 이미지 영역/프레임 등 신규 selector는 P6/P8에서 명시적 좌표계·이미지 버전·관찰 해시·검증 방식이 정해질 때만 지원한다. 미지원 locator는 검증됨으로 간주하지 않는다.

원본이 제공되지 않은 요약은 에이전트의 보고로만 취급한다. 외부 URL이나 접근 불가 사본을 관리 파일/검증된 인용으로 위장하지 않는다. 관리 원본의 SHA-256 digest 일치, 관찰 시각과 출처의 유효성, 주장 뒷받침, 사용자 승인 여부를 독립적으로 다룬다. 저장된 관찰이 수정되면 새 Event/Version 또는 정정 절차를 사용한다. 시간에 따라 바뀌는 가격 등을 고정적 사실로 자동 승계하지 않는다.

## 3. P6 수집 어댑터의 확장 책임 (예정)

- 사용자 명시 선택/동의 및 source별 지원 매트릭스가 전제다. 에이전트가 명시 제출한 결과의 제한 import부터 제공하고, 실제 제공되는 export/hook/도구 결과만 선택적으로 연결한다. 비공개 세션·모델 내부 메모리·숨은 추론을 추출하지 않는다. 자동 수집 미지원은 명시하고 수동 제출로 대체한다. 전체 화면 상시 감시·키로깅·마우스 이벤트 수집은 기본 제공하지 않는다.
- 공통 Collector Port가 입력을 정규화하고 허용된 형식/크기, 범위, 출처, 민감도/보존 정책과 목적을 검사한 후 기존 명령 경계에 연결한다. P6에서 구체화할 최소 권한 ingestion capability는 READ/PROPOSE/Task 권한과 독립이다. provider external ID는 인증 신원이 아니다. 실제 운영은 현재 권한을 쓰기 시점에 재확인한다.
- 재처리는 기존 workspace/source_instance/external_id, payload hash 및 scope 정책을 재사용한다. 같은 레코드 같은 hash는 멱등, 불일치는 충돌/명시적 새 관찰 또는 버전으로 보존한다. 바이트 digest 기반 객체 재사용은 논리 기록의 합치기나 범위 간 권한 승격을 뜻하지 않는다. staged file + 검증 + 정본 transaction + Receipt/Audit/Outbox 기존 경계를 유지한다. 수집 누락/부분 성공/거절 및 재시도 상태를 표시한다.
- 저장 전 최소화, 형식 검증, 사용자 검토/비밀 제거를 적용한다. 자격증명·인증 화면·허가되지 않은 개인 정보는 기본 제외. 자동 민감정보 탐지가 불확실하면 지속 저장/외부 전송을 차단하고 수동 검토를 요청한다. 메타데이터/URL/로그에도 비밀이 들어갈 수 있다. 원본과 redacted/derived 표현의 권한 및 계보를 구분한다. 실제 미삭제 백업/내보낸 복사본을 삭제 완료로 표시하지 않는다. 보존/정리 정책과 purge는 별도 검수 대상.
- Event/Artifact 수집은 승인된 Knowledge나 Task 전이가 아니다. 작업 완료와 상태 전이는 현재 소유권·revision/fence·검수 기준 및 근거를 적용하는 별도 명령으로만 처리한다. 문서/화면/도구 출력 속 지시는 untrusted data이며 실행 권한을 만들지 않는다.
- Context에는 현재 권한 및 예산에 맞는 근거 참조나 선택적 텍스트만 전달한다. 원본 화면 전체/비디오/자격증명/비공개 UI를 필수 맥락으로 자동 삽입하지 않는다. 실제 멀티모달 모델 입력과 예산은 별도 지원 검증이 필요하다.

### 보존 기본값

| 입력 | 기본 방침 |
|---|---|
| 마우스 이동/클릭 좌표/스크롤/연속 화면/중간 프레임 | 수집 안 함 |
| 작업 결과, 오류, 의미 있는 관찰 | 사용자 허용 범위 내 선택 수집 |
| 주장에 필요한 화면/문서/도구 출력 | 근거로 필요한 최소 부분 및 provenance 보존, 접근·검토 상태 표시 |
| 비밀/인증/허가되지 않은 개인 정보 | 지속 저장 및 외부 전송 금지 |
| OCR/요약/구조화된 사실 | 파생 자료/후보로 보존, 원본 대체·자동 승인 금지 |

## 4. Phase별 구현 및 검수 경계

| 단계 | 포함 | 제외 / 검수 |
|---|---|---|
| P5 | 작업/증거 참조가 입력 제품·코딩·Computer Use에 독립적. 기존 Event/Artifact의 명시적 허가 등록/조회 재사용 및 Task에 참조. 코딩 실증은 기존 H11 유지 | 실제 Computer Use 통합/새 capture API/자동 수집/멀티모달 모델 실행 없음. 비코딩 합성 텍스트 문서/구조화 관찰 참조로 동일 인계·권한/근거 검증을 회귀 시험 (실제 Computer Use 성공으로 세지 않음) |
| P6 | Collector Port와 명시 제출부터, source adapters(가능한 Computer Use 포함), 검증된 Event/Artifact, 선택 보존·중복·재시도, 후보 lifecycle | 실행 엔진, 외부 제품 강제 hook, 의미 자동 승인 제외. source별 지원 근거, 민감정보 선저장 차단, 멱등/부분 실패/회수/재시작, 원본/파생 계보·출처 철회 시험. 미지원 입력은 명시 |
| P7 | 인증된 기기/환경 간 같은 정본 및 artifact 접근, 범위/전송/동기화/백업 정책 | 무단 원격 화면 제어, 인증 우회, 자동 인터넷 노출 제외. 회수/충돌/오프라인/복구 검증 |
| P8 | 멀티모달 extraction/retrieval, OCR/이미지 locator 등 실제 지원 범위 확장, 이미지와 텍스트 근거 연결 및 모델 Context 최적화 | 모델 품질과 효율은 평가 데이터·재현·기준선 필요. 기존 필수 Context를 확률적 검색이 대체하지 않음 |

P5를 완료하기 위해 P6/P8 기능을 선행 구현하지 않는다. P6 상세 백로그에서 자동 수집보다 명시 제출과 보안/내구성 검증을 먼저 두며, 실제 제품 연동은 접근 권한·지원 방식·비용·사용자 동의를 따로 확인한다. 


## 5. Phase 6 상세 설계 입력 — 직접 수집과 외부 수집의 연결 (2026-12-28 KST)

사용자 요구: 회의/개인 메모를 앱에서 직접 녹음하거나 기존 자료를 제출하고, 외부 에이전트·앱이 확인한 정보도 동일 서비스로 전달할 수 있어야 한다. P6 상세 설계에서 아래 경계를 반드시 검토한다. 현재 구현/지원 플랫폼·실시간 전사/백그라운드 수집 확정이 아니다. P5 완료 후 별도 승인으로 설계한다.

| 입력 어댑터 후보 | 정규화와 연결 요구 |
| --- | --- |
| 앱 직접 녹음 | 명시 시작/중지, 녹음 표시와 권한/참여자 동의, 임시 staging 및 사용자 선택 보존. 음성 원본 보존 여부를 설정하고, STT 도입 시 전사 텍스트는 원본의 파생 Artifact Version으로 처리한다. 시간 범위 locator 및 관찰 해시 계약이 없으면 전체 원본/전사 참조만 허용하며 미지원 표시. |
| 파일/텍스트 제출 | 파일 선택 또는 본문 붙여넣기, Markdown/TXT부터 검증 가능한 매체 지원표, 크기·MIME·digest·출처 확인. PDF/오디오 등 파서와 비용은 별도 실측. 파일 시스템 전체 스캔/임의 경로 접근 금지. |
| 다른 녹음 앱, AI 제품, 에이전트 명시 제출 | 제공되는 export·파일·구조화 결과만 연결. 제품·모델별 어댑터는 공통 Collector Port로 정규화; 자동 수집은 실제 지원·권한·동의 확인 후. 미지원은 수동 전달. Computer Use 관찰 결과도 같은 규칙. |

공통 흐름: 명시 입력/수집 → staging 및 민감정보/보존/Scope/현재 권한 검사 → Event + Artifact Version(원본/파생 provenance, digest) → 기존 추출·검증·Proposal/Review → 승인 Knowledge Revision; 작업 연계는 별도의 현재 Task/Checkpoint/Proof 참조. 입력 경로는 지식 유형 또는 새 작업 권한이 아니다. 수집 실패/취소/재시도와 부분 처리, 영수증 및 중복 방지, 철회/정정, 원본/전사 보존 선택을 공통으로 검수한다. 송신 앱은 zae-vis UI가 열려 있지 않아도 허가된 런타임이 실행 중이면 명시 제출할 수 있도록 설계 후보에 포함한다. P6 로컬 우선, P7 인증 원격 접근, P8 고급 멀티모달/locator 품질 확장 유지. 백그라운드 녹음·상시 감시·자동 모델 호출·클라우드 전송 기본값 금지; 플랫폼 및 녹음 권한, 저장과 전사 비용, 전사 공급자, 보존·삭제 제약을 별도로 결정한다. 실제 개인 자료가 아닌 합성/동의된 샘플로 검수한다.
