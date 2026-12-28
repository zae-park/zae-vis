# P5-09 독립 검수 — BLOCKED (실제 제품 실증 미수행)

2026-12-28 KST · [검증 도구 구현 bcce2c8858d46c26d95ad797a53b73ae05b6fe49](https://github.com/zae-park/zae-vis/commit/bcce2c8858d46c26d95ad797a53b73ae05b6fe49) · [개발 인계](../results/P5-09-bcce2c8.md) · [실증 절차](../../v2/phase5-product-proof.md).

## 판단

**P5-09 전체 BLOCKED.** 합성 검증기 및 로컬 인계 준비는 유효하나 H11/H12의 실제 제품 실측은 아직 없다. 개발 인계도 명시적으로 BLOCKED다. 현재 확인된 결함 때문에 FAIL로 판단하는 것이 아니다. P5-10 착수 금지.

| 기준 | 독립 판단 |
|---|---|
| J01 | 부분 확인. 정확 baseline과 격리 fixture/최소 권한을 코드에서 확인. 개발 환경의 Codex CLI 로그인 상태 기록만 있고 실제 추론 및 두 번째 제품 인증/사용 동의는 미확보. |
| J02/J03 | BLOCKED. 합성 두 프로필과 7개 TaskClient 명령은 실제 제품 A/B가 아니며 고정 벡터를 스크립트로 제공했다. 수동 절차도 실제 제품 실행 증거 없음. |
| J04 | 합성 Git 검증기 독립 실행 PASS. A/B commit과 파일·diff·stdout SHA-256가 개발 보고와 정확히 일치, 2/5 테스트 및 10개 부정 검증 모두 통과. Receipt/Audit/Outbox 및 provenance 대조는 테스트 코드 및 정확 SHA CI 확인에 한정. 실제 제품 관측 없음. |
| J05 | BLOCKED. ChatGPT 직접 MCP 미실측, 실제 수동 입력·응답도 없음. synthetic-echo/Manual Package 왕복은 실제 ChatGPT 경로 증거가 아니다. |
| J06 | 변경 비교에서 신규 검증 스크립트/테스트 및 문서만 추가. Runtime, migrations, lock, UI, P6 경계 불변. 추가 비용/로그인/원격 공개 실행 기록 없음. |
| J07 | 검증 가이드와 정확 SHA 양 CI 성공. Python 3OS×2 및 architecture 7개 job, legacy 3OS server/app/desktop 2OS 성공, release/package 정책상 skipped. 개발자 보고 875 pytest 각각/203 Node 및 Ruff/Pyright/Chromium. |
| J08 | 실제 제품 요건 미충족으로 BLOCKED 유지. 사용자 승인 및 제품 접근 환경 확정 후 실제 관측 결과로 재검수. |

## 독립 실행과 제한

- 5a82a6c→dev 비교에서 변경 6개 파일 확인. 구현 SHA 이후에는 개발 인계/진행 문서 한 커밋뿐.
- 정확 구현 SHA에서 p5_probe.py를 받아 별도 임시 Git 저장소에서 동일 합성 벡터로 독립 실행. A 812d828e, B a1f9ca18e, 두 단계의 blob/diff/stdout SHA-256 및 exit status=0가 결과 기록과 동일했다. B는 A 두 벡터까지 포함해 5건 재검사.
- 부정 10개: 역순/중복/누락/HEAD 불일치 chain 4개, 추가 파일·오답·Boolean·1025 bytes·일반 범위 위반·중복 입력 6개 모두 거절.
- test_p5_probe.py 및 p5_manual.py를 읽었다. 고정 입력/수동 입력 미인증 표시, USER 승인, 별도 프로필, A stale/범위 거절, B 인계 및 현재/이력 근거·감사·Outbox 비교를 확인. 독립 실행 환경에 pytest 미설치로 전체 locked suite/새 SQLite 통합을 별도 재실행하지 않았다. 실제 모델 호출도 하지 않았다.
- [python-v2](https://github.com/zae-park/zae-vis/actions/runs/52203645339) 및 [legacy CI](https://github.com/zae-park/zae-vis/actions/runs/52203645328) 정확 구현 SHA push run/job success.

## 재개 조건

1. 사용자에게 합성 자료만 외부 전달하고 기존 구독의 모델 사용량을 소모하는 실제 실증의 명시적 동의를 받는다. 추가 결제/API key, 설치 및 타 제품 로그인은 별도 필요한 동의를 구한다. 자격 정보는 채팅/저장소에 공유하지 않는다.
2. 두 개의 실제 모델 기반 제품과 인증된 프로필을 확보한다(Codex/Claude Code는 후보이며 지원되는 다른 제품 대체 가능). 기존 준비 도구의 manual-input-unattested만으로 H11 PASS 금지. 실제 제품이 각각 작업을 수행하고 동일 Task에서 A의 checkpoint/offer와 B의 accept/최신 Context/완료가 이어지는 관측을 남긴다. 사용자 중계와 로컬 커밋/TaskClient 조작은 허용하되 누가 실행했는지 분리하고 독립 Git/test 증거를 대조한다. 가능하면 각 제품의 기존 CLI/MCP 실제 호출 경로를 사용한다. 단순 정답 JSON의 출처 미확인 붙여넣기로 대체하지 않는다.
3. ChatGPT에서 실제 합성 수동 bridge 응답을 받아 원본/현재 DB 및 해시와 비교한다. 직접 MCP 지원 여부는 실제 계정/연결 조건 확인 전 미판정. 로컬 서버 외부 공개 금지.
4. 별도 실증 결과를 새 인계 기록으로 작성하고 정확 SHA CI와 함께 독립 재검수. 현재 작업을 유지한다. 사용자가 범위 축소를 명시 승인해도 기존 H11/H12 PASS로 소급 표시하지 않는다.
