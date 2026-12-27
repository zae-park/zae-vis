# P5-07 · 로컬 작업 인계 예제

[승인과 복구 결정](adr/0030-task-client.md) · [공개 1.2 계약](interface-contract.md#agent-12) · [실행 가능한 합성 예제](../../backend/tests/test_task_client_v12.py)

## 가격표를 두 프로필이 이어서 검토하기

POSIX에서 backend 디렉터리의 다음 명령은 임시 SQLite, 별도 프로필 두 개, 로컬 HTTP 서버와 합성 가격표를 사용한다. 첫 명령은 인계와 완료, 둘째는 시간·실패·취소·복구를 포함한 전체 예제다. 테스트가 사용자 확인 단계를 모의한다. 모델 제품을 호출하거나 제품 권한을 설정하지 않는다.

```sh
uv run --locked pytest -q tests/test_task_client_v12.py::test_document
uv run --locked pytest -q tests/test_task_client_v12.py
```

## 수동 호출 순서

다음은 신뢰된 Python 호출자가 같은 이벤트 루프에서 **한 단계씩** 호출하는 예다. 관리자가 두 프로필에 필요한 READ와 정확한 작업 권한을 부여한 상태를 가정한다. 설정 파일은 소유자만 읽을 수 있어야 한다. workspace, project, task 및 version_id는 선택한 실제 UUID다. 버전 1.2가 없으면 서버를 업데이트하고 다시 선택한다. 사용자 확인을 자동화하지 않는다.

```python
from zaevis.domain.core import Scope
from zaevis.interfaces.agent_cli import Settings
from zaevis.interfaces.task_client_v12 import TaskClient, Phase, Stopped

a, b = TaskClient(), TaskClient()
scope = Scope(workspace, project, task)
recipient = Settings.load(profile_b_path)
a.select(Settings.load(profile_a_path), scope)
b.select(recipient, scope)
shown = await a.step()
# shown.package의 목표, 현재 기준, 규칙, 결정과 차단 조건을 검토한 후
a.confirm(shown)
plan = a.prepare("claim_task", claim_key, expected_fence=trusted_fence, lease_seconds=600)
# 사용자가 plan의 프로필·세대·키·전체 요청을 검토하고 승인한 후
receipt = await a.commit(plan)
```

키는 명령마다 새로 지정한다. 최초 READY임을 관리 정보로 확인했다면 trusted_fence는 0이다. 불확실하면 선점하지 않는다. 각 commit 뒤에는 현재 상태를 다시 확인한다. REVIEW라면 새로 표시한 client.current를 사용자가 확인한 뒤에만 client.confirm(client.current)를 호출한다. OWNED에서 중요한 작업 전 await client.for_action()으로 최신 문맥을 다시 확인한다.

1. A가 가격표의 특정 판을 선택한다. `meta = await a.evidence(version_id, "whole")`로 확인하고 별도 동의가 있을 때만 `await a.evidence(version_id, "whole", observed_hash=meta.observed_hash, content=True)`로 읽는다. 읽기 전용 조회 후에는 step과 확인을 다시 거친다.
2. `a.prepare("update_task", progress_key, status="in_progress", next_action="가격 재확인", blockers=[], criterion_results=checks)`에서 checks는 기존 순서의 criterion_id, result, evidence_artifact_version_ids만 담는다. 예제는 가격표 판 UUID를 근거로 사용한다. 모든 쓰기는 위의 검토·commit·재확인 절차를 따른다.
3. `a.prepare("create_checkpoint", cp_key, notes={"summary": "가격 검토", "artifacts": [str(version_id)]})`의 커밋 결과를 cp에 둔다. 이어서 `a.prepare("offer_handoff", offer_key, checkpoint_id=str(cp.target_id), target_profile_id=str(recipient.profile_id), offer_seconds=60)`을 검토한다. 갱신이나 진행으로 판이 바뀌면 새 체크포인트가 필요하다.
4. B는 `await b.inbox()`에서 받은 offer_id를 직접 선택해 `shown = await b.step(offer_id=offer_id)`로 조회한다. shown.offer의 메모와 보고는 참고 이력이다. 별도로 현재 규칙과 판을 확인한 뒤 `b.confirm(shown)`, `b.prepare("accept_handoff", take_key, offer_id=str(offer_id), lease_seconds=600)` 순서로 검토한다. expired는 종료 결과다. accepted 후에는 새 임대와 새 문맥을 확인한다. 후속 이력이 필요하면 `await b.history(receipt.result_ref)`로 별도 조회한다.
5. B도 가격표 근거를 직접 확인해 진행 상황을 갱신한다. 전체 기준의 통과와 유효한 근거를 확인하고 `b.prepare("finish_task", finish_key)`를 승인한다. 서버의 완료 영수증과 현재 완료 상태를 구분한다.
6. 소유자의 명시적 임대 갱신은 renew_task, 본인 만료 임대 재획득은 reacquire_task에 lease_seconds를 제공한다. 메타데이터만으로 종료하려면 `b.prepare("end_handoff", end_key, offer_id=str(offer_id), expected_revision=stored_revision, outcome="rejected")`처럼 저장 판을 직접 검토한다. 제안자는 revoked, 기한이 지난 뒤에는 양측이 expired를 요청할 수 있다.

## 응답이 끊긴 경우

Stopped 또는 호출 취소 후 phase와 error를 확인한다. UNCERTAIN이면 다른 명령을 만들지 말고 `await a.recover()`로 원 영수증부터 확인한다. 조회가 UNAVAILABLE일 때도 미커밋을 단정할 수 없다. 원문이 남은 경우에만 `retry = a.prepare_retry()`를 다시 검토하고 동의한 경우 `await a.commit(retry)`를 호출한다. COMMITTED_BUT_UNCONFIRMED이면 receipt를 보존하고 step(refresh=True)으로 현재 상태를 다시 읽는다.

기억하기는 생성 시 기존 SelectionStore를 지정하고 사용자가 승인한 뒤 remember()로 요청한다. 새 클라이언트의 resume(settings)는 조회만 한다. 원문은 저장되지 않는다. 연결 해제나 재시작 후에는 원 프로필·작업을 선택하고 `await a.lookup("claim_task", claim_key)`처럼 알고 있는 키만 조회한다. unbind()는 선택 기록과 화면에 남은 정보를 폐기한다. 외부로 기록한 메모·프롬프트나 이미 일어난 부작용은 회수하지 않는다.

### 완료 전달 중 작업을 바꾼 경우

연결 해제나 재선택 직후에는 CHECK_RECEIPT_MANUALLY가 표시될 수 있다. 이후에도 `a.manual_check`를 별도로 확인한다. 원래 사용자에게서 받은 프로필·작업·명령·키를 확인하고 다음 순서로 처리한다.

```python
a.select(original_settings, original_scope)
shown = await a.lookup("create_checkpoint", original_key)
# 사용자가 shown의 키, 결과, 체크포인트 ID를 대조해 확인한 경우에만
a.acknowledge(shown)
```

다른 미확인 건이 있으면 경고가 계속된다. 조회 실패 시 경고를 무시하거나 새 키로 반복하지 않는다. 같은 작업 판에서 같은 메모로 새 키를 승인하면 체크포인트가 하나 더 생긴다. 조회·확인은 소유권을 부여하지 않으므로 작업 재개 전에 새 문맥과 임대를 확인한다. 프로세스나 클라이언트 인스턴스가 종료되면 경고도 사라진다. 선택 저장으로 영수증 키가 복원되지 않는다.
