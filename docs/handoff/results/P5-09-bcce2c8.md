# P5-09 · 실제 제품 실증 BLOCKED

- P5-08 최종 구현 `04eb126f653a1d2831cd82a90df3d7d5a19b0450`, 인계 기준 `3408644c20fe41515b861b63b6decc891d222def`, P5-09 지시 `5a82a6c81bc875e640b5f90f960c100281b2f4b0`.
- [검증 도구와 가이드 bcce2c8858d46c26d95ad797a53b73ae05b6fe49](https://github.com/zae-park/zae-vis/commit/bcce2c8858d46c26d95ad797a53b73ae05b6fe49) · [실행 절차](../../v2/phase5-product-proof.md).
- 변경 경로는 backend/tests/p5_probe.py, p5_manual.py, test_p5_probe.py와 docs/v2/phase5-product-proof.md, progress.md다. 기존 Agent·관리 API, TaskClient, UI, migration, lock, P6 설계와 CURRENT.md는 유지했다.

## 실제 제품 및 권한

J01–J05, J08의 제품 증거가 부족하다. Debian 13 x86_64에서 Codex CLI 0.172.0-alpha.2 설치와 ChatGPT 로그인 상태를 확인했다. 실제 추론·한도는 확인하지 않았다. Claude Code가 설치되지 않았고 별도 인증된 두 번째 제품이 확보되지 않았다. 이 환경에서 모델 호출·구독 한도 사용·외부 전달의 별도 동의를 확인하지 못했다. 추가 설치·로그인·API 결제·모델 요청·원격 공개는 수행하지 않았다.

ChatGPT 공식 도움말과 SDK 문서는 이 환경에서 403으로 최신 조건 확인이 제한됐다. 직접 연결 가능 여부는 미판정이다. 로컬 Manual Package 왕복, 수동 텍스트 입력 검증과 GitHub 개발 인계만으로 H12를 인정하지 않는다. 실제 ChatGPT 입력·응답 없음. 실제 두 모델이 작성한 커밋·테스트·실행 시각 증거 또는 제품 화면 캡처도 없다.

## 합성 자료만 사용한 실행

검증기가 만든 별도 임시 Git 저장소에서 두 JSON 테스트 파일을 차례로 커밋했다. 스크립트가 입력을 제공했으며 Git 작성 시각은 재현용 고정값이다. 승인도 합성했다. 사용자가 호출하는 수동 경로는 별도 가상 터미널에서 모의한 승인 22단계와 합성 입력·응답으로 점검했다. 두 번째 제품에 이전 대화를 제공할 필요 없이 별도 프로필의 제안과 후속 기록에서 남은 작업을 읽는 절차다. 제품 로그인·실행은 도구에 포함하지 않았다.

실제 SQLite, loopback HTTP와 프로필별 TaskClient로 A의 점유·진행·체크포인트·제안, B의 수락·진행·완료를 실행했다. A의 오래된 쓰기, 본인 점유 조회와 잘못된 Task 조회가 거부됐다. USER가 독립 테스트 보고서를 Event와 Artifact Version으로 등록했다. 과거 판에는 두 번째 기준의 근거가 없고 완료 판에는 두 기준 모두 버전이 연결된다. 영수증·감사·Outbox의 작업·주체·결과·판·시각을 대조했다. 아래는 합성 1회 실행의 검사 결과다. 식별자는 재실행마다 달라진다.

```json
{
  "mode": "synthetic-only",
  "a": {
    "blob_sha256": "b2c8c47827334456bdab9fe56729713076e7808fad25ee1bf066e67f732644ff",
    "changed": "ordinary.json",
    "commit": "812d828e2484e412bf372c7dbe77524fc7e41276",
    "diff_sha256": "cedf977c10fde4c0623bd599941ac6722d55b9a720199144f9548e98f8093e4b",
    "exit_status": 0,
    "parent": "525a0a71494196d51ae1ba4de4b12ef25fc01fce",
    "stdout_sha256": "a77e50ba460dcb65bd2c08c7a1a35988e4f03b1224ef454f11b451d46091783b",
    "tests": 2
  },
  "b": {
    "blob_sha256": "8bdc7e1d74dc036521cc2bb7b2fcf327e9c5f821220fdd8795a57a68bb04cfb7",
    "changed": "boundary.json",
    "commit": "a1f9ca18ecb069dc9e2eaafc846edc990b9a90d9",
    "diff_sha256": "ed6c48fc6161bdd33415d5cf8eb456abca12eceedb10d109ecc0921c0b17439e",
    "exit_status": 0,
    "parent": "812d828e2484e412bf372c7dbe77524fc7e41276",
    "stdout_sha256": "121a8ebbc11b63029ebd094b6b307091741fb9fab22fa25e55e4abc6aa939c9e",
    "tests": 5
  },
  "ledger": 7,
  "events": [
    "b37d78e2-998a-4ec9-9a6f-8b71a8937d04",
    "3cf0fcba-6ea4-45ac-b507-98b8f134ebaa"
  ],
  "bridge": "synthetic-echo",
  "bridge_input_sha256": "cb6036a6757d304822c6823490316f6c8b4b322e6ee5ac5bbf09433058e5374d",
  "bridge_reply_sha256": "34ddd2fc4913f4cbf8410f392031744b800d131d1f8aacce921068e4091db349",
  "receipts": [
    "04216101-8ecd-4332-8c13-80424929d596",
    "cdbb9618-10b2-4cd7-9783-d5ab6dcaf01e",
    "54d7c981-cdad-4ae3-b9b9-31c3a2d8b1bd",
    "1fba0aeb-d13e-4657-add1-ef7256a5c64d",
    "5280eaf3-445c-41a5-8616-d29586bac412",
    "dc50a440-ff4d-46f2-a890-4f2ff985ae27",
    "dd93fb21-049d-426d-af39-c8fb170db94a"
  ],
  "profiles": [
    "cb1bf1e5-b125-4af1-8bae-16591053fa4e",
    "f9fbdd45-adfd-4e39-bed2-f520f9333fba"
  ],
  "fences": [
    1,
    2
  ],
  "revisions": [
    4,
    5,
    7
  ],
  "task": "35a81109-0304-474e-a755-9bd0bcce3c04",
  "checkpoint": "b45ac160-5bf9-44dc-ade0-6f236577cd42",
  "offer": "b5ced8e6-9e19-4244-8e52-22ed8494f35d",
  "successor": "336f0481-977d-4013-8901-ae9c24ebdbb0",
  "versions": [
    "d08a97af-7495-4cc6-b49f-7c4b0b45ca85",
    "4b6309cf-8252-4fe4-ab37-de0ef9c1fc2e"
  ]
}
```

## 검증과 인계

- backend에서 uv run --locked ruff check src tests 통과, uv run --locked pyright 오류·경고 0. uv run --locked --python 3.12 pytest -q 및 3.13 각각 875 passed. Python 3.12.14, 3.13.5와 Chromium 156.0.8078.79, 기존 MCP 외부 클라이언트 회귀 포함. server에서 Node 24.22.3 npm test 203 passed.
- 기존 합성 운영 화면 회귀의 tasks-1280.png, tasks-390.png는 python-v2의 phase1-architecture-screenshots에 포함된다. 이번 별도 Git 실증 과제의 화면이나 실제 모델 화면이 아니다.
- 정확한 검증 도구 SHA에서 [python-v2](https://github.com/zae-park/zae-vis/actions/runs/52203645339)와 [ci](https://github.com/zae-park/zae-vis/actions/runs/52203645328) 모두 success.

다음 단계는 P5-09 실증 재개다. 두 번째 제품 설치·사용자 본인 인증 또는 두 제품이 준비된 환경과 합성 자료 외부 전달·구독 사용 범위의 명시적 동의가 필요하다. 제품별 실제 실행 증거를 기록하고 ChatGPT 수동 경로를 실제로 시험해 별도 인계한다. H11/H12 미충족 상태이며 독립 검수 전 P5-10, Phase 6, 종료 블로그 전달은 진행하지 않는다.
