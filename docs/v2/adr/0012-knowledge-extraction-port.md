# ADR-0012 승인 전 지식 추출 포트

상태 **Accepted** · Phase 2 P2-02

## 입력과 결과

`ExtractionRequest` v1은 요청 ID, 명시적 Scope, Event 또는 Artifact Version 하나를 가리키는 기존 `SourceRef`, 허용 Type/Schema 쌍, 원본 바이트 및 결과 개수 제한을 받는다. 허용 목록은 순서와 무관하며 최대 32개다. 원본 제한 기본값은 256 KiB, 최대 1 MiB다. 결과 기본값은 32개, 상한은 100개다. `whole`이나 영 기반 반개구간 `bytes:<start>:<end>`로 원본의 일부를 선택한다. 전체 파일 제한은 부분 범위에도 적용한다.

포트는 검증한 바이트와 요청, 협력적 취소 체크포인트를 받는다. 결과에는 기존 `Candidate`와 원본 `SourceRef`, 불확실성, 선택적 `extraction_confidence`, 방법과 버전, 구조화된 실패 사유가 포함된다. 후보는 `asserted` 또는 `inferred`이며 승격에는 기존 사용자 검토를 사용한다. 점수는 근거 충분성이나 사실 확인을 의미하지 않는다. 요청 ID는 상관관계 추적용이다. 후보 fingerprint는 계약, Scope, 허용 쌍, 제한, 어댑터 방법·버전 및 정규화한 후보·출처를 해시한다. 결과는 fingerprint 순으로 정렬하고 동일 후보를 중복 제거한다. bytes 및 locator가 다른 증거는 독립적으로 추적한다.

`manual-facts` v1은 첫 줄이 `zaevis.manual-facts/v1`인 UTF-8 입력에서 각 비어 있지 않은 줄을 JSON 객체로 읽는다. `subject`, `predicate`, `value`만 받으며 값은 문자열·유한 숫자·Boolean이다. 출력은 `semantic.fact` Schema v2의 부분집합이다. 그 외 타입과 버전은 미지원으로 보고한다. 헤더가 없거나 근거가 없으면 빈 결과를 반환하며, 모호한 줄이나 중복 키, 불허 필드가 하나라도 있으면 전체 후보를 보류한다. 단위·qualifier 해석, 다른 Taxonomy 유형의 추론, 실제 Task 상태와 Artifact 등록은 이 어댑터의 범위 밖이다. 수동 레코드에는 confidence 점수를 부여하지 않는다.

## 권한과 일관성

`SQLiteExtractionSource`는 읽기 연결에서 Scope와 부모 관계, 요청 범위의 READ 및 원본과 명시적 provenance의 소유 범위 READ를 점검한다. ADR-0011의 현재 효력과 Event 보호 표시를 검사한다. 계보 탐색은 256개 대상까지 허용한다. 경계 내의 content-addressed 파일만 열고 전체 digest와 선택 범위의 observed hash를 각각 확인한다. 외부 URL 및 opaque ref를 열거나 내려받지 않는다.

파일 확인 후 어댑터 호출 직전, 그리고 반환 직전마다 별도의 읽기 트랜잭션에서 권한과 현재 효력을 다시 확인한다. 추출 실행과 정규화 동안 SQLite 트랜잭션을 유지하지 않는다. 취소는 시작 전, 호출 전후, 수동 레코드 사이에서 확인한다. 협력하지 않는 어댑터를 선점하거나 이미 읽은 바이트를 소급 회수하는 기능은 제공하지 않는다. 최종 확인과 이후 쓰기 사이에 상태가 바뀔 수 있으므로 기존 Proposal 제출과 승인에 적용되는 재검증이 계속 필요하다.

어댑터는 신뢰된 앱 코드이며 DB·승인·네트워크 기능을 주입받지 않는다. Python 프로세스는 임의의 악성 플러그인을 실행하기 위한 격리 환경이 아니다. 원본의 권한 주장과 명령은 데이터로 취급한다. 반환 시 SourceRef 전체가 검증된 입력과 일치해야 하며, 허용 목록과 기존 Registry 스키마를 확인한다. 이는 출처와 형식 확인으로 한정한다. 근거의 의미상 충분성, 충돌, lifecycle과 실제 LLM 평가는 후속 단계다. 추출에는 정본이나 Command 이력 쓰기가 없다.
