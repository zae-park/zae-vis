"use strict";
const byId = id => document.getElementById(id);
let epoch = 0, key = "";
const aliases = new Map();
const exact = g => g.action.startsWith("task_");
const label = g => exact(g) ? g.action : g.action === "read" ? "조회" : "제안";
function editGrants(card, grants, change) {
  const rows = card.querySelector(".rows");
  const error = card.querySelector(".error");
  const apply = card.querySelector(".apply");
  const append = card.querySelector(".append");
  function add(g) {
    const row = byId("row").content.firstElementChild.cloneNode(true);
    const field = name => row.querySelector("."+name);
    const scope = field("scope"), project = field("project"), expires = field("expires");
    if (g) {
      field("task").value = g.task_id || "";
      field("action").value = g.action;
      scope.value = g.task_id && !exact(g) ? "task" : g.project_id ? "project" : "all";
      project.value = g.project_id || "";
      if (g.expires_at) {
        const date = new Date(g.expires_at);
        expires.value = new Date(date.getTime()-date.getTimezoneOffset()*60000).toISOString().slice(0,-1);
      }
    }
    const originalTime = expires.value;
    scope.onchange = () => {
      project.parentElement.hidden = scope.value === "all";
      field("task").parentElement.hidden = !scope.disabled && scope.value !== "task";
    };
    field("action").onchange = () => {
      const task = exact({action:field("action").value});
      scope.querySelector('[value="task"]').disabled = field("action").value !== "read";
      if (scope.value === "task" && field("action").value !== "read") scope.value = "project";
      scope.disabled = task;
      if (task) scope.value = "project";
      scope.onchange();
    };
    field("action").onchange();
    field("delete").onclick = () => {
      row.remove();
      append.disabled = false;
      append.focus();
      error.textContent = rows.childElementCount ? "" : "모든 권한은 프로필 상세에서 회수하세요.";
    };
    row.readGrant = () => {
      const id = scope.value === "all" ? null : project.value.trim().toLowerCase();
      if (id !== null && !/^[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}$/i.test(id)) {
        error.textContent = "프로젝트 ID를 UUID 형식으로 입력하세요.";
        project.focus();
        return;
      }
      if (!expires.reportValidity()) return;
      const expires_at = expires.value === originalTime ? g?.expires_at ?? null :
        expires.value ? new Date(expires.value).toISOString() : null;
      const grant = {action:field("action").value, project_id:id, expires_at};
      if (exact(grant) || scope.value === "task") {
        grant.task_id = field("task").value.trim().toLowerCase();
        if (!/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(grant.task_id)) {
          error.textContent = "작업 ID를 UUID 형식으로 입력하세요.";
          field("task").focus();
          return;
        }
      }
      return grant;
    };
    rows.append(row);
    append.disabled = rows.childElementCount >= 128;
    if (!g) project.focus();
  }
  grants.forEach(add);
  append.onclick = () => { error.textContent = ""; add(); };
  const describe = list => list.map(g => [
    label(g), g.project_id || "작업공간 전체",
    g.task_id || "", g.expires_at || "만료 없음"
  ].join(" · ")).join("\n") || "권한 없음";
  apply.onclick = () => {
    error.textContent = "";
    const next = [];
    for (const row of rows.children) {
      const grant = row.readGrant();
      if (!grant) return;
      if (next.some(g => g.action === grant.action && g.project_id === grant.project_id && (g.task_id ?? null) === (grant.task_id ?? null))) {
        error.textContent = "같은 범위에 같은 동작을 두 번 추가할 수 없습니다.";
        row.querySelector(".action").focus();
        return;
      }
      next.push(grant);
    }
    if (!next.length || (!next.some(exact) && next.length === grants.length &&
        next.every((g,i) => (g.task_id ?? null) === grants[i].task_id && Object.keys(g).every(k => g[k] === grants[i][k])))) {
      error.textContent = next.length ? "변경 사항이 없습니다." : "권한을 추가하거나 프로필 상세에서 전체 권한을 회수하세요.";
      return;
    }
    change("replace", "현재 권한\n"+describe(grants)+"\n\n변경 후\n"+describe(next)+"\n\n위 내용으로 전체 권한을 교체할까요?",next);
  };
}
function clear() {
  ++epoch;
  aliases.clear();
  byId("login").hidden = false;
  byId("session").hidden = true;
  byId("session").querySelector("span").textContent = "";
  key = "";
  byId("cards").replaceChildren();
  byId("desk").hidden = true;
  byId("token").value = "";
  byId("status").textContent = "";
}
function render(profile) {
  const card = byId("card").content.firstElementChild.cloneNode(true);
  const find = selector => card.querySelector(selector);
  card.dataset.id = profile.id;
  find("code").textContent = profile.id;
  const alias = find(".alias");
  alias.value = aliases.get(profile.id) || "";
  alias.oninput = () => {
    aliases.set(profile.id,alias.value);
    find("h3").textContent = (alias.value.trim() || "프로필")+" · "+profile.id.slice(0,8);
  };
  alias.oninput();
  find("strong").textContent = profile.active ? "프로필 활성" : "폐기됨";
  find(".generation").textContent = "키 세대 "+profile.generation;
  find(".advanced .actions").hidden = !profile.active;
  find("details").hidden = !profile.active;
  const setup = find(".setup");
  setup.hidden = !profile.active;
  function snippets() {
    const secrets = find(".secrets").value;
    const file = find(".profile").value;
    const valid = path => path.startsWith("/") && !/[\x00-\x1f\x7f]/.test(path) &&
      !path.endsWith("/") && !path.split("/").includes("..");
    const ready = valid(file) && valid(secrets) && file !== secrets;
    const quoted = "'" + file.replaceAll("'", "'\\''") + "'";
    const config = {profile_id:profile.id,generation:profile.generation,secrets,
      port:Number(location.port || 80)};
    const commands = [
      JSON.stringify(config,null,2),
      "codex mcp add zaevis -- zaevis-mcp --profile " + quoted,
      "claude mcp add --scope user --transport stdio zaevis -- zaevis-mcp --profile " + quoted
    ];
    setup.querySelectorAll(".snippet").forEach((box,index) => {
      box.hidden = index > 0 && index !== find(".provider").selectedIndex + 1;
      const button = box.querySelector("button");
      const text = ready ? commands[index] : "두 절대 경로를 입력하세요.";
      box.querySelector("pre").textContent = text;
      button.disabled = !ready;
      button.onclick = async () => {
        const version = epoch;
        try {
          await navigator.clipboard.writeText(text);
          if (version === epoch) byId("status").textContent = "복사했습니다.";
        } catch {
          if (version === epoch) byId("status").textContent = "텍스트를 직접 선택해 복사하세요.";
        }
      };
    });
  }
  setup.oninput = snippets;
  snippets();
  const item = text => {
    const li = document.createElement("li");
    li.textContent = text;
    find("ul").append(li);
  };
  if (profile.grants.some(exact)) item(profile.task_approved ?
    "작업 권한 검토 완료 · 실행 시 만료와 범위를 다시 확인합니다." : "작업 권한 미승인 · 전체 변경 검토가 필요합니다.");
  if (!profile.grants.length) item("권한 없음");
  for (const g of profile.grants) {
    const expiry = g.expires_at ? new Date(g.expires_at) : null;
    item([label(g), g.project_id || "작업공간 전체",
      g.task_id, expiry ? (expiry <= new Date() ? "만료됨 " : "만료 예정 ")+expiry.toLocaleString() : "만료 없음"].filter(Boolean).join(" · "));
  }
  function change(operation, message, grants) {
    const action = {operation, profile_id:profile.id, generation:profile.generation};
    if (operation === "replace") {
      action.grants = grants.filter(g => !exact(g));
      action.expected = profile.grants.filter(g => !exact(g));
      if (grants.some(exact) || profile.grants.some(exact)) {
        action.tasks = grants.filter(exact);
        action.expected_tasks = profile.grants.filter(exact);
      }
    }
    if (operation === "replace" && !grants.length) message += "\n"+JSON.stringify(profile.grants,null,2);
    if (confirm([byId("workspace").value, profile.id, "세대 "+profile.generation, message].join("\n"))) request(action);
  }
  editGrants(card,profile.grants,change);
  find(".remove").onclick = () => change("replace","모든 권한을 회수할까요?",[]);
  find(".rotate").onclick = () => change("rotate","이전 키는 즉시 만료됩니다. 교체할까요?");
  find(".revoke").onclick = () => change("revoke","이 연결을 영구 폐기할까요?");
  byId("cards").append(card);
  return card;
}
async function request(action, conflict = false) {
  const version = ++epoch;
  const known = new Set(Array.from(byId("cards").children, card => card.dataset.id));
  const workspace_id = byId("workspace").value.trim();
  byId("desk").hidden = true;
  byId("cards").replaceChildren();
  byId("status").textContent = "확인 중…";
  try {
    const r = await fetch("/v2/connections",{method:"POST",cache:"no-store",redirect:"error",credentials:"omit",
      headers:{Authorization:"Bearer "+key,"Content-Type":"application/json"},
      body:JSON.stringify({workspace_id,...action})});
    if (version !== epoch) return;
    if (r.status === 409 && action.operation === "replace") {
      return request({operation:"list"}, true);
    }
    if (!r.ok) throw Error();
    const result = await r.json();
    if (version !== epoch) return;
    if (!Array.isArray(result.connections) || result.connections.some(p =>
        typeof p.active !== "boolean" || !Number.isSafeInteger(p.generation) ||
        !Array.isArray(p.grants) || p.grants.some(g =>
          !["read","propose","task_claim","task_update","task_checkpoint","task_offer","task_accept","task_end"].includes(g.action) ||
          (exact(g) && (!g.project_id || !g.task_id || typeof p.task_approved !== "boolean"))))) throw Error();
    let target;
    const added = result.connections.filter(p => !known.has(p.id));
    for (const profile of result.connections) {
      const card = render(profile);
      if (profile.id === action.profile_id ||
          (action.operation === "register" && added.length === 1 && added[0] === profile)) target = card;
    }
    byId("login").hidden = true;
    byId("session").hidden = false;
    byId("session").querySelector("span").textContent = "작업공간 · "+workspace_id;
    byId("desk").hidden = false;
    const message = {
      list:conflict ? "다른 창에서 권한이 변경되어 저장하지 않았습니다. 최신 권한을 확인하세요." : "프로필 "+result.connections.length+"개",
      register:"프로필 발급 완료 · 권한을 추가한 후 앱을 연결하세요.",
      replace:action.grants?.length || action.tasks?.length ? "권한 변경 완료" : "전체 권한 회수 완료",
      rotate:"키 교체 완료 · 설정 파일을 갱신하고 앱을 다시 시작하세요.",
      revoke:"프로필 폐기 완료"
    }[action.operation];
    byId("status").textContent = message;
    if (target) {
      target.querySelector("strong").textContent = message;
      if (action.operation === "register") target.querySelector(".edit").open = true;
      target.querySelector("h3").focus();
    } else byId("status").focus();
  } catch {
    if (version !== epoch) return;
    clear();
    byId("status").textContent = action.operation === "list" ?
      "로그인할 수 없습니다. 작업공간과 인증 키를 확인하세요." :
      "결과를 확인할 수 없습니다. 다시 로그인해 상태를 확인한 후 진행하세요.";
    byId("token").focus();
  }
}
byId("workspace").oninput = clear;
byId("token").oninput = () => {
  const next = byId("token").value;
  clear();
  byId("token").value = next;
};
byId("login").onsubmit = event => {
  event.preventDefault();
  key = byId("token").value;
  byId("token").value = "";
  request({operation:"list"});
};
byId("add").onclick = () => request({operation:"register"});
byId("clear").onclick = clear;
window.addEventListener("pagehide",clear);
