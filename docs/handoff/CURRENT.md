# P2-08 · LLM 추출 어댑터와 평가

상태 **설계 등록 · 구현 대기**. [P2-07 독립 검수 PASS](reviews/P2-07-ff02409.md) 이후 기준 dev `ca7195ad809659cd09934c42555f66bf25d03a63`. [초기 지시](tasks/P2-08-initial.md)와 [ADR-0018](../v2/adr/0018-llm-extraction-evaluation.md)을 함께 적용한다. 실제 구현 전 최신 dev와 기존 결과를 대조한다.

## 작업 순서와 완료 조건

첫 작업은 **P2-08a**다. 아래 여섯 단위는 같은 P2-08에 속한다. 각 단위의 결과와 검토 근거를 구분한다. 모든 단계에서 외부 호출을 차단한다.

| 단위 | 선행 | 산출물과 통과 기준 |
|---|---|---|
| a · 제공자 계약 | P2-07 | backend/src/zaevis/ports/llm.py, adapters/providers 및 tests/test_llm_provider.py. 불변 입력·응답, 결정론적 Fake, 실패·지연·취소 대역을 만든다. 요청에 허용된 필드만 있고 파일·네트워크·명령 접근이 없음을 검증한다. |
| b · 구조화 추출 | a | LLMExtraction을 기존 ExtractionPort에 주입한다. 엄격한 JSON과 semantic.fact v2 검증, 전체 폐기, 안정된 정렬·중복 제거를 시험한다. 기존 수동 어댑터와 fingerprint 계약을 유지한다. |
| c · 근거와 사용자 검토 | b | 고유 인용의 바이트 범위와 해시를 원본에서 계산한다. READ·계보·효력 검사, 기존 ValidationService와 검토 화면을 연결한다. 자연어 보류와 수동 배치의 명시적 승인 경로를 실제 HTTP·Chromium에서 확인한다. |
| d · 합성 평가 | c | backend/tests/fixtures/llm 및 tests/test_llm_evaluation.py에 8개 범주 최소 24건과 별도 실패 사례를 둔다. 버전별 JSON 보고서, 분모, 중복·누락·보류·충돌 판정을 고정 기대값과 비교한다. |
| e · 정책 검증 | a–d | 기본 비활성화, 외부 전송 차단, 호출 중 철회·권한 회수, 문서 내 지시 무시, 비공개 로그와 쓰기 부재를 검증한다. 허용되지 않은 요청은 제공자 호출 0건이어야 한다. |
| f · 호환성 비교 | e | OpenAI 호환 코덱과 메모리 전송기로 정상·오류 응답 계약을 시험한다. 동일 gold로 고정 응답 두 세트의 차이를 보고한다. 실제 제공자 품질 비교와 운영 활성화는 별도 승인 후 진행한다. |

## 인계

backend에서 Python 3.12와 3.13 각각 `uv sync --locked`, `uv run --locked ruff check src tests`, `uv run --locked pyright`, `uv run --locked pytest`를 실행한다. wheel 정적 파일 검사, `bash tests/browser/check.sh <출력 경로>`, server의 `npm test`와 정확한 구현 SHA의 python-v2 및 ci를 확인한다. 평가 fixture와 가짜 응답만 사용한다.

[인계 규칙](README.md)에 따라 progress와 구현을 dev에 기록한 뒤 results/P2-08-<구현 SHA 앞 7자>.md에 기준·구현 SHA, 변경 경로, 테스트, CI 링크, 한계와 미실행 범위를 남긴다. 자동 정본 승인·권한 변경, 실제 사용자 데이터, 외부 모델 호출, main 변경은 제외한다. 독립 검수 전 P2-09와 Phase 2 종료로 넘어가지 않는다.
