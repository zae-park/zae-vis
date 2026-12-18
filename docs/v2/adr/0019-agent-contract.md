# ADR-0019 공통 에이전트 요청 v1.0

채택 · P3-01. [기획서](../phase3-design.md)와 [기존 HTTP 계약](../interface-contract.md)을 잇는다. 하나의 엄격한 JSON 요청 모델에서 스키마와 연산 목록을 생성한다. 어댑터마다 별도의 권한·검증 규칙을 복제하지 않는다.

## 전송 독립 계약

앱 릴리스, HTTP /v2, MCP 프로토콜, 사실 Schema 버전과 독립적인 문자열 version을 매 요청에 요구한다. 협상은 서버가 선호하는 정확한 공통 버전을 선택한다. 현재 "1.0"만 지원하며 다른 버전으로 추측하거나 자동 변환하지 않는다. 기존 필드의 의미, 타입, 기본값, 필수 필드가 바뀌면 새 major를 쓴다. 선택 연산 추가도 새 minor로 발행하고 두 버전을 명시적으로 구분한다.

UTF-8 JSON 객체 하나, 최대 65536바이트. 중복 키, 비유한 수, 미지원 연산, 추가 필드 및 암묵적 형 변환은 거부한다. 구조 오류는 INVALID_REQUEST, 지원 목록에 없는 문자열 버전은 UNSUPPORTED_VERSION이다. 원문은 오류 메시지에 포함하지 않는다. 입력 한도와 중복 키 검사는 JSON Schema 적용 전에 수행한다. 공통 필드는 version, operation, workspace_id와 선택 project_id다. UUID를 사용한다. actor·Grant·토큰은 요청 필드가 아니다.

| operation | 입력과 의미 | 후속 연결 |
|---|---|---|
| get_capabilities | 해당 범위의 지원 기능 조회 | P3-08에서 서버·클라이언트·권한 구분 |
| list_knowledge | after 선택, limit 기본 25, 1–100 | 현재 범위 메타데이터 페이지 |
| get_knowledge | asset_id, 양의 revision 선택 | 생략 시 현재 유효 값, 지정 시 해당 이력 |
| get_task | project_id와 task_id 필수, 양의 revision 선택 | 직접 상태 조회 |
| propose_knowledge | request_key, proposal_id, fact, source | semantic.fact v2 CREATE 제안만 허용 |
| get_receipt | request_key | 같은 주체와 범위의 knowledge.submit 영수증만 조회 |

request_key는 기존 명령 형식의 1–128자 불투명 키다. source는 전체 원본의 소문자 SHA-256 observed_hash와 event_id 또는 artifact_version_id 하나다. fact는 subject, predicate, value만 허용한다. 비어 있지 않은 문자열은 최대 4096자다. 숫자는 유한하고 정수는 클라이언트 간 안전한 범위로 제한한다. 제안은 ASSERTED 상태로만 변환한다. 정정·보관·승인·실행·임의 쓰기는 제외한다. 관리 사실 배치에는 [기존 수동 검토](0014-knowledge-lifecycle.md)가 적용된다.

```json
{"version":"1.0","operation":"get_knowledge","workspace_id":"10000000-0000-4000-8000-000000000001","asset_id":"20000000-0000-4000-8000-000000000002","revision":1}
```

backend에서 `uv run --locked python -m zaevis.interfaces.agent_contract`로 요청 JSON Schema를 출력한다. 계약은 지원 예정 연산의 문법만 기술한다. 인증·권한은 [ADR-0020](0020-agent-identity.md)과 [ADR-0021](0021-agent-grants.md), 결과·오류·재시도는 P3-04, 실제 연결은 P3-05 이후에 적용한다. 계약을 파싱해도 데이터를 조회하거나 제출하지 않는다.

## v1.0 입력 경계 확정

- 최초 UTF-8 바이트에서 숫자 토큰을 검사한다. 모든 표기에 절댓값 9007199254740991 이하를 적용한다. 소수·지수 표기는 원문 Decimal 값이 binary64 변환 후 Python str의 최단 왕복 십진 값과 같아야 한다. 0.100은 허용하고 0.10000000000000001, 1e-400과 범위 초과는 거부한다. 이 규칙은 이진수의 수학적 완전 표현을 요구하지 않는다. 스키마만으로 원문 정밀도나 중복 키를 검사할 수 없으므로 어댑터는 첫 디코딩 전에 검사를 보장해야 한다.
- fact.value에서 정수인 수는 제안 생성 전에 정수로 통일한다. 1.0과 1e0은 1, -0.0은 0이다. Boolean과 문자열은 별개다. revision과 limit에는 계속 정수 토큰을 요구한다. HTTP와 해시를 공유하려면 HTTP에도 정규화된 값을 넣는다. 기존 HTTP의 비정규 표기, 저장된 영수증 및 공통 해시 규칙은 변경하지 않는다.
- 모든 UUID는 ASCII 16진수 8-4-4-4-12자리만 받는다. 대소문자를 허용하고 소문자로 출력한다. format 검사 없이도 pattern과 길이로 별칭 및 마지막 개행을 거부한다.
- negotiate의 내부 호출 입력은 문자열 튜플이다. 다른 컨테이너나 비문자열 원소는 INVALID_REQUEST, 빈 튜플과 공통 버전 부재는 UNSUPPORTED_VERSION이다.
