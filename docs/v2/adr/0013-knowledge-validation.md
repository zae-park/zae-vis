# ADR-0013 읽기 전용 지식 검증 및 충돌 판정

상태 **Accepted** · Phase 2 P2-03

## 검증 계약

`ValidationService.validate(actor, request, extraction, previous=None)`는 해당 요청의 `ExtractionResult`를 다시 평가한다. 결과의 fingerprint는 승인이나 인증을 증명하지 않는다. 기존 추출과 같은 함수로 계약·Scope·설정·방법·후보·출처 결합을 계산하고, 참조 전체가 요청의 SourceRef와 동일한지 확인한다. Type 및 Schema는 요청 allow list와 Registry를 대조한다. 잘못된 결과는 정본을 조회하기 전에 거절할 수 있다.

출처 확인에는 ADR-0011/0012의 관리 파일 로더를 재사용한다. 대상과 전체 명시적 provenance READ, 보호 상태, 현재 효력, 전체 digest와 선택한 locator의 관찰 해시를 검사한다. DB에 바이트나 후보를 기록하지 않는다. 권한을 잃은 다른 Scope와 근거 읽기 범위 밖의 Asset은 ID·Revision·개수를 결과에 포함하지 않는다. 포트는 현재 상태를 확인할 수 있는 경우에만 `SourceStatus`를 반환한다.

Reference Validity, Content Integrity, Evidence Support, User Review는 독립 결과다. 기존 수동 어댑터가 이해하는 명시적 사실 레코드를 같은 문법으로 읽고 해당 claim이 일치하는지 비교한다. 같은 정체성에 반대 값만 있으면 `mismatch`, 해당 주장이 없으면 `insufficient`, 모순된 레코드·모호한 입력·알 수 없는 단위·불명확한 정체성은 `unknown`이다. 파싱 가능한 사실은 최대 100개까지 평가하며 초과하면 보류한다. Valid Time은 claim과 별도의 제안 메타데이터다. 일치는 명시된 주장 자체에 한정하며 시간과 세계의 사실성, 사용자 검토와 승인을 증명하지 않는다. Confidence로 `verified`를 부여하지 않는다.

## 비교와 일관성

Fact Identity와 `compare_facts`, SQLite의 Valid Time fallback 선택을 재사용한다. Scope, subject, predicate, 정규화한 qualifiers가 정확히 같아야 같은 정체성으로 취급한다. 숫자 1과 1.0은 값 비교에서 같으며 Boolean true와 문자열 "1"은 각각 별개다. unit을 변환하거나 미지정 단위를 추정하지 않는다. 단위가 다르면 충돌을 확정하지 않고 검토한다. 조건이 다르거나 다른 시간 구간인 경우에도 병합하지 않는다. 이름이 같은 독립 실험은 명시적 run qualifier로 구분할 수 있다. 조건이 같은 반복 기록에서는 동일 실험이라고 단정하지 않으며 근거 추가 권고도 검토 대상으로 유지한다.

같은 주장·기간과 이미 관측한 참조는 중복, 새로운 참조는 근거 추가 후보로 구분한다. 시간 구간이 겹치며 값이 다르면 충돌이다. 겹치는 유효기간에 같은 값이라도 기간 자체가 다르면 기간 검토로 남긴다. 정본 비교와 배치 비교는 각각 Asset·Revision과 후보 fingerprint를 반환한다. 다른 Scope는 비교 규칙에서만 구분하며 정본 조회는 요청의 정확한 Scope로 제한한다. Task 내부의 참조는 읽기 계약을 적용하며 Task 전용 지식 작성 권고는 보류한다.

보고서는 정책 버전, 원본 상태, 단계별 상태와 사유, 비교 결과 및 권고 방향을 반환한다. 정본 관측은 한 읽기 스냅샷에서 읽으며 선택한 Revision, 현재 포인터, 유효기간, 출처 상태를 함께 기록한다. 과거 보고서를 전달하면 같은 후보의 **현재 보이는** 관측결과가 변경된 경우 `existing_changed`를 표시하고 검토하도록 권고한다. 과거 보고서에만 있는 ID를 반환하지 않는다. 반환 전 출처를 재확인하지만 보고서가 발급된 이후 변경은 가능하다. P2-04에서는 관측한 포인터와 현재 출처를 쓰기 시점에 다시 확인해야 한다.

Proposal 생성·승인, 자동 병합, 의미 유사도, 실제 LLM 판단, MCP·RAG 및 Concept Evolution 활성화는 후속 범위다.
