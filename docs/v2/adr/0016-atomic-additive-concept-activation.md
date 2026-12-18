# ADR-0016 신규 사용자 유형의 원자적 활성화

상태 **Accepted for implementation** · P2-06

## 실행 범위

정책 v1은 새 Concept ID와 아직 활성화되지 않은 사용자 Schema 타입의 ADD만 실행한다. 한 타입에 한 버전을 지정하며 기존 타입, 내장 Schema, 권한·상태 정의는 건드리지 않는다. Concept 관계는 기존 활성 Concept 또는 같은 계획의 Concept만 참조할 수 있다. 기존 Knowledge의 변환, 의미 재할당, 재분류와 비호환 변경은 별도 정책이 필요하다.

서버는 실제 저장소에서 새 타입의 모든 Asset과 현재 Revision을 측정한다. 입력의 자유 서술과 영향 개수는 실행 지시로 사용하지 않는다. 대상이 하나라도 있거나 의미 매핑이 보류된 계획은 실행할 수 없다. 실행 가능한 계획은 변환할 Asset이 없다. 해시는 정책 버전, 실제 v2 스냅샷 해시, Scope, 예상 Registry revision, 결과 Registry와 측정한 대상·보류 사유를 포함한다. 기존 v2 결정 이후에도 새 실행 계획에 USER의 명시 승인이 있어야 한다.

## 승인과 적용

미리 보기, 계획 등록, 승인, 적용은 별도 호출이다. 현재 workspace READ와 PROPOSE가 계획 등록에 필요하다. 승인과 적용은 각각 현재 READ 및 USER의 APPROVE_EVOLUTION을 요구한다. 둘 다 계획·스냅샷·영향 및 현재 포인터를 다시 확인한다. 관리 증거 최대 8개, 파일당 최대 256 KiB의 전체 digest 및 선택 locator의 관찰 hash를 재검증한다. 외부·opaque·보호·철회 증거는 실행에 사용하지 못한다. 무결성 확인은 의미상 근거 평가와 별개다.

v11은 승인과 실행 이벤트를 append-only로 보존한다. 계획 등록의 planned는 재시작을 넘어 유지된다. 적용 시 짧은 트랜잭션에 running, validated, applied를 차례로 기록하며 Registry snapshot, 정확한 도입 Schema, 활성 포인터 CAS, Receipt·Audit·Outbox를 함께 커밋한다. 변환 대상이 없어 별도 장기 작업을 시작하지 않는다. 실패 시 시도 전체가 롤백되어 planned 상태와 이전 포인터가 유지된다. 같은 키는 커밋된 결과를 재조회하며, 변경된 계획은 새 미리 보기와 승인이 필요하다.

기존 Registry의 내장 Schema 해석을 유지한다. Knowledge 쓰기는 같은 트랜잭션에서 해당 workspace의 활성 사용자 Schema에만 접근한다. 내부 읽기는 staged/과거 Schema 조회와 활성 조회를 구분한다. HTTP taxonomy는 기존 내장 뷰를 제공한다. Outbox는 커밋된 활성화만 전파하며 이번 단계에는 파생 projection 소비자가 없다. 백업은 전체 Ledger를 보존하고 복구본은 격리된다. 이미 커밋된 활성화의 수정에는 새 승인 계획과 전진 수정이 필요하다.

## P2-06 검토 보완

활성 Registry의 멤버십은 현재 포인터가 가리키는 immutable snapshot에서 읽는다. 최초 Registry의 멤버십은 현재 USER·READ·APPROVE_EVOLUTION을 확인한 명시적 bootstrap의 결과다. v10 기준선도 동일한 이력으로 해석한다. 나중에 추가된 Schema에는 정확한 실행 승인과 활성화 레코드가 필요하다. 스테이징만으로는 사용할 수 없다. 기존 SQL이나 checksum을 변경하지 않았다.

실행 정책 v2는 실제 저장 provenance를 순회하며 root와 모든 연결의 locator 관찰 hash 및 관리 객체 digest를 확인한다. root 8개, 대상 64개, 참조 128개, 파일별 256 KiB와 중복 제거 후 총 1 MiB를 상한으로 둔다. 동일 digest의 바이트는 한 번만 읽고, 다른 locator가 붙은 참조는 각각 확인한다. 외부·opaque·보호·철회·미인가·손상·상한 초과 근거를 차단한다. 과거 v1 실행 계획은 새 정책으로 다시 준비하고 승인해야 한다. 관찰의 무결성은 의미상 근거 판정과 별개다.

실행 승인은 PENDING 또는 legacy APPROVED 제안에서 별도로 기록할 수 있다. 적용 전 legacy KEEP/DEFER는 실행을 차단한다. 적용된 실행은 독립 기록으로 보존한다. 조회 시 원래 제안 상태와 함께 실제 실행 승인, 이벤트, 유효 실행 상태를 반환한다. 예를 들어 원래 제안이 PENDING이어도 실행 상태는 APPLIED일 수 있다.
