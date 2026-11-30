import {
  children,
  edges,
  graphRows,
  levels,
  modelVersion,
  modes,
  nodes,
  pathFor,
  viewText,
} from "./model.js";

const el = (tag, text, klass) => {
  const item = document.createElement(tag);
  if (text) item.textContent = text;
  if (klass) item.className = klass;
  return item;
};
const $ = (id) => document.getElementById(id);
const button = (text, fn, klass) => {
  const item = el("button", text, klass);
  item.type = "button";
  item.addEventListener("click", fn);
  return item;
};
const fetchOptions = () => ({
  headers: { Authorization: `Bearer ${token}` },
  cache: "no-store",
});
const graph = $("canvas");
const lookup = $("lookup");
const dialog = $("connect-dialog");
const connect = $("connect-form");
const modeButtons = {};
let mode = "structure",
  trail = [],
  selected = "system",
  zoom = 1,
  token = "";
let inspector = true,
  history = [],
  snapshot = null,
  registry = null,
  generation = 0,
  inspectorRevision = 0;

function initial() {
  const query = new URLSearchParams(location.search);
  mode = Object.hasOwn(modes, query.get("mode"))
    ? query.get("mode")
    : "structure";
  const node = query.get("node");
  const group = query.get("group");
  selected = Object.hasOwn(nodes, node) ? node : "system";
  trail = Object.hasOwn(nodes, group) ? pathFor(group) : [];
  if (!group && Object.hasOwn(nodes, node) && query.has("node"))
    trail = pathFor(node).slice(0, -1);
  if (group && group !== "root" && !Object.hasOwn(nodes, group)) trail = [];
}
function url() {
  const target = new URL(location.href);
  target.searchParams.set("mode", mode);
  target.searchParams.set("node", selected);
  target.searchParams.set("group", trail.at(-1) ?? "root");
  return target;
}
function change(update, focusNode = false) {
  history.push({ mode, trail: [...trail], selected });
  update();
  window.history.replaceState(null, "", url());
  render();
  if (focusNode)
    document.querySelector(`[data-node="${selected}"] .node-button`)?.focus();
}
function openInspector(shouldScroll = false) {
  inspector = true;
  renderInspector();
  if (shouldScroll && matchMedia("(max-width:940px)").matches) {
    $("inspector").scrollIntoView({ block: "nearest" });
    $("inspector-close").focus();
  }
}
function choose(id, fromSearch = false) {
  change(() => {
    selected = id;
    inspector = true;
    if (fromSearch) trail = pathFor(id).slice(0, -1);
  }, true);
}
function drill(id) {
  change(() => {
    trail = pathFor(id);
    selected = children(id)[0]?.id ?? id;
    zoom = 1;
  }, true);
}
function back() {
  if (history.length) {
    ({ mode, trail, selected } = history.pop());
  } else if (trail.length) {
    selected = trail.at(-1);
    trail = trail.slice(0, -1);
  } else return;
  zoom = 1;
  window.history.replaceState(null, "", url());
  render();
  document.querySelector(`[data-node="${selected}"] .node-button`)?.focus();
}
function renderTrail() {
  const nav = $("breadcrumbs");
  nav.replaceChildren(
    button("시스템", () =>
      change(() => {
        trail = [];
        selected = "system";
        zoom = 1;
      }, true),
    ),
  );
  for (const [index, id] of trail.entries()) {
    nav.append(
      el("span", "/"),
      button(nodes[id].title, () =>
        change(() => {
          trail = trail.slice(0, index + 1);
          selected = children(id)[0]?.id ?? id;
          zoom = 1;
        }, true),
      ),
    );
  }
  $("back").disabled = !history.length && !trail.length;
}
function highlights(query) {
  return Object.values(nodes).filter((node) =>
    [node.id, node.title, node.en, node.text].some((value) =>
      value.toLocaleLowerCase().includes(query),
    ),
  );
}
function renderGraph() {
  const depth = Math.min(trail.length, 3);
  const stage = el("div", levels[depth], "stage-label");
  stage.setAttribute("aria-live", "polite");
  const rows = el("div", null, "graph");
  const query = $("search").value.trim().toLocaleLowerCase();
  const hits = query
    ? new Set(highlights(query).map((node) => node.id))
    : new Set();
  for (const row of graphRows(mode, trail)) {
    const line = el("div", null, "graph-row");
    for (const [index, id] of row.entries()) {
      if (index) {
        const label = edges[mode]?.[`${row[index - 1]}/${id}`];
        if (label) {
          const arrow = el("div", null, "edge");
          arrow.append(el("span", "→"), el("span", label));
          arrow.firstChild.setAttribute("aria-hidden", "true");
          line.append(arrow);
        }
      }
      const node = nodes[id];
      const tile = el(
        "article",
        null,
        `node${selected === id ? " selected" : ""}${hits.has(id) ? " match" : ""}`,
      );
      tile.dataset.node = id;
      const select = button(null, () => choose(id), "node-button");
      select.setAttribute("aria-pressed", selected === id);
      const head = el("span", null, "node-head");
      const symbol = el("span", node.icon, "node-icon");
      symbol.setAttribute("aria-hidden", "true");
      head.append(symbol);
      if (node.status !== "구현됨" || mode === "capabilities")
        head.append(
          el(
            "span",
            node.status,
            `chip ${node.status !== "구현됨" ? "partial" : ""}`,
          ),
        );
      select.append(
        head,
        el("span", node.title, "node-name"),
        el("span", node.en, "node-en"),
        el("span", node.text, "node-text"),
      );
      tile.append(select);
      if (children(id).length)
        tile.append(button("상세 보기 →", () => drill(id), "drill"));
      line.append(tile);
    }
    rows.append(line);
  }
  graph.replaceChildren(stage, rows);
  graph.style.zoom = zoom;
  $("zoom").textContent = zoom === 1 ? "＋" : `${Math.round(zoom * 100)}%`;
}
function renderInspector() {
  const panel = $("inspector");
  panel.hidden = !inspector;
  $("explore-grid").classList.toggle("no-inspector", !inspector);
  $("inspector-open").setAttribute("aria-expanded", inspector);
  const node = nodes[selected];
  const heading = el("div", null, "inspect-heading");
  const icon = el("span", node.icon, "node-icon");
  icon.setAttribute("aria-hidden", "true");
  const title = el("div");
  title.append(el("h4", node.title), el("p", node.en));
  heading.append(icon, title);
  const list = el("dl", null, "inspect-list");
  const level = Math.min(pathFor(node.id).length - 1, 3);
  const entries = [
    ["ID", node.id],
    ["상태", node.status],
    ["단계", levels[level]],
    ["상위", nodes[node.parent]?.title ?? "System"],
    [
      "하위",
      children(node.id)
        .map((child) => child.en)
        .join(", ") || "없음",
    ],
    [
      "Entity",
      node.entities.map((id) => nodes[id].en).join(", ") ||
        (level === 3 ? node.en : "하위 노드에서 확인"),
    ],
    [
      "버전",
      node.id === "schema"
        ? "Registry에서 Type별 확인"
        : `Architecture v${modelVersion}`,
    ],
    [
      "API",
      node.api ??
        (node.entities.length ? "하위 계약에서 확인" : "직접 호출 계약 없음"),
    ],
  ];
  for (const [key, value] of entries) {
    const row = el("div");
    row.append(el("dt", key), el("dd", value));
    list.append(row);
  }
  const example = el("div", null, "example");
  example.append(
    el("strong", "합성 예시"),
    document.createTextNode(
      node.example ??
        "회의 준비 기록에서 검증할 근거와 다음 행동을 확인합니다.",
    ),
  );
  $("inspector-body").replaceChildren(
    heading,
    el("p", node.text, "inspect-summary"),
    list,
    example,
  );
}
function render() {
  for (const [name, item] of Object.entries(modeButtons))
    item.setAttribute("aria-pressed", name === mode);
  $("section-title").textContent = modes[mode].ko;
  $("section-desc").textContent = modes[mode].title;
  $("legend").textContent =
    mode === "structure" && trail.at(-1) === "system"
      ? "계층 관계: 호출은 인터페이스 진입, 의존은 코드 의존 방향, 구현은 바깥 계층이 따르는 계약을 나타냅니다."
      : modes[mode].legend;
  renderTrail();
  renderGraph();
  renderInspector();
}
for (const [name, info] of Object.entries(modes)) {
  const item = button(
    null,
    () =>
      change(() => {
        mode = name;
      }),
    "mode",
  );
  const symbol = el("span", info.icon, "symbol");
  symbol.setAttribute("aria-hidden", "true");
  const label = el("span", info.title);
  label.append(el("small", info.ko));
  item.append(symbol, label);
  $("modes").append(item);
  modeButtons[name] = item;
}
$("back").addEventListener("click", back);
$("reset").addEventListener("click", () =>
  change(() => {
    mode = "structure";
    selected = "system";
    trail = [];
    zoom = 1;
    inspector = true;
  }),
);
$("fit").addEventListener("click", () => {
  zoom = 1;
  renderGraph();
  $("canvas-scroll").scrollTo(0, 0);
});
$("zoom").addEventListener("click", () => {
  zoom = zoom >= 1.5 ? 1 : zoom + 0.25;
  renderGraph();
});
$("inspector-open").addEventListener("click", () => openInspector(true));
$("inspector-close").addEventListener("click", () => {
  inspector = false;
  renderInspector();
  $("inspector-open").focus();
});
document.addEventListener("keydown", (event) => {
  if (event.altKey && event.key === "ArrowLeft" && !dialog.open) {
    event.preventDefault();
    back();
  }
  if (event.key === "Escape" && !dialog.open) $("search-results").hidden = true;
});
$("search").addEventListener("input", () => {
  const query = $("search").value.trim().toLocaleLowerCase();
  const target = $("search-results");
  const rank = (node) =>
    [node.id, node.en, node.title].some(
      (value) => value.toLocaleLowerCase() === query,
    )
      ? 0
      : 1;
  const matches = query
    ? highlights(query)
        .sort((a, b) => rank(a) - rank(b))
        .slice(0, 12)
    : [];
  target.replaceChildren(
    ...matches.map((node) =>
      button(`${node.title} · ${node.en}`, () => {
        target.hidden = true;
        choose(node.id, true);
      }),
    ),
  );
  if (query && !matches.length) target.append(el("p", "일치하는 노드 없음"));
  target.hidden = !query;
  renderGraph();
});
$("search").addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === "ArrowDown") {
    event.preventDefault();
    $("search-results").querySelector("button")?.focus();
  }
});

function renderTaxonomy() {
  const target = $("taxonomy-grid");
  if (!registry?.views?.length) {
    target.replaceChildren(el("p", "표시할 Registry View가 없습니다."));
    return;
  }
  const cards = registry.views.map((view) => {
    const text = viewText[view.id] ?? [
      view.label,
      "등록된 View 예시를 준비 중입니다.",
      "Registry 참조",
      "버전에 따라 갱신",
      "설명 준비 중",
    ];
    const card = el("article", null, "tax-card");
    const title = el("h3");
    const icon = el("span", view.id === "working" ? "▣" : "◇", "node-icon");
    icon.setAttribute("aria-hidden", "true");
    title.append(
      icon,
      el("span", view.id === "knowledge_base" ? "Knowledge" : view.label),
    );
    const details = el("details");
    const types = (registry.types ?? []).filter((type) =>
      type.facets.includes(view.id),
    );
    const list = el("ul");
    for (const item of text.slice(2)) list.append(el("li", item));
    for (const type of types)
      list.append(el("li", `${type.type_id} · Schema v${type.schema_version}`));
    details.append(
      el(
        "summary",
        view.id === "working" ? "작업 상태 계약" : "관계 · 수명 · Type 보기",
      ),
      list,
    );
    card.dataset.view = view.id;
    card.append(
      title,
      el("p", text[0]),
      el("p", `합성 예시 · ${text[1]}`),
      details,
    );
    return card;
  });
  target.replaceChildren(...cards);
}
function connectionState(text) {
  $("registry-status").textContent = text;
  $("connection-label").textContent = text;
}
async function fixture() {
  const version = generation;
  try {
    const response = await fetch("./taxonomy.json");
    if (!response.ok) throw Error();
    snapshot = await response.json();
    if (token || (version !== generation && registry)) return;
    registry = snapshot;
    renderTaxonomy();
  } catch {
    if (version === generation && !token)
      connectionState("합성 Registry 불러오기 실패");
  }
}
function activate() {
  connect.reset();
  dialog.showModal();
}
$("connect-open").addEventListener("click", activate);
$("top-connect").addEventListener("click", activate);
$("connect-cancel").addEventListener("click", () => dialog.close());
$("disconnect").addEventListener("click", () => {
  generation++;
  token = "";
  registry = snapshot;
  connectionState("합성 Registry");
  renderTaxonomy();
  $("live-result").replaceChildren();
  lookup.reset();
  updateFields();
  $("project-options").replaceChildren();
  dialog.close();
});
connect.addEventListener("submit", async (event) => {
  event.preventDefault();
  token = String(new FormData(connect).get("token"));
  connect.reset();
  dialog.close();
  const current = ++generation;
  $("live-result").replaceChildren();
  lookup.reset();
  updateFields();
  $("project-options").replaceChildren();
  const selection = inspectorRevision;
  connectionState("API 불러오는 중");
  try {
    const response = await fetch("/v2/taxonomy", fetchOptions());
    if (current !== generation) return;
    if (response.status === 401 || response.status === 403) {
      token = "";
      registry = snapshot;
      connectionState("권한 부족 · 합성 예시");
      renderTaxonomy();
      return;
    }
    if (!response.ok) throw Error();
    const data = await response.json();
    if (current !== generation) return;
    registry = data;
    connectionState(
      registry.views?.length
        ? `정본 Registry v${registry.revision}`
        : "정본 Registry · 비어 있음",
    );
    renderTaxonomy();
    const workspaces = await fetch("/v2/workspaces", fetchOptions());
    if (current === generation && workspaces.ok) {
      const { items } = await workspaces.json();
      if (
        current === generation &&
        selection === inspectorRevision &&
        items.length === 1
      )
        lookup.elements.namedItem("workspace").value = items[0].id;
    }
  } catch {
    if (current === generation) {
      token = "";
      registry = snapshot;
      connectionState("연결 실패 · 합성 예시");
      renderTaxonomy();
    }
  }
});

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
function invalidateLookup() {
  inspectorRevision++;
  $("live-result").replaceChildren();
}
function lookupVersion() {
  const connection = generation;
  const selection = ++inspectorRevision;
  return () => generation === connection && inspectorRevision === selection;
}
function updateFields() {
  const resource = lookup.elements.namedItem("resource").value;
  const visible = {
    project: resource !== "workspace",
    task: ["task", "checkpoint"].includes(resource),
    id: ["knowledge", "checkpoint", "event", "artifact"].includes(resource),
    revision: ["knowledge", "task"].includes(resource),
  };
  for (const label of lookup.querySelectorAll("[data-field]"))
    label.hidden = !visible[label.dataset.field];
  invalidateLookup();
}
lookup.elements.namedItem("resource").addEventListener("change", updateFields);
lookup.addEventListener("input", (event) => {
  invalidateLookup();
  if (event.target.name === "workspace") {
    $("project-options").replaceChildren();
    lookup.elements.namedItem("project").value = "";
  }
});
$("load-projects").addEventListener("click", async () => {
  const result = $("live-result");
  const workspace = lookup.elements.namedItem("workspace").value;
  const isCurrent = lookupVersion();
  if (!token || !uuid.test(workspace)) {
    result.textContent = "API 연결과 Workspace ID가 필요합니다.";
    return;
  }
  result.textContent = "프로젝트 불러오는 중";
  try {
    const reply = await fetch(
      `/v2/workspaces/${workspace}/projects?limit=25`,
      fetchOptions(),
    );
    if (!isCurrent()) return;
    if (reply.status === 401 || reply.status === 403) {
      result.textContent = "권한 부족 · 목록에 접근할 수 없습니다.";
      return;
    }
    if (!reply.ok) throw Error();
    const { items, next } = await reply.json();
    if (!isCurrent()) return;
    $("project-options").replaceChildren(
      ...items.map((project) => {
        const option = el("option", project.objective);
        option.value = project.scope.project_id;
        return option;
      }),
    );
    result.textContent = items.length
      ? next
        ? "처음 25개 프로젝트를 표시합니다."
        : "Project ID를 선택하세요."
      : "조회할 프로젝트가 없습니다.";
    if (items.length === 1)
      lookup.elements.namedItem("project").value = items[0].scope.project_id;
  } catch {
    if (isCurrent())
      result.textContent = "프로젝트 목록에 연결하지 못했습니다.";
  }
});
lookup.addEventListener("submit", async (event) => {
  event.preventDefault();
  const result = $("live-result");
  const isCurrent = lookupVersion();
  if (!token) {
    result.textContent = "로컬 API 연결이 필요합니다.";
    return;
  }
  const data = new FormData(lookup);
  const [resource, workspace, project, task, id, revision] = [
    "resource",
    "workspace",
    "project",
    "task",
    "id",
    "revision",
  ].map((key) => data.get(key));
  if (
    !uuid.test(workspace) ||
    (project && resource !== "workspace" && !uuid.test(project))
  ) {
    result.textContent = "Workspace 및 Project ID를 확인하세요.";
    return;
  }
  let path = `/v2/workspaces/${workspace}`;
  const query = new URLSearchParams();
  if (["project", "task", "checkpoint"].includes(resource)) {
    if (!uuid.test(project)) {
      result.textContent = "Project ID가 필요합니다.";
      return;
    }
    path += `/projects/${project}`;
  } else if (resource !== "workspace" && project)
    query.set("project_id", project);
  if (["task", "checkpoint"].includes(resource)) {
    if (!uuid.test(task)) {
      result.textContent = "Task ID가 필요합니다.";
      return;
    }
    path += `/tasks/${task}`;
  }
  if (["knowledge", "checkpoint", "event", "artifact"].includes(resource)) {
    if (!uuid.test(id)) {
      result.textContent = "Resource ID가 필요합니다.";
      return;
    }
    path += `/${{ knowledge: "knowledge", checkpoint: "checkpoints", event: "events", artifact: "artifact-versions" }[resource]}/${id}`;
  }
  if (revision && ["knowledge", "task"].includes(resource))
    query.set("revision", revision);
  result.textContent = "정본 불러오는 중";
  try {
    const response = await fetch(`${path}?${query}`, fetchOptions());
    if (!isCurrent()) return;
    if (response.status === 403 || response.status === 401) {
      result.textContent = "권한 부족 · 정본에 접근할 수 없습니다.";
      return;
    }
    if (response.status === 404) {
      result.textContent = "조회할 정본 결과가 없거나 현재 접근할 수 없습니다.";
      return;
    }
    if (!response.ok) throw Error();
    const body = await response.json();
    if (!isCurrent()) return;
    const record =
      body.task ??
      body.checkpoint?.task ??
      body.project ??
      body.workspace ??
      body.asset ??
      body;
    const summary =
      record.details?.objective ??
      record.objective ??
      record.name ??
      record.type_id ??
      record.event_kind ??
      record.media_type;
    const details = el("details");
    details.append(
      el("summary", "응답 필드 보기"),
      el("pre", JSON.stringify(body, null, 2)),
    );
    result.replaceChildren(el("strong", "정본 · API 응답"));
    if (summary) result.append(el("p", summary));
    result.append(details);
  } catch {
    if (isCurrent()) result.textContent = "정본 조회 연결에 실패했습니다.";
  }
});
initial();
render();
updateFields();
fixture();
