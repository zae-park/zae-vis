# ADR-0004 — Python 백엔드 확정

상태: 채택 (사용자 결정, 2026-11-29). ADR-0003의 Node/TypeScript 백엔드 선택을 대체한다. 기존 목표 계층 구조는 유지한다.

## 이유
초기 zae-vis는 AI/지식 추출/개념 진화 알고리즘의 실험 및 확장성이 주요 요구다. Python 생태계와 직접 통합하는 이점이 기존 Node 재사용보다 중요하다. 성능 비교 벤치마크에 따른 결론은 아니다.

## 초기 스택
Python 3.12+ (Phase 1에서 CI 3.12/3.13 호환 확인 후 지원 범위 고정), uv, FastAPI/ASGI, Pydantic v2, JSON Schema Draft 2020-12, SQLAlchemy 2, Alembic, SQLite + 파일 artifact, Python MCP SDK(Phase 3), pytest, Ruff, Pyright strict. Hypothesis는 상태/마이그레이션 property test 도입 시 추가. Frontend는 Flutter 우선 가역적 기준안; semantic zoom 실제 PoC를 Phase 1에서 검증. TypeScript는 필요시 웹 UI에서 사용 가능. 신규 Python 백엔드는 backend/src/zaevis/{domain,application,ports,infrastructure,interfaces}, backend/tests에 별도 구축. 기존 server/ 및 data directory는 당장 삭제하지 않는다. Domain은 framework/ORM/LLM SDK에 의존하지 않는다.

## 안정성/성능
정적 타입 검사와 runtime schema validation 및 DB constraints는 보완 관계다. JIT/AOT는 정적 타입 또는 Rust 수준 메모리 안전성을 자동 보장하지 않는다. GC/자원 해제/입력 제한/worker isolation과 테스트를 적용한다. I/O는 ASGI/async 또는 bounded worker; SQLite write는 짧은 단일 서비스 트랜잭션. CPU 병목은 프로파일링 후 NumPy/Numba/Cython/mypyc 또는 Rust/PyO3; 모델은 PyTorch 및 선택적 torch.compile. Nuitka 등 배포 방식은 실제 플랫폼 검증 후 결정한다. Native extension 및 컴파일 최적화는 초기 필수 의존성 아님.

## 실증
Phase 0 격리 환경 Python 3.13.5에서 pytest 3개 통과: Pydantic strict package JSON roundtrip, JSON Schema v1→v2 read view, SQLAlchemy/SQLite synthetic import replay/rollback/CAS/backup. 실제 FastAPI/MCP/Alembic 서비스, Pyright, 병렬 성능, 실제 기존 worklog, 사용자 UI는 미검증. Phase 1 CI 및 구현으로 검증한다. Node 24 CI는 레거시 기준선이지 신규 Python 서비스 검증이 아니다.
