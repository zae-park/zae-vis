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
  if(delivery) warnings.add(delivery);
  delivery=null;
  busy=false;
  workspace="";
  profiles=[];
  showWarnings();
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
  const rendered=epoch;
  function change(operation, message, grants) {
    if(rendered!==epoch || busy || blocked(profile.id)) return;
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
// The management endpoint returns snapshots, never command receipts.
let workspace="", profiles=[], busy=false, delivery=null;
const warnings=new Set();
const canonical = g => {
  const expiry=g.expires_at ? instant(g.expires_at) : null;
  return JSON.stringify([g.action,g.project_id,g.task_id??null,expiry]);
};
const snapshot = p => [p.id,p.generation,p.active,p.task_approved??null,p.grants.map(canonical).sort()];
const signature = list => JSON.stringify(list.map(snapshot).sort((a,b)=>a[0].localeCompare(b[0])));
async function fingerprint(value) {
  const bytes=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(JSON.stringify(value)));
  return Array.from(new Uint8Array(bytes)).join(".");
}
function validateList(data) {
  shape(data,"connections");
  const ids=new Set();
  check(Array.isArray(data.connections));
  for(const p of data.connections) {
    check(Array.isArray(p.grants) && p.grants.length<=256);
    const scopes=new Set();
    let tasks=0;
    for(const g of p.grants) {
      shape(g,"action project_id task_id expires_at");
      check(["read","propose","task_claim","task_update","task_checkpoint","task_offer","task_accept","task_end"].includes(g.action));
      check(g.project_id===null || uuid(g.project_id));
      if(exact(g)) {
        tasks++;
        check(uuid(g.project_id) && uuid(g.task_id));
      } else check(g.task_id===null || (g.action==="read" && uuid(g.project_id) && uuid(g.task_id)));
      if(g.expires_at!==null) timestamp(g.expires_at);
      const scope=[g.action,g.project_id,g.task_id].join("/");
      check(!scopes.has(scope));
      scopes.add(scope);
    }
    shape(p,tasks?"id generation active grants task_approved":"id generation active grants");
    check(uuid(p.id) && !ids.has(p.id) && positive(p.generation) && typeof p.active==="boolean" &&
      (p.active || !p.grants.length) && tasks<=128 && p.grants.length-tasks<=128 &&
      (!tasks || typeof p.task_approved==="boolean"));
    ids.add(p.id);
  }
  return data.connections;
}
function expected(action,previous) {
  if(action.operation==="register") return null;
  const p=previous.find(p=>p.id===action.profile_id);
  check(p?.active && p.generation===action.generation);
  const next={id:p.id,generation:p.generation,active:true,grants:[]};
  if(action.operation==="replace") {
    next.grants=[...action.grants,...(action.tasks||[])];
    if(action.tasks?.length) next.task_approved=true;
  } else {
    next.generation++;
    next.active=action.operation==="rotate";
    if(next.active) next.grants=p.grants.filter(g=>!exact(g));
  }
  return next;
}
function verifyChange(previous,list,target) {
  const rest=list.filter(p=>p.id!==target?.id);
  const before=previous.filter(p=>p.id!==target?.id);
  if(!target) {
    const added=list.filter(p=>!previous.some(old=>old.id===p.id));
    check(added.length===1);
    target={id:added[0].id,generation:1,active:true,grants:[]};
    check(signature(list)===signature([...previous,target]));
  } else {
    check(signature(rest)===signature(before));
    check(signature(list.filter(p=>p.id===target.id))===signature([target]));
  }
  return target;
}
function showWarnings() {
  const panel=byId("warnings");
  panel.replaceChildren();
  if(warnings.size) panel.textContent="반영 여부 수동 확인 필요 · "+warnings.size+"건. 원래 작업공간에서 다시 조회하고 관리자 기록을 확인하세요.";
}
function blocked(profile) {
  return [...warnings].some(w=>w.workspace===workspace && w.id===profile);
}
async function reconcile(version) {
  const current=()=>version===epoch;
  showWarnings();
  byId("add").disabled=blocked(null);
  for(const w of warnings) {
    if(w.workspace!==workspace) continue;
    const p=profiles.find(p=>p.id===w.id);
    if(w.id && !p) continue;
    const same=p && w.hash===await fingerprint(snapshot(p));
    if(!current()) return;
    const note=document.createElement("p");
    note.textContent=w.operation+" · "+(p?p.id+" · 요청 세대 "+w.generation:"프로필 발급")+
      (same?" · 현재 상태 일치. 요청의 영수증은 없습니다.":" · 결과 특정 불가. 관리자 기록 대조가 필요합니다.");
    const ack=document.createElement("button");
    ack.textContent="관리 기록 대조 완료";
    ack.onclick=()=>{
      if(!current() || !warnings.has(w) || busy) return;
      if(!confirm(note.textContent+"\n현재 목록과 별도 관리자 기록에서 이 요청의 처리 여부를 확인했습니까?")) return;
      warnings.delete(w);
      request({operation:"list"});
    };
    note.append(ack);
    byId("warnings").append(note);
    if(p) {
      const card=byId("cards").querySelector('[data-id="'+p.id+'"]');
      card.querySelectorAll(".apply,.remove,.rotate,.revoke").forEach(el=>el.disabled=true);
    }
  }
}
async function exchange(body,current) {
  const r=await fetch("/v2/connections",{method:"POST",cache:"no-store",redirect:"error",credentials:"omit",
    signal:AbortSignal.timeout(15000),headers:{Authorization:"Bearer "+key,"Content-Type":"application/json"},
    body:JSON.stringify(body)});
  check(current());
  const data=await readResponse(r,current);
  check(current());
  if(r.status===409 && body.operation==="replace") {
    shape(data,"code");
    check(data.code==="GRANTS_CHANGED");
    return null;
  }
  check(r.status===200);
  return validateList(data);
}
async function request(action) {
  const op=action.operation, write=op!=="list";
  if(busy || (write && (!workspace || blocked(action.profile_id??null)))) return;
  busy=true;
  const version=++epoch, current=()=>version===epoch;
  const workspace_id=byId("workspace").value.trim().toLowerCase();
  const previous=profiles;
  let conflict=false, target=null;
  byId("desk").hidden=true;
  byId("cards").replaceChildren();
  byId("status").textContent=write?"변경 준비 중…":"권한 조회 중…";
  showWarnings();
  try {
    check(uuid(workspace_id) && (!write || workspace_id===workspace));
    if(write) {
      target=expected(action,previous);
      const hash=target?await fingerprint(snapshot(target)):null;
      if(!current()) return;
      delivery={workspace:workspace_id,id:action.profile_id??null,generation:action.generation,operation:op,hash};
      byId("status").textContent="변경 전송 중 · 중복 요청 금지";
    }
    let list=await exchange({workspace_id,...action},current);
    if(!current()) return;
    if(write) {
      conflict=list===null;
      if(!conflict) target=verifyChange(previous,list,target);
      else target=null;
      byId("status").textContent=conflict?"충돌 · 최신 목록 조회 중…":"응답 수신 · 현재 권한 재확인 중…";
      const fresh=await exchange({workspace_id,operation:"list"},current);
      if(!current()) return;
      if(!conflict) check(signature(fresh)===signature(list));
      list=fresh;
    }
    workspace=workspace_id;
    profiles=list;
    let selected;
    for(const p of list) {
      const card=render(p);
      if(p.id===target?.id) selected=card;
    }
    byId("login").hidden=true;
    byId("session").hidden=false;
    byId("session").querySelector("span").textContent="작업공간 · "+workspace_id;
    await reconcile(version);
    if(!current()) return;
    byId("desk").hidden=false;
    const message=conflict?"다른 창에서 권한이 변경되어 저장하지 않았습니다. 최신 권한을 확인하세요.":{
      list:"프로필 "+list.length+"개",
      register:"프로필 발급 완료 · 권한을 추가한 후 앱을 연결하세요.",
      replace:action.grants?.length || action.tasks?.length ? "권한 변경 완료" : "전체 권한 회수 완료",
      rotate:"키 교체 완료 · 설정 파일을 갱신하고 앱을 다시 시작하세요.",
      revoke:"프로필 폐기 완료"
    }[op];
    byId("status").textContent=message;
    if(selected) {
      selected.querySelector("strong").textContent=message;
      if(op==="register") selected.querySelector(".edit").open=true;
      selected.querySelector("h3").focus();
    } else byId("status").focus();
    if(current()) delivery=null;
  } catch {
    if(!current()) return;
    clear();
    byId("status").textContent=write ?
      "결과를 확인할 수 없습니다. 다시 로그인해 상태를 확인한 후 진행하세요." :
      "로그인할 수 없습니다. 작업공간과 인증 키를 확인하세요.";
    byId("token").focus();
  } finally { if(current()) busy=false; }
}
byId("workspace").oninput = clear;
byId("token").oninput = () => {
  const next = byId("token").value;
  clear();
  byId("token").value = next;
};
byId("login").onsubmit = event => {
  event.preventDefault();
  if(busy) return;
  key = byId("token").value;
  byId("token").value = "";
  request({operation:"list"});
};
byId("refresh").onclick=()=>request({operation:"list"});
byId("add").onclick=()=>{
  if(!busy && !blocked(null) && confirm(workspace+" · 권한 없는 새 프로필을 발급할까요?")) request({operation:"register"});
};
byId("clear").onclick = clear;
window.addEventListener("pagehide",clear);
