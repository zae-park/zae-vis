# 로컬 모델 서버 제공자 — 참고 구현

2027-01-01 · 브랜치 `feat/local-model-provider` · 이슈 [#7](https://github.com/zae-park/zae-vis/issues/7)(B2)

별도 세션의 구현이 참고할 수 있게 먼저 만든 **참고 구현**이다. `dev`에는 합치지 않는다. DB, migration, 공개 계약, 미리보기 경로는 바꾸지 않았다.

## 무엇을 만들었나

`backend/src/zaevis/adapters/providers/local_http.py`

- `LocalModelProvider`: `ports/llm.Provider`의 구현이다. 이 컴퓨터에서 도는 OpenAI 호환 Chat Completions 서버를 지식 후보 추출에 쓴다. Ollama, LM Studio, llama.cpp server, vLLM이 모두 이 API를 낸다. 기존 `LLMExtraction(provider)`에 그대로 끼운다.
- `LocalEndpoint.parse(base_url)`: `http://127.0.0.1:11434/v1` 같은 주소를 검사한다. 예: Ollama는 `http://localhost:11434/v1`, LM Studio는 `http://localhost:1234/v1`.
- `list_models(endpoint, checkpoint)`: 서버가 가진 모델 이름(`GET /models`)을 돌려준다. 설정 화면에서 고르게 할 때 쓴다.

## 경계

- **이 컴퓨터만**: 주소는 루프백 IP 리터럴이어야 한다(127.0.0.0/8, ::1). `localhost`는 127.0.0.1로 바꾼다. 다른 이름은 hosts 파일로 다른 곳을 가리킬 수 있어서 거절한다. `http`만, 포트 필수, 사용자 정보·쿼리·`..` 경로는 거절한다. 원격 제공자로 보내는 것은 데이터 전달 동의 흐름이 있어야 하므로 이번 범위가 아니다.
- **기존 오프라인 경계 유지**: `adapters/providers/offline.py`와 `infrastructure/llm_preview.OfflineFixture`(메모리 제공자만 허용)는 그대로다. 새 제공자는 별도 모듈이고 미리보기 경로에 연결하지 않았다.
- **네트워크**: `http.client`를 직접 쓴다. 환경 변수 프록시를 따르지 않고 리디렉션도 따르지 않는다(3xx는 오류).
- **응답 검증**: 크기 상한이 있다(봉투 256KiB, 내용은 `MAX_OUTPUT` 64KiB). `Content-Length`가 상한을 넘으면 읽지 않는다. `application/json`만 받는다.
  - 우리가 쓰는 필드(`choices[].message.content`, `finish_reason`)는 엄격하게 검사하고, 서버가 덧붙이는 필드(id, usage, logprobs 등)는 무시한다.
  - 선택지는 정확히 하나여야 한다. `finish_reason`이 `stop`이 아니면(예: `length`로 잘림) 해석하지 않고 거절한다(`TRUNCATED`).
- **오류는 짧은 코드만**: `UNAVAILABLE`, `HTTP_<status>`, `NOT_JSON`, `OVERSIZE`, `INVALID_RESPONSE`, `TRUNCATED`. 서버 응답 본문은 입력을 인용할 수 있어서 오류에 옮기지 않는다. 추출 서비스에서는 `ADAPTER_FAILURE`로 나타난다.
- **취소와 마감**: 요청은 작업 스레드에서 보내고, 호출자의 `checkpoint()`(`LLMExtraction`의 30초 마감과 취소 포함)를 50ms마다 부른다. 취소되면 소켓을 끊고 바로 돌아온다. 소켓 시간 제한(`timeout_seconds`, 기본 60초, 최대 300초)도 따로 건다.
- 요청 본문: `model`, `stream: false`, `temperature: 0`, `response_format: json_object`, system(기존 추출 지시)과 user(원문을 데이터로). 모델이 `response_format`을 무시해도, 출력 검증은 기존 `LLMExtraction`이 한다.

## 검증

- `backend/tests/test_local_model_provider.py` 15개. 실제 `http.server`를 127.0.0.1에 띄워 OpenAI 호환 서버를 흉내 낸다.
  - 정상 왕복과 요청 모양, 서버가 덧붙인 필드 무시
  - 잘린 답, 선택지 둘, HTML, 리디렉션, 500, 큰 본문, 크기를 속인 헤더, 깨진 JSON
  - 취소(느린 서버를 1.5초 안에 끊음), 소켓 시간 초과, 아무것도 안 듣는 포트
  - 모델 목록, 설정 검사
- **기존 추출 서비스와의 통합**: 실제 SQLite와 관리 파일(`test_extraction.Runtime`)에서 `LLMExtraction(LocalModelProvider)`로 후보 하나가 만들어지는지, 서버 오류가 `ADAPTER_FAILURE`로 나오는지 확인한다.
- 로컬 전체 백엔드 1,002 passed / 10 skipped(Linux, Python 3.13), Ruff·Pyright 0건.

## 확인하지 못한 것

- 실제 Ollama·LM Studio와 실제 모델의 출력 품질. 한국어 회의 메모에서 사실 후보를 얼마나 정확히 뽑는지는 평가하지 않았다(이슈 #7 B7의 평가 세트와 함께 해야 한다).
- 모델마다 `response_format: json_object` 지원이 다르다. 지원하지 않는 서버에서 오류가 나는지 무시되는지는 실측해야 한다.

## 남은 일 (연결 단계에서)

1. 설정에 "로컬 모델 제공자"(주소, 모델 이름)를 저장하고, `list_models`로 고르게 한다.
2. 추출 실행 경로에 연결한다. 어떤 Event를 로컬 모델로 보낼지는 기존 추출 요청과 사용자 승인 흐름을 그대로 따른다.
3. 원격 OpenAI 호환 제공자는 별도 동의(무엇이 어디로 가는지 표시)와 키 보관 방식을 정한 뒤 같은 코드에 `https` 경로를 추가한다.
4. 제공자 이름과 모델을 추출 결과의 처리 판(processor version)에 기록해, 같은 원문이라도 모델이 바뀌면 다른 결과로 구분한다.
