export const modelVersion = 1;
export const levels = ["L0 System", "L1 Layer", "L2 Component", "L3 Detail"];
export const modes = {
  structure: {
    title: "Structure",
    ko: "시스템 구조",
    icon: "◈",
    legend:
      "구조: 왼쪽은 사용 주체, 가운데는 서비스 경계, 오른쪽은 정본입니다. 계층은 책임별로 묶습니다.",
  },
  flow: {
    title: "Knowledge Flow",
    ko: "지식의 흐름",
    icon: "↝",
    legend:
      "데이터 흐름: 화살표는 입력이 다음 처리 단계에 전달되는 방향입니다.",
  },
  data: {
    title: "Data Model",
    ko: "데이터 모델",
    icon: "◇",
    legend:
      "참조 관계: 화살표는 레코드가 가리키는 대상입니다. 저장 테이블의 물리 배치를 뜻하지 않습니다.",
  },
  handoff: {
    title: "Task Handoff",
    ko: "작업 인계",
    icon: "⇄",
    legend:
      "상태 전이: 화살표는 권한·Revision·Lease 검증을 통과한 다음 단계입니다.",
  },
  capabilities: {
    title: "Capabilities",
    ko: "지원 범위",
    icon: "⊞",
    legend:
      "지원 상태: 구현됨은 로컬 기능을, 후속은 구현 예정 범위를 뜻합니다.",
  },
};

const rows = [
  [
    "actors",
    null,
    "사용자와 에이전트",
    "User & Agents",
    "사람이 승인하고 에이전트가 근거와 작업 결과를 제안합니다.",
    "연동 일부",
    "◉",
  ],
  [
    "system",
    null,
    "zae-vis 서비스",
    "Application Boundary",
    "원본 수집, 지식 검토, 작업 인계를 하나의 권한 경계 안에서 처리합니다.",
    "구현됨",
    "◈",
  ],
  [
    "store",
    null,
    "정본 저장소",
    "Canonical Store",
    "원본의 출처와 변경 이력을 SQLite에 보존하고 파일은 digest로 관리합니다.",
    "구현됨",
    "▤",
  ],
  [
    "presentation",
    "system",
    "표현",
    "Presentation",
    "사용자가 지식 구조와 구현 범위를 탐색합니다.",
    "구현됨",
    "▣",
  ],
  [
    "interface",
    "system",
    "에이전트 인터페이스",
    "Agent Interface",
    "로컬 HTTP에서 인증과 입력 검증을 적용합니다.",
    "구현됨",
    "⇄",
  ],
  [
    "application",
    "system",
    "명령 실행",
    "Application",
    "승인, 멱등 명령 및 작업 전이를 조율합니다.",
    "구현됨",
    "◈",
  ],
  [
    "domain",
    "system",
    "도메인",
    "Domain",
    "지식, 작업과 근거의 규칙 및 불변식을 정의합니다.",
    "구현됨",
    "◇",
  ],
  [
    "repository",
    "system",
    "저장소 계약",
    "Repository",
    "정본 읽기, 갱신과 트랜잭션 경계를 제공합니다.",
    "구현됨",
    "▤",
  ],
  [
    "infrastructure",
    "system",
    "인프라",
    "Infrastructure",
    "SQLite, 관리 파일, 백업 및 로컬 전달 상태를 보존합니다.",
    "구현됨",
    "▦",
  ],
  [
    "local-api",
    "actors",
    "로컬 사용자",
    "Local Principal",
    "현재 Grant가 있는 Workspace와 Project의 자료를 조회할 수 있습니다.",
    "구현됨",
    "◉",
  ],
  [
    "remote-agents",
    "actors",
    "외부 에이전트",
    "External Clients",
    "웹 ChatGPT, MCP 연결과 자동 Context 조립은 후속 단계입니다.",
    "후속",
    "◎",
  ],
  [
    "tables",
    "store",
    "SQLite 정본",
    "SQLite Canonical State",
    "원본 링크, 지식 Revision, Task, 명령과 전달 이력을 저장합니다.",
    "구현됨",
    "▤",
  ],
  [
    "objects",
    "store",
    "관리 파일",
    "Content-addressed Files",
    "원본 바이트는 SHA-256으로 확인하며 정본은 검증된 위치를 참조합니다.",
    "구현됨",
    "▥",
  ],
  [
    "taxonomy",
    "presentation",
    "지식 분류",
    "Taxonomy / Registry",
    "View와 버전이 있는 Type·Schema를 구분합니다.",
    "구현됨",
    "▦",
  ],
  [
    "explorer",
    "presentation",
    "탐색 화면",
    "Architecture Explorer",
    "같은 모델을 시스템, 계층, 구성 요소와 계약 수준에서 탐색합니다.",
    "구현됨",
    "◈",
  ],
  [
    "authorization",
    "interface",
    "인증과 권한",
    "Principal / Grant",
    "연결에서 Principal을 해석하고 현재 Scope의 권한을 확인합니다.",
    "구현됨",
    "◇",
  ],
  [
    "http",
    "interface",
    "로컬 HTTP",
    "Read / Write API",
    "Scoped 조회 및 명령을 /v2와 OpenAPI로 제공합니다.",
    "구현됨",
    "⇄",
  ],
  [
    "review",
    "application",
    "제안과 검토",
    "Proposal / Review",
    "원본을 바탕으로 작성한 후보와 사용자의 결정 이력을 고정합니다.",
    "구현됨",
    "✓",
  ],
  [
    "command",
    "application",
    "명령과 영수증",
    "Command / Receipt",
    "같은 요청을 재시도해도 최초 결과를 돌려주며 중복 갱신을 막습니다.",
    "구현됨",
    "↻",
  ],
  [
    "handoff",
    "application",
    "체크포인트와 인계",
    "Checkpoint / Handoff",
    "작업의 특정 Revision을 고정한 뒤 다음 담당자에게 인계합니다.",
    "구현됨",
    "⇄",
  ],
  [
    "evidence",
    "domain",
    "원본과 출처",
    "Evidence",
    "Event, Artifact Version과 SourceRef의 범위와 출처를 유지합니다.",
    "구현됨",
    "▱",
  ],
  [
    "knowledge",
    "domain",
    "정본 지식",
    "Knowledge",
    "승인된 변경을 불변 Revision으로 기록합니다.",
    "구현됨",
    "◇",
  ],
  [
    "tasks",
    "domain",
    "프로젝트와 작업",
    "Projects / Tasks",
    "Task의 현재 상태, 담당자, 다음 행동을 관리합니다.",
    "구현됨",
    "▣",
  ],
  [
    "revisions",
    "repository",
    "불변 이력",
    "Revision History",
    "현재 포인터를 갱신해도 이전 Revision과 근거는 남습니다.",
    "구현됨",
    "▤",
  ],
  [
    "outbox",
    "repository",
    "감사와 전달",
    "Audit / Outbox",
    "명령 이력과 로컬 전달 이벤트를 정본 변경과 함께 기록합니다.",
    "구현됨",
    "↗",
  ],
  [
    "backup",
    "infrastructure",
    "백업과 복구",
    "Backup / Restore",
    "검증한 SQLite와 관리 파일을 별도의 격리 디렉터리에 복구합니다.",
    "구현됨",
    "▦",
  ],
  [
    "package",
    "infrastructure",
    "선택적 전달",
    "Manual Package",
    "선택한 관리 Event와 Artifact Version을 로컬에서 교환합니다.",
    "구현됨",
    "▥",
  ],
  [
    "context",
    "infrastructure",
    "자동 문맥 구성",
    "Context Assembly",
    "필수 지식과 현재 작업 상태를 에이전트에 자동 제공하는 기능입니다.",
    "후속",
    "◎",
  ],
];

const details = {
  evidence: [
    [
      "event",
      "원본 이벤트",
      "Event",
      "id, scope, payload_hash. 같은 source identity와 hash는 재처리할 수 있습니다.",
      "GET /v2/workspaces/{id}/events/{event_id}",
      "합성 회의 기록을 원문 Event로 보존합니다.",
    ],
    [
      "artifact-version",
      "파일 버전",
      "ArtifactVersion",
      "artifact_id, digest, media_type. 파일 바이트와 메타데이터의 연결을 검증합니다.",
      "GET /v2/workspaces/{id}/artifact-versions/{version_id}",
      "합성 테스트 결과 문서의 고정 버전입니다.",
    ],
    [
      "source-ref",
      "출처 참조",
      "SourceRef",
      "Event 또는 Artifact Version 하나를 가리킵니다. 참조 유효성과 근거 검토는 별개입니다.",
      "GET /v2/workspaces/{id}/knowledge/{asset_id}",
      "후보가 회의 기록의 한 줄을 가리킵니다.",
    ],
  ],
  knowledge: [
    [
      "asset",
      "지식 자산",
      "KnowledgeAsset",
      "stable ID와 현재 Revision을 분리합니다. 승인과 현재 포인터 갱신은 원자적입니다.",
      "GET /v2/workspaces/{id}/knowledge",
      "합성 프로젝트의 회의 시작 시각을 보관합니다.",
    ],
    [
      "revision",
      "지식 리비전",
      "AssetRevision",
      "revision과 schema_version은 독립적입니다. 유효기간과 출처를 유지합니다.",
      "GET /v2/workspaces/{id}/knowledge/{asset_id}?revision=1",
      "같은 사실에 새로운 근거를 추가합니다.",
    ],
  ],
  review: [
    [
      "proposal",
      "제안",
      "Proposal",
      "pending → approved / rejected / conflict / withdrawn. Agent는 제안할 수 있습니다.",
      "POST /v2/workspaces/{id}/proposals",
      "Agent가 회의 기록으로부터 지식 후보를 제출합니다.",
    ],
    [
      "decision",
      "사용자 결정",
      "Review Decision",
      "인증된 USER와 승인 Grant가 필요합니다. 근거를 명시적으로 확인해야 verified가 됩니다.",
      "POST /v2/workspaces/{id}/proposals/{id}/review",
      "사용자가 원본과 후보를 비교한 뒤 승인합니다.",
    ],
  ],
  tasks: [
    [
      "project",
      "프로젝트 상태",
      "Project State",
      "objective, status, revision. 실제 작업 상태는 Task에서 조회합니다.",
      "GET /v2/workspaces/{id}/projects/{project_id}",
      "합성 릴리스 프로젝트를 열어봅니다.",
    ],
    [
      "task",
      "작업 상태",
      "Task State",
      "proposed → ready → in_progress → completed 또는 blocked/cancelled. Revision과 Fence를 확인합니다.",
      "GET /v2/workspaces/{id}/projects/{project_id}/tasks/{task_id}",
      "다음 행동은 테스트 결과 확인입니다.",
    ],
  ],
  handoff: [
    [
      "checkpoint",
      "체크포인트",
      "Checkpoint",
      "task_id와 실제 불변 task_revision, 다음 행동, 테스트 근거를 보존합니다.",
      "GET /v2/workspaces/{id}/projects/{project_id}/tasks/{task_id}/checkpoints/{checkpoint_id}",
      "Agent A가 변경 사항과 남은 검증을 기록합니다.",
    ],
    [
      "offer",
      "인계 제안",
      "Offer / Accept",
      "offered → accepted / rejected / expired / revoked. 수락 시 담당자·Lease·Fence·Revision을 함께 갱신합니다.",
      "POST /v2/workspaces/{id}/projects/{project_id}/tasks/{task_id}/handoffs/{offer_id}/accept",
      "Agent B가 유효한 인계를 받아 검증을 이어갑니다.",
    ],
  ],
  command: [
    [
      "receipt",
      "명령 영수증",
      "Command Receipt",
      "Actor, Scope, Operation, Key로 식별합니다. 같은 키에서 요청 내용이 바뀌면 충돌합니다.",
      "GET /v2/workspaces/{id}/receipts/{operation}/{key}",
      "응답이 끊겨도 같은 키로 결과를 복구합니다.",
    ],
  ],
  taxonomy: [
    [
      "schema",
      "유형과 스키마",
      "Type / Schema",
      "type_id와 schema_version을 조합합니다. Working은 일반 자산 Type이 아닙니다.",
      "GET /v2/taxonomy",
      "Semantic Fact v1의 문자열과 v2의 수치 표현을 비교합니다.",
    ],
  ],
};
export const nodes = Object.fromEntries(
  rows.map(([id, parent, title, en, text, status, icon]) => [
    id,
    {
      id,
      parent,
      title,
      en,
      text,
      status,
      icon,
      entities: [],
      api: null,
      example: null,
    },
  ]),
);
for (const [parent, entries] of Object.entries(details)) {
  nodes[parent].entities = entries.map((entry) => entry[0]);
  for (const [id, title, en, text, api, example] of entries) {
    nodes[id] = {
      id,
      parent,
      title,
      en,
      text,
      api,
      example,
      entities: [],
      status: nodes[parent].status,
      icon: nodes[parent].icon,
    };
  }
}
export const children = (id) =>
  Object.values(nodes).filter((node) => node.parent === id);
export const pathFor = (id) => {
  const path = [];
  for (let node = nodes[id]; node; node = nodes[node.parent])
    path.unshift(node.id);
  return path;
};
const modeGroups = {
  flow: [["evidence", "review", "knowledge", "context"]],
  data: [
    ["asset", "revision", "source-ref"],
    ["artifact-version", "event"],
  ],
  handoff: [["task", "checkpoint", "offer"]],
  capabilities: [
    ["local-api", "backup", "package"],
    ["remote-agents", "context"],
  ],
};
export function graphRows(mode, trail) {
  if (trail.length && trail.at(-1) !== "system") {
    const items = children(trail.at(-1));
    return [items.length ? items.map((node) => node.id) : [trail.at(-1)]];
  }
  if (trail.length === 0 && modeGroups[mode]) return modeGroups[mode];
  return trail.length
    ? [
        ["presentation", "interface", "application"],
        ["infrastructure", "repository", "domain"],
      ]
    : [["actors", "system", "store"]];
}
export const edges = {
  structure: {
    "actors/system": "요청",
    "system/store": "저장",
    "presentation/interface": "호출",
    "interface/application": "의존",
    "infrastructure/repository": "구현",
    "repository/domain": "의존",
  },
  flow: {
    "evidence/review": "후보 제출",
    "review/knowledge": "사용자 승인",
    "knowledge/context": "문맥 공급 · 후속",
  },
  data: {
    "asset/revision": "현재 포인터",
    "revision/source-ref": "근거",
    "artifact-version/event": "",
  },
  handoff: {
    "task/checkpoint": "스냅샷 저장",
    "checkpoint/offer": "제안 · 수락",
  },
};

export const viewText = {
  semantic: [
    "사실과 개념",
    "최근 확인한 작업실 온도를 기억합니다.",
    "Event·문서에서 명시적인 사실을 추출합니다.",
    "값이나 근거가 바뀌면 새 Revision으로 승인합니다.",
    "Knowledge 조회 · 구현됨",
  ],
  episodic: [
    "경험과 기록",
    "지난 테스트에서 어떤 문제가 있었는지 되짚습니다.",
    "이벤트와 결과를 묶고 관련 프로젝트를 참조합니다.",
    "원본을 남기고 새 기록이나 정정 Revision을 추가합니다.",
    "Knowledge 조회 · 구현됨",
  ],
  procedural: [
    "절차와 규칙",
    "배포 전 수행할 체크리스트를 저장합니다.",
    "문서의 지시를 근거로 검토하되 사용자 승인으로 적용합니다.",
    "적용 범위, 우선순위와 변경 이력을 관리합니다.",
    "Knowledge 조회 · 구현됨",
  ],
  project: [
    "프로젝트 지식",
    "설계 결정과 채택 이유를 기록합니다.",
    "결정 문서와 결과 Artifact를 근거로 참조합니다.",
    "새 결정이나 정정 Revision을 남깁니다.",
    "Project와 Knowledge 조회 · 구현됨",
  ],
  knowledge_base: [
    "자료와 도구",
    "실험 결과 파일의 특정 버전을 찾아봅니다.",
    "Artifact Version과 관련 설명 자산을 연결합니다.",
    "자료가 바뀌면 새 파일 버전을 추가합니다.",
    "Artifact Version 조회 · 구현됨",
  ],
  working: [
    "현재 작업 상태",
    "Agent B가 마지막 체크포인트부터 작업을 이어갑니다.",
    "Task·Checkpoint·Handoff를 직접 조회합니다.",
    "Revision·Fence로 작업 상태를 갱신합니다.",
    "Task 조회 · 구현됨",
  ],
};
