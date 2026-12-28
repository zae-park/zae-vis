# P5-09 — 실제 두 모델 기반 Agent 제품 인계 PoC / ChatGPT 지원 경로

상태: BLOCKED / 실제 제품 실증 대기 · P5-08 최종 독립 PASS. 기준 구현 `04eb126f653a1d2831cd82a90df3d7d5a19b0450`, 인계 기준 dev `3408644c20fe41515b861b63b6decc891d222def`. [독립 재검수](reviews/P5-08-04eb126.md) · [개발 결과](results/P5-08-04eb126.md) · [이전 지시](tasks/P5-08.md).

[Phase 5 설계 H11/H12](../v2/phase5-design.md) · [P5-01 권한/계약](../v2/phase5-01-design.md) · [참조 client](../v2/phase5-client.md) · [운영 UI](../v2/phase5-ui.md) · [확장 경계/P6 입력](../v2/agent-observation-boundary.md). 핵심 목표는 서로 다른 실제 모델 기반 제품이 zae-vis의 동일 Task·근거·Checkpoint·Handoff를 이용해 작업을 계속하는지 실증하는 것이다. 에이전트 실행 엔진이나 래퍼를 만드는 작업이 아니다.

## 구현/실증 지시

1. 기존 Agent 1.2 opt-in loopback HTTP/CLI/MCP, TaskClient 및 읽기 전용 Task UI, USER 관리/복구, P4 Context/선택을 그대로 사용한다. 현재 환경에서 실제 모델 제품 A(Codex 후보)·B(Claude Code 후보)와 ChatGPT 지원 경로의 설치/제품 버전/인증 여부 및 실제 접근 가능성을 확인한다. 대체 제품은 별도 실제 모델 기반 제품/프로필이라는 H11 요건을 지켜 근거와 선택 사유를 남긴다. 기존 사용자 승인 범위가 확인되지 않은 비용·API key·로그인·외부 전송·원격 공개는 실행하지 않고 사용자에게 명시 동의를 요청한다. 환경 제약 시 BLOCKED 기록과 수동 재현 안내를 먼저 등록한다. 제품 설치 여부, CLI transport 성공, 합성 fixture 및 기존 GitHub 개발 인계만으로 실제 모델 실행 PASS 금지.
2. 완전히 격리된 합성 로컬 workspace/project/task 및 별도 임시 git repository/worktree. 실제 개인·업무 데이터/개발 저장소 정본과 비밀은 사용하지 않는다. USER가 명시적 task 정의(테스트 추가 예제), acceptance criteria, 각기 다른 두 Agent profile과 최소 legacy READ/정확 task 6권한 중 필요한 권한을 기존 관리 경로에서 설정·검토한다. 비밀은 로컬 profile 저장 경계를 사용하고 출력/로그/스크린샷/commit/패키지에 넣지 않는다. A/B는 자신의 승인된 권한만 사용; 사용자 자격 impersonation 금지.
3. A가 실제 제품의 모델 호출을 통해 초기 코드/테스트 작업을 수행. git commit SHA·변경 파일·실행 test 결과를 독립 기록하고, 기존 USER 권한 경로로 필요한 합성 Event/Artifact Version(원본/digest/출처)을 등록한다. 모델의 주장만으로 test 완료·근거 유효를 인정하지 않는다. Agent A는 최신 Context 및 자신의 lease/fence/revision에 따라 claim/progress/checkpoint/offer. 남은 작업, 결정, 테스트 결과, artifact version IDs를 체크포인트에 넣는다.
4. B는 별도 실제 제품 세션/프로필에서 원 task ID와 Handoff를 조회·명시 검토 후 accept. 새 owner/fence/revision/lease/current Context 및 successor checkpoint를 확인한다. 이전 대화 복사·수동으로 정답을 대신 작성하지 않고 zae-vis 기록과 허용된 합성 작업 트리를 활용해 나머지 작업과 테스트를 수행한다. 최종 commit SHA/실제 test 증거를 등록해 criterion과 연결하고 명시 승인 후 동일 Task 완료. A의 stale 쓰기/lease 조회 거절, 잘못된 범위 접근 거절 및 최신 vs 과거 근거 구분 확인. 실제 모델에 명령을 전달하고 사용자가 직접 호출하는 것은 허용; 자동 실행 여부는 명시.
5. 독립 runner가 두 실제 제품의 실행 여부와 시점/버전/조건, commit chain 및 diff, 독립 재실행 test stdout/exit status의 sanitized digest, 동일 Task ID/판/fence/Checkpoint/Handoff 연결과 현재 완료 근거, Receipt/Audit/Outbox를 대조한다. 가능하면 기존 /tasks/에서 현재 및 이력·근거 관측을 캡처. 모든 기록은 합성 자료·비밀 제거. 합성 transport-only 테스트와 실제 제품 PoC 결과를 분리하고 수동 작업/자동화·미실행 범위를 정직하게 표시한다.
6. ChatGPT 직접 지원 경로(직접 MCP가 실제 지원되는 경우, 또는 명시적 Manual Package/manual bridge)를 공식 지원 조건과 실제 호출·결과로 확인한다. 네트워크/계정/권한 제약이 있으면 제한·검증 조건·수동 가능 경로를 명시한다. 직접 연결 미지원과 조사만 한 경우를 구분. GitHub read/write나 Chat 개발 handoff는 zae-vis Runtime 실증에 포함하지 않는다. 현재 로컬 보안 경계 밖의 원격 endpoint·터널을 열지 않는다.
7. 필요한 범위의 안전한 재현 가이드/fixture/runner와 결과 문서만 추가. 제품별 shim이 필요하면 기존 계약을 사용하는 최소 어댑터로 국한하고 설계 변경/migration/runtime 공개 변경이 필요한 경우 구현을 중단하고 리뷰어에게 제안한다. 실제 모델 비결정성 때문에 일반 CI는 합성·결정론적 테스트로 유지; 실제 유료 호출/비밀 요구 테스트를 CI 기본값에 넣지 않는다. P5-09 실증 자체를 CI green으로 대체하지 않는다.

## 독립 검수 기준 J01–J08

- J01: 정확 baseline/제품별 지원 경로/버전/조건 및 독립 인증 두 프로필. 별도 동의 없는 비용·로그인·외부 전송 없음. 최소 권한, secret 노출 0.
- J02: 실제 모델 A 제품 실행 증거, 합성 repo 초기 commit/test와 zae-vis Event/Artifact provenance 및 claim/update/checkpoint/offer 연결.
- J03: 실제 모델 B 제품 실행 증거, 동일 task 인계 accept와 successor/최신 lease·fence, 남은 테스트/commit 및 완료. A 이전 owner/fence와 unauthorized 범위 거절. 순수 mock/transport 또는 개발 handoff만으로 H11 충족 불가.
- J04: 독립 runner의 실제 git commit/test 재현과 digest, 기준별 검증된 근거, Receipt/Audit/Outbox 및 현재/역사 상태 비교. 보고와 실제 결과 차이 구분.
- J05: ChatGPT 지원 경로의 실제 가능한 호출·manual bridge 시험, 미지원/환경 제약과 필요한 조건 기록. 직접 자동 연결과 USER 수동 전달을 혼동하지 않음(H12).
- J06: 데이터/계정·비용·보안 정책 및 기존 P5 계약, migrations/lock, UI와 P6 관찰 경계 보존. 실제 사용자 데이터 사용 0. 새 원격·실행 엔진·자동 스케줄러/Computer Use·녹음/수집 개방 없음.
- J07: PoC 재현 문서(실행·미실행·수동/자동·제품·OS 버전·제약, 합성 근거 경로)와 기존 locked Ruff/Pyright, Python 3.12/3.13 전체 pytest, Chromium/Node, 정확 SHA 양 CI 확인. 결과와 개발 기록을 별도 등록.
- J08: H11 실제 두 제품이 확보되지 않으면 BLOCKED(사용자가 명시적으로 축소 승인하더라도 원 H11 PASS로 표기하지 않음). 필요한 사용자 조작·비용 동의·환경을 구체적으로 요청. P5-10 Exit Gate는 독립 검수 후 별도 지시까지 착수 금지. Phase 6 및 블로그 Phase 5 종료 전달은 Exit Gate 이후 별도 승인.

[인계 규칙](README.md). `results/P5-09-<sha>.md`에 결과/제약 기록; CURRENT는 리뷰어 관리. 실제 실증이 막히면 구현 완료라고 보고하지 않는다.

## 2026-12-28 독립 검수 — BLOCKED

[검수 보고서](reviews/P5-09-bcce2c8.md) · [중간 개발 결과](results/P5-09-bcce2c8.md) · [실행 가이드](../v2/phase5-product-proof.md). 기준 검증 도구 `bcce2c8858d46c26d95ad797a53b73ae05b6fe49`의 합성 Git 독립 검증과 정확 SHA 양 CI 통과. 실제 제품 A/B 및 ChatGPT 실행 증거는 없다. J01–J08/기존 H11/H12 유지. 사용자가 합성 자료 외부 전달 및 기존 구독 사용량 사용을 승인하고 두 실제 제품 환경/인증을 확보한 뒤 실증을 재개한다. 추가 결제·키·설치·로그인 등은 필요한 동의를 별도로 요청. 단순 수동 JSON 입력이나 합성 transport를 실제 제품 실행으로 인정하지 않는다. 실제 제품별 관측 및 ChatGPT 수동 bridge 결과를 새 인계에 기록하고 독립 검수를 기다린다. P5-10/Phase 6 미착수.
