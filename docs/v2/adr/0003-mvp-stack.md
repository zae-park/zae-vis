# ADR-0003 — MVP 실행 스택 및 배치

상태: 백엔드 및 신규 서버 경로 선택은 ADR-0004로 대체됨. 아래는 역사적 결정이며 SQLite/Flutter/headless 배치의 초기 기준은 유지. UI 비교 벤치마크는 미실행이며 실측 후 변경 가능.

- (대체됨) TypeScript / Node 24: 현재 CI 및 SDK, 서버/CLI 경험을 활용하되 새 v2 domain/application/infrastructure 경계를 별도 구축한다. Python은 모델/ML worker의 선택적 어댑터로 활용한다.
- SQLite (single authoritative service), 파일 artifact store: 기존 spike를 포함한 Node 24 3 OS CI 성공. PostgreSQL은 다중 writer/HA 또는 측정된 경합 요구에서 재검토. SQLite 동기 호출은 짧은 트랜잭션으로 제한하고 필요시 worker로 이동.
- Flutter 우선: 현 desktop/web 빌드 및 다중 플랫폼 테스트 기준선이 존재한다. v2 화면은 새로 작성 가능. Architecture diagram의 semantic zoom과 접근성 PoC를 Phase 1에서 검증한다. 웹 중심 React 대안은 Flutter가 핵심 UX를 충족하지 못할 경우 비교. 기존 UI 호환은 선택 이유가 아니다.
- 배치: headless service + UI/CLI/agent adapters. 로컬 개발과 상시 원격 단일 서버를 동일 서비스 계약으로 지원. 운영 호스팅 사업자 및 비용은 미선정; 인터넷 공개 전 인증/권한/HTTPS 검증. 로컬 앱 종료 후 상시 접근은 별도 켜진 서버 필요.
- (서버 경로 대체됨) v2 코드 후보: server/src/v2/{domain,application,ports,infrastructure,interfaces}; app/lib/v2; shared architecture/taxonomy metadata via versioned API or generated bundle. 의존성 방향 테스트. 기존 writer와 v2 data directory 격리. Phase 1 중 레거시 제거 여부는 실측 후 결정.

근거: dev 6721ac64 CI run 46176054083, dev 6e27d43f push CI run 46178025860 success. 별도 React/Python/PostgreSQL 비교 성능 측정이나 실제 클라우드 배치 없음. 이 선택은 초기 구현 복잡성을 줄이는 가역적 결정이지 최적 성능을 증명한 결론이 아니다.
