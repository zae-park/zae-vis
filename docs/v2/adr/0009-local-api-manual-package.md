# ADR-0009 — 로컬 HTTP와 선택적 Manual Package

상태: 채택 (Phase 1, 2026-11-30).

## 로컬 HTTP와 권한

FastAPI의 `/v2`와 OpenAPI 계약을 사용한다. 런타임은 기본적으로 `127.0.0.1`에 바인딩하고 proxy header를 신뢰하지 않는다. 정본 요청은 loopback 연결, 허용 Host, bearer 인증과 현재 Scope Grant를 거친다. 보호된 전송이나 인터넷 공개를 지원하지 않는다.

로컬 운영자가 소유하는 설정 파일에서 token SHA-256으로 Principal과 Workspace를 해석한다. 이 파일에 등록된 Principal의 유형과 Grant를 사용하고 매 요청에서 현재 설정을 읽는다. 권한이 없으면 기본 거절한다. 기본 ASGI 앱에는 운영 Principal이 주입되지 않으며 기본 자격 증명이 없다. 테스트는 합성 설정 파일을 사용한다. 운영 환경에서는 충분한 엔트로피의 로컬 token을 사용한다. DB Grant 관리, 개인별 장기 세션과 외부 인증은 후속 범위다.

API 쓰기는 공통 `CommandService`를 호출한다. 읽기 서비스는 읽기 전용 SQLite 연결의 현재 권한으로 Scope와 실제 부모를 검증한다. 범위 밖 참조와 읽을 수 없는 출처는 부재와 같은 오류로 은닉한다. 원본 payload/storage reference를 기본 조회에서 반환하지 않는다. `managed:sha256:`는 운영 데이터 경로에서 링크 없이 파일을 열어 digest를 검증한다. 다른 참조는 외부 또는 opaque 메타데이터이며 다운로드하지 않는다. 검증·권한·SQLite 실패 응답에는 stack이나 원문이 없다.

## 운영 디렉터리

로컬 운영자가 백업과 격리 복구 경로를 제외한 비어 있는 디렉터리에 `initialize`를 명시 실행한다. 기존 v7 원본을 사용할 때는 별도 `adopt-v7` 명령으로 ledger 검증과 운영 등록을 명시적으로 수행한다. 운영 등록은 SQLite의 `application_id`와 디렉터리의 `runtime.json`을 결합하며, 레코드와 v1–v7 원장을 수정하지 않는다. 이미 등록된 DB의 복제는 새로 채택하지 않는다. 등록 완료 표시가 없다면 실행을 거절한다.

Backup/Restore는 DB를 목적지에 이동하기 전에 별도 snapshot role을 기록한다. 등록되지 않은 DB, 완료·불완전 snapshot, 격리 복구본, 등록 불일치 디렉터리는 실행할 수 없다. 이 검사는 신뢰 가능한 로컬 운영 설정의 실수를 방지한다. 실제 복구 전환, 이전 운영 DB 교체, Restore Epoch 및 세션 무효화는 범위 밖이다.

## Manual Package v1

로컬 운영자 CLI는 USER의 READ를 확인한 뒤 명시적으로 선택된 단일 Workspace 또는 Project의 관리 Event와 Artifact Version을 export한다. Artifact provenance의 모든 원본 READ를 확인하고, 같은 선택에 포함된 Event로만 관계를 재표현한다. 관계를 해석할 수 없는 Artifact Version과 외부 파일은 제외 사유를 기록한다. 본문의 자동 마스킹은 제공하지 않으므로 export 대상 파일은 운영자가 직접 검토한다. 데이터베이스 백업, Grant, receipt, lease/fence, handoff, outbox 또는 운영 파일 경로는 package에 포함하지 않는다.

Manifest v1은 unsigned이며 생성 Actor와 source scope는 역사적 정보다. 수신은 엄격한 schema, 버전, 경로, file digest, Event provenance의 닫힌 참조 집합을 검증한다. Dry Run은 목적 Scope를 선택하고 중복·충돌 및 Plan Hash를 반환한다. 명시적 승인과 수신 USER의 `IMPORT_PACKAGE`·READ 권한을 요구한다. 원본 Actor 또는 승인 주장을 현재 권한으로 복원하지 않는다.

실제 적용에서 파일을 먼저 content-addressed 저장소에 검증·공개한다. Package별 하나의 명령 트랜잭션으로 대상 Scope의 원본 Event, Artifact/Version 및 관계를 만들고, 역사적 manifest를 관리 파일과 import Event로 보존한다. 같은 Package ID에 다른 내용은 충돌한다. 같은 요청의 Receipt를 복구할 수 있으며, 다른 키의 같은 package도 중복 데이터를 만들지 않는다. Knowledge/Proposal/Task/Checkpoint/Handoff의 round-trip, 외부 원본 복사, 서명 검증과 병합은 후속 범위다.
