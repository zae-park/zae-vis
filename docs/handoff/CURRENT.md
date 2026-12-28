# P5-10 — Phase 5 Exit Gate / 재현 문서 / 최종 통합 검증

상태: ACTIVE · P5-09 최종 독립 PASS (사용자 중계 실증 범위). 기준 Runtime 최종 보완 `04eb126f653a1d2831cd82a90df3d7d5a19b0450`, P5-09 검증 도구 `bcce2c8858d46c26d95ad797a53b73ae05b6fe49`, 실제 제품 실증 기록 `72614025ad2b8958566c1895b54bf6b97ae2f698`, 인계 기준 dev `14be354dc99203dfe7192c44a6175bf2cde3095b`. [P5-09 독립 PASS](reviews/P5-09-7261402.md) / [개발 인계](results/P5-09-7261402.md) / [사전 내부 검수](reviews/P5-09-bcce2c8-internal-precheck.md) / [이전 지시](tasks/P5-09.md).

[Phase 5 H01–H12](../v2/phase5-design.md#6-exit-gate-h01h12) · [Agent 1.2 계약](../v2/phase5-01-design.md) · [제품 실증 재현](../v2/phase5-product-proof.md) · [운영 UI](../v2/phase5-ui.md) · [확장 경계 및 P6 입력](../v2/agent-observation-boundary.md).

## 작업 범위

1. 최신 dev 기준으로 Phase 5 P5-00~09 각 최종 PASS/보완 이력 및 H01–H12의 실제 증거를 추적한다. 모든 H 기준을 하나의 검증 매트릭스로 통합하고 수행·미수행, 이전 독립 실행·이번 재실행·개발 보고·CI 및 실제 모델 관측을 명확히 구분한다. 이전 사전 검수는 공식 Exit PASS로 소급표시하지 않는다.
2. 격리된 합성 자료로 하나의 실제 local Runtime 통합 흐름: legacy 1.0/1.1 read/propose와 P4 필수 Context/권한, USER Task 및 최소 프로필 승인, Agent 1.2 HTTP/CLI/MCP/TaskClient의 claim/update/evidence/checkpoint/offer/accept/finish, B 최신 Context, A stale 쓰기/own lease 거절, 상태/근거와 Receipt/Audit/Outbox 일치, UI 현재/과거 기록 관측. H01–H10의 경합/만료/회수/CAS/rollback/replay, 비코딩 합성 관찰 근거, 악성 메모·예산·늦은 응답/권한 변경·복구 테스트를 재실행하거나 정확한 기존 테스트 및 결과에 결합한다. 통합에서 누락된 중요 H 기준을 합성 테스트로 추가 검증한다. 새 제품 기능이나 권한 정책은 추가하지 않는다.
3. 기존 운영 복구 제한 확인: v11 백업/복구의 정본·이력·명령/Outbox 상태 및 파일 manifest 보존, 복구본 command/outbox 차단과 오래된 세션/권한 정책 유지. 실제 Restore Epoch/활성화 금지. 기존 SQL/checksum/migration v1–11, lock, legacy 화면 및 운영 계약의 변경 여부를 대조한다.
4. H11/H12는 7261402의 실제 모델 실행 관측과 수동 중계 기록을 재사용. 기록된 합성 배열로 독립 Git/test oracle 및 prompt/report/bridge 해시 재계산, 같은 task/revision/fence/근거·receipt linkage와 출처의 한계 확인. 모델 재호출 의무 없음. 제품 직접 Git/MCP/TaskClient 실행, 직접 ChatGPT 연결, 무인 인계, 자동 동기화는 미입증. 사용자 승인 없는 추가 모델 호출/과금/로그인/원격 공개 금지. 외부 기록의 불일치·누락 발견 시 별도 제약/재개 절차 보고; PASS 강제 금지.
5. locked Ruff, Pyright Strict, Python 3.12/3.13 전체 pytest, Chromium 통합(기존 desktop/mobile 운영 화면·권한/복구 경계 포함), 레거시 Node, wheel 검증 및 최종 검증 SHA의 양 원격 CI 성공. 각 실행 환경·skip 이유·테스트 실제 개수를 명시. 동일 SHA가 아니거나 CI 대기/실패면 종료 판정을 보류한다. 이전 제품 실제 실증 SHA와 최종 문서/검증 SHA가 다른 점을 기록하고 production 변경 유무 대조.
6. `docs/v2/phase5-exit.md` 작성: 목표/범위, H01–H12 매트릭스, 실제 통합 검증과 제품 실증, 운영 재현 단계/최소 권한·수동 승인·실패 복구·모델/API 비용 정책, 지원/미지원 목록, 남은 위험과 선행/후속 계획. 신규 UI 캡처는 합성 자료 및 비밀 제거. 블로그 인계용 핵심 설계 설명/도식/실증 수치/미실측 구분은 정제된 자료로만 준비. 지금 실제 블로그 이슈 등록/공개 및 main 배포는 하지 않는다.
7. 발견한 blocker는 숨기지 말고 FAIL/BLOCKED 후보 및 좁은 수정 제안·재검수 기준을 기록한다. 검증/문서 외 실제 Runtime 수정이 필요하면 독립 검수자의 별도 지시를 요청하고 범위를 확장하지 않는다. Phase 6 녹음/STT/파일·외부 관찰 수집 및 collector port 설계 입력 유지, 이번 작업에서 개발 금지. P7 원격 및 P8 고급 멀티모달도 유지.

## 독립 검수 기준 K01–K08

- K01: P5-00~09 최종 독립 판정, 정확 baseline/diff/실증 SHA, 이전 결함 해소 및 기존 계약/migrations/lock 경계 대조.
- K02: H01–H10 전체 matrix, 실제 통합 Runtime의 현재/과거 상태, 권한·소유권·CAS·경합·롤백·receipt replay 및 UI/복구본 차단 검증. 미실행 및 환경 제약을 행별 구분.
- K03: H11/H12 사용자 중계 실증과 독립 Git/test/prompt/bridge digest, 실제 제품 관측/검증기/사용자 단계 구분, 직접 MCP·자동 실행 미입증 명시. 합성 결과만으로 실제 제품을 주장하지 않음.
- K04: 최신 최종 검증 SHA의 양 원격 CI success, 실행/skip/실패·재시도 및 잠금 기반 환경 기록.
- K05: 운영자 재현 가이드, 지원 범위, 권한/실패/복구 정책 및 보안·비용·개인자료 경계. 실제 보호하지 못하는 외부 Git/파일/도구 부수효과 명시.
- K06: phase5-exit.md와 블로그용 정제 근거/도식, 미실측 항목, Phase 6 수집 설계 입력 및 후속 범위 유지. 개인·비밀·원문 세션 미포함.
- K07: 정확 구현/검증 SHA 및 CI 포함 `results/P5-10-<sha>.md` 등록, progress 갱신, CURRENT 유지. 새로운 개발을 시작하거나 스스로 reviewer PASS를 등록하지 않음.
- K08: 독립 최종 검수 PASS 이후 Phase 5 종료. 실제 블로그 포스팅 제출 및 P6 상세 설계/구현, main 배포는 별도 사용자 지시/승인까지 대기.

[인계 규칙](README.md). 이번 작업은 종료 검증과 문서 정리만 허용한다. P5-09 사용자 중계 실증은 반복 과금 없이 재사용한다.
