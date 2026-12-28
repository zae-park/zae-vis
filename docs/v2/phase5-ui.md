# 작업 운영 · 로컬 USER

[결정 근거](adr/0031-task-operations.md) · [에이전트 승인과 영수증](phase5-client.md) · [직접 실행 가능한 검증](../../backend/tests/test_task_operations.py)

## 연결

POSIX에서 기존 운영 데이터 디렉터리와 사용자 파일, 초기화한 사설 등록부 및 비밀 저장소를 사용한다. [로컬 서버 계약](interface-contract.md)의 등록 절차를 따른다. backend에서 다음은 관리자 화면도 사용하는 예다. 변수에는 경로와 UUID만 넣는다.

```sh
uv run --locked python -m zaevis.interfaces.local serve \
  --data-dir "$DATA" --identity-file "$USERS" --workspace "$WORKSPACE" \
  --agent-manager "$MANAGER_ID" --agent-registry "$REGISTRY" --agent-secrets "$SECRETS"
```

기본 주소는 http://127.0.0.1:8765/tasks/ 이다. 탐색기의 **작업 운영**으로도 이동할 수 있다. 작업공간과 프로젝트 UUID를 확인하고 USER 인증 키를 직접 입력한다. 키는 전송 직전에 입력칸에서 지워지며 연결 해제·페이지 이탈 시 메모리의 연결을 폐기한다. 공유 기기에서는 화면을 떠나기 전 연결을 해제한다. 구버전, 미구성, 미등록 복원본, 원격 접속 또는 권한 부족이면 사용을 중단한다. 정적 화면이 열린 것만으로 서버 기능을 확인할 수 없다.

| 주체 | 가능한 일 | 제한 |
|---|---|---|
| 로컬 USER READ | 목록 → 상세 → 판 이력, 체크포인트, 인계 양쪽의 기록과 근거 버전 펼치기 | 읽은 시각의 상태다. 자동 갱신 없음 |
| USER WRITE 및 필요한 조회 권한 | 기존 USER 명령으로 생성과 기준 정의, 신뢰된 로컬 복구 호출 | 운영 화면에서 쓰기와 강제 회수 불가 |
| 지정된 관리자 | /connections/ 에서 프로필 발급·회전·폐기, 권한 검토·회수 | 작업 관측 권한은 별도로 필요 |
| 에이전트 | 별도 프로필로 로컬 TaskClient에서 직접 승인하고 실행 | USER 대리 실행, 타인 점유 정보 조회 불가 |

관리 화면에서 조회·제안과 별개로 task_claim, task_update, task_checkpoint, task_offer, task_accept, task_end를 각각 정확한 프로젝트와 작업에만 부여한다. 선점·연장·재획득은 claim, 진행·완료는 update를 사용한다. 작업별 권한은 상속되지 않는다. 필요한 조상 READ도 확인한다. 변경 검토에서 작업공간, 프로필, 키 세대, 현재와 변경 후 목록, 만료를 대조한다. 회전 뒤 설정을 갱신하고 재시작 후에는 저장된 전체 권한을 다시 검토·승인한다. 저장 충돌 시 최신 목록에서 다시 검토한다. 응답 유실 시 자동 재전송하지 말고 다시 로그인해 확인한다.

## 실행과 복구

1. [두 프로필 실행 예](phase5-client.md)에 따라 A에서 현재 Context를 검토하고 점유, 진행 및 기준별 근거, 체크포인트, 대상을 명시한 인계를 각각 승인한다. B에서 받은 제안과 원본 기록을 검토해 수락한다. 실행마다 전체 Intent의 프로필·범위·판·fence·기간·키와 본문을 대조하고 취소 시 commit을 호출하지 않는다. B의 새 점유와 후속 체크포인트를 확인한 뒤 진행·완료한다. 단계마다 운영 화면을 새로고침한다.
2. 과거 메모·테스트·영수증은 현재 유효성이나 소유권을 증명하지 않는다. 파일 전체의 해시, locator와 출처 계보, 철회 및 현재 결정 효력을 확인할 수 없는 자료는 숨긴다. 인계 종료만 허용되는 경우 당사자는 TaskClient에서 기존 메타데이터 전용 end_handoff를 검토할 수 있다. 숨은 내용을 화면에서 복원하지 않는다.
3. PENDING 중 중복 전송을 피한다. UNCERTAIN은 원 키로 recover를 먼저 호출한다. UNAVAILABLE은 미커밋을 의미하지 않는다. 원문이 남은 경우에만 prepare_retry를 별도 승인한다. COMMITTED_BUT_UNCONFIRMED는 현재 상태를 다시 읽는다. 선택 변경 후 manual_check는 원 프로필·범위·명령·키로 lookup한 최근 결과를 직접 확인하고 acknowledge한다. 재시작 후 경고가 사라져도 같은 절차를 따른다. 키를 모르면 중단한다. 브라우저에는 이 상태나 키를 저장하지 않는다.
4. 만료된 진행 중 작업은 기존 서버와 동일한 등록부 인스턴스를 쓰는 신뢰된 Python 호출자에서 처리한다. 사용자 READ·WRITE, 정확한 현재 판과 fence, 사유를 확인한다. 손상으로 항목이 숨으면 권한 있는 별도 운영 기록에서 정확한 기준과 버전 UUID를 확인할 때까지 중단한다.

```python
from zaevis.interfaces.task_recovery import TaskRecovery, Recover, Repair
from zaevis.domain.task_access import RecoveryOperation

service = TaskRecovery(api.path, api.identities, api.clock)
request = Recover(revision, fence, reason, other_profile_id, 300)
# 손상 근거 제거 시에는 위 요청 대신 다음 요청 하나만 준비한다.
# request = Repair(revision, fence, reason, ((criterion_id, version_id),))
# 원 USER, scope, key와 요청 전체를 별도로 확인한 후에만 실행한다.
result = service.execute(user_secret, scope, key, request)
# 응답이 불명확하면 원래 연산과 키로 먼저 확인한다.
operation = RecoveryOperation.REPAIR if isinstance(request, Repair) else RecoveryOperation.RECOVER
receipt = service.lookup(user_secret, scope, key, operation)
```

api는 기존 AgentAccess, user_secret은 로컬 USER Secret이다. 복구 대상은 다른 활성 프로필이고 현재 권한과 근거가 필요하다. 손상 근거 제거 후에는 차단 상태다. 이전 제안은 철회된다. 결과 확인 후 현재 판과 fence를 다시 조회한다. 별도 복구 CLI나 브라우저 복구 버튼은 제공하지 않는다.

## 로컬 조회 계약

POST /v2/task-operations 에 USER Bearer와 JSON을 보낸다. workspace_id와 project_id는 UUID다. view는 tasks, revisions, checkpoints, handoffs 중 하나다. tasks에 task_id를 넣으면 현재 단건만 반환한다. 나머지는 task_id가 필수다. after는 직전 응답에서 보인 문자열 키를 그대로 사용한다. limit은 정수 1–25, 기본 10, 화면은 5다. 작업은 UUID 오름차순, 판은 내림차순, 체크포인트와 인계는 관련 판 내림차순과 UUID 순이다.

응답은 query, observed, current, items, after로 구성한다. 마지막 페이지의 after는 null이다. 가시 항목이 없으면 빈 배열이다. 인계는 저장 상태와 계산한 available, expired, stale, closed를 별도로 표시한다. 근거는 원문과 저장 경로를 제외한 버전·해시·길이·종류·출처 정보다. 403은 인증·범위·근거·커서 확인 실패, 422는 입력 형식 오류, 413은 1 MiB 응답 한도 초과다. 미구성 서버는 404일 수 있다. 오류 시 이전 결과를 지운다.

POST /v2/connections의 replace는 기존 grants와 expected 외에 tasks와 expected_tasks를 한 쌍으로 받는다. 각 목록은 최대 128개다. 작업별 항목은 action, project_id, task_id, 선택적 expires_at을 사용한다. 응답의 grants는 기존 권한 다음 작업 권한 순이고 작업 권한이 있으면 task_approved도 표시한다. 전체 내용이나 세대 불일치 시 저장하지 않는다. 409는 최신 목록을 다시 읽어야 한다.

## 합성 검증

backend에서 tests/browser에 npm ci를 실행하고 Chromium을 준비한 뒤 다음을 실행한다.

```sh
bash tests/browser/check.sh /tmp/zaevis-browser
uv run --locked pytest -q tests/test_task_client_v12.py tests/test_task_lease.py
```

임시 SQLite, 사설 등록부, 합성 이벤트와 아티팩트로 재현한다. [데스크톱](../handoff/screenshots/P5-08/tasks-1280.png) · [모바일 폭](../handoff/screenshots/P5-08/tasks-390.png). 모바일 폭 검증은 별도 모바일 앱이나 원격 연결을 뜻하지 않는다. 실제 모델, Computer Use, 외부 수집, 녹음·STT, 파일 수집 확장은 포함하지 않는다.

## 조회 오류와 관리자 확인 경고

- 조회한 목록과 상세는 표시 전 전체를 검사한다. 근거 참조가 맞지 않거나 알 수 없는 필드, 중복 항목, 잘못된 커서 또는 연결이 맞지 않는 후속 기록이 있으면 이전 내용도 지운다. 로컬 서버 버전과 권한·범위를 점검한 뒤 다시 연결한다. 화면은 1 MiB 이내, 표시 문자열당 최대 65,536 UTF-16 단위의 응답을 처리한다. 관리 화면도 1 MiB 제한을 사용한다.
- 관리자는 변경 준비 → 전송 → 응답 확인 → 최신 권한 재확인 순서로 진행한다. 변경 완료 표시 전에는 같은 요청을 반복하지 않는다. 권한 충돌은 최신 목록에서 다시 검토한다. 키 회전은 작업별 권한을 제거하므로 필요한 권한을 새 세대에서 다시 검토한다.
- 연결을 해제했거나 결과가 불명확하면 **반영 여부 수동 확인 필요** 건수를 확인한다. 원 작업공간의 관리자 인증으로 로그인한 뒤 **권한 다시 조회**를 누른다. 프로필 ID, 세대, 활성 상태와 전체 권한을 관리자 기록과 대조한다. 미확인 프로필의 변경과 미확인 발급의 반복은 차단된다. 다른 작업공간의 로그인은 경고를 해제하지 않는다.
- **현재 상태 일치**도 영수증은 아니다. 특히 신규 발급은 이름이나 목록의 위치만으로 대상을 특정할 수 없다. 관리 기록으로 처리 여부를 확인했을 때만 해당 건의 **관리 기록 대조 완료**를 선택한다. 불분명하면 중단한다. 브라우저를 다시 열거나 새로고침하면 경고가 사라지므로 요청을 반복하기 전 기록을 수동으로 확인한다.
