# ADR-0010 — 동일 출처 Architecture Explorer

상태: 채택 (Phase 1 MVP, 2026-11-30).

ADR-0004의 Flutter 우선 방향을 검토했다. 기존 Flutter 앱은 WorklogApi와 Node supervisor, 레거시 웹 로그인 계약을 사용한다. 기존 API 주소를 v2로 바꾸는 방식으로 두 계약을 연결할 수 없다. Flutter SDK 소스의 CI 고정 버전 3.47.9는 받았으나 엔진의 Dart SDK를 받는 `storage.googleapis.com` 연결이 실행 환경에서 403으로 거절됐다.

이번 읽기 전용 MVP는 표준 HTML/CSS/ES module을 Python v2의 `/architecture/`에서 제공한다. 이 배치로 Desktop, Tablet, Mobile 브라우저의 실제 화면을 검증하고, 동일 출처 호출로 v2 인증과 loopback을 유지한다. 기존 Flutter 제품 경로·데이터·릴리스 설정은 보존한다. 추후 Flutter에서 Explorer를 연결할 때도 명시적으로 같은 운영자 로컬 주소를 사용하고 WorklogApi와 레거시 자격을 재사용하지 않는다. 전체 UI 기술 결정은 ADR-0004의 방향에 따른다.

Architecture v1 모델은 안정적인 노드 ID·부모 관계·설명과 모드별 의미를 정의한다. L0–L3는 선택된 뷰의 정보 수준을 변경한다. 물리 확대는 다이어그램 배율 상태로 별도 관리한다. 링크는 모드·선택·그룹만 복원하며 자격이나 정본 Resource ID를 담지 않는다. 카드에는 실제 Registry를 인증 후 반영한다. 연결 없이 사용할 synthetic snapshot의 ID, Type, Schema 버전은 Python API 계약 테스트에서 비교한다.

Inspector는 실제 v2 Endpoint의 READ Grant를 적용받는다. 최초 탐색을 위해 명시적으로 허가된 Workspace와 Workspace 범위 READ를 갖춘 경우의 Project 목록만 제공한다. Project 또는 Task 전용 Grant에서는 이미 알고 있는 ID의 단건 조회를 사용한다. Task·Checkpoint·Handoff·Proposal 목록과 쓰기 관리 화면은 이후 관리 UI 범위다. Bearer는 브라우저 탭 메모리에서만 유지한다. 별도의 CORS 허용이나 Legacy Token 호환은 도입하지 않는다.

Manual Package v1은 Redaction 표시가 있는 Event 및 이를 직접 출처로 삼은 Artifact Version을 제외하고 `redaction_unsupported`로 표시한다. 이 최소 정책은 승인된 exporter가 표시를 잃은 원본을 보내는 것을 차단한다. unsigned 외부 Package의 미표기 원본 보호 상태를 독립적으로 인증할 수 없다. 다단계 redaction 정책과 수신 서명 검증은 후속 범위다.
