"use strict";
const get = id => document.getElementById(id);
const views = {tasks:"작업 목록",revisions:"판 이력",checkpoints:"체크포인트",handoffs:"보낸 인계 · 받은 인계"};
const states = {proposed:"제안",ready:"준비",in_progress:"진행 중",blocked:"차단",completed:"완료",cancelled:"취소"};
let epoch = 0, token = "", query, pending;

function node(tag, text) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  return el;
}
function button(title, next) {
  const el = node("button",title);
  el.onclick = () => load(next);
  return el;
}
function fold(title, ...children) {
  const box = node("details");
  box.append(node("summary",title), ...children);
  return box;
}
function fields(rows) {
  const dl = node("dl");
  for (const [title,value] of rows) dl.append(node("dt",title),node("dd",value || "—"));
  return dl;
}
const uuid = s => typeof s === "string" && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(s);
function check(ok) { if (!ok) throw Error(); }
const strings = a => Array.isArray(a) && a.every(v=>typeof v==="string");
function shape(value,keys) {
  check(value && Object.keys(value).sort().join(" ")===keys);
}
function time(value) {
  check(Number.isFinite(Date.parse(value)));
  return new Date(value).toLocaleString();
}
function record(row, q, observed, historical = false) {
  const {task:t,evidence,notes} = row, d=t.details, id=t.scope.task_id;
  check(uuid(id) && (!q.task_id || id===q.task_id) && t.scope.workspace_id===q.workspace_id &&
    t.scope.project_id===q.project_id && Object.hasOwn(states,t.status) && Number.isSafeInteger(t.revision) &&
    Number.isSafeInteger(t.fence) && typeof d.objective==="string" && typeof d.next_action==="string" &&
    Array.isArray(d.criteria) && Array.isArray(evidence) && (!t.owner_id || uuid(t.owner_id)));
  shape(t,"details fence lease_until owner_id revision scope status");
  shape(d,"blockers criteria next_action objective");
  check(t.revision>0 && t.fence>=0 && strings(d.blockers) &&
    (t.status==="in_progress" ? uuid(t.owner_id) && !!t.lease_until : t.owner_id===null && t.lease_until===null));
  const versions=new Set(evidence.map(v=>v.id));
  for(const c of d.criteria) {
    shape(c,"description evidence id result");
    check(typeof c.id==="string" && typeof c.description==="string" &&
      ["passed","failed","not_run"].includes(c.result) && Array.isArray(c.evidence) &&
      c.evidence.every(id=>versions.has(id)) && (c.result!=="passed" || c.evidence.length));
  }
  if(notes) {
    shape(notes,"artifacts completed decisions remaining summary tests");
    check(strings(notes.completed) && strings(notes.remaining) && notes.artifacts.every(id=>versions.has(id)) &&
      notes.decisions.every(ref=>uuid(ref.asset_id) && Number.isSafeInteger(ref.revision)) &&
      notes.tests.every(test=>typeof test.name==="string" && ["passed","failed","not_run"].includes(test.result)));
  }
  const box=node("article");
  const lease=t.lease_until ? time(t.lease_until) + (historical ? " (기록)" :
    Date.parse(observed)>=Date.parse(t.lease_until) ? " · 만료" : " · 유효") : null;
  box.append(node("small",(historical?"과거 기록":"현재")+" · "+states[t.status]+" · r"+t.revision),
    node("h3",d.objective),fields([["작업 ID",id],["다음 행동",d.next_action],["차단 사유",d.blockers.join("\n")],
    ["소유자",t.owner_id],["점유 만료",lease],["Fence",String(t.fence)]]));
  if (!q.task_id) {
    box.append(button("상세 보기",{...q,task_id:id,after:null}));
    return box;
  }
  if (notes) {
    check(uuid(row.id) && uuid(row.created_by) && typeof notes.summary==="string");
    box.append(fields([["기록 ID",row.id],["작성자",row.created_by],["요약",notes.summary]]),
      fold("과거 메모 · 결정 · 테스트",node("pre",JSON.stringify(notes,null,2))));
  }
  box.append(node("h3","인수 기준"));
  if (!d.criteria.length) box.append(node("p","등록된 기준 없음"));
  for (const c of d.criteria) {
    box.append(fields([[c.id,c.description],["기록 결과",c.result],["근거 버전",c.evidence.join("\n")]]));
  }
  for (const v of evidence) {
    check(uuid(v.id) && /^[0-9a-f]{64}$/.test(v.sha256) && v.locator==="whole");
    box.append(fold("현재 검증된 근거 · "+v.id,node("pre",JSON.stringify(v,null,2))));
  }
  return box;
}
function render(data,q) {
  shape(data,"after current items observed query");
  check(Object.keys(q).every(k=>data.query[k]===q[k]) && Array.isArray(data.items) &&
    data.items.length<=q.limit && Boolean(data.current)===Boolean(q.task_id) &&
    (data.after===null || (q.view==="revisions" ? /^[1-9]\d*$/.test(data.after) : uuid(data.after))));
  const root=node("div");
  root.append(node("p","조회 시각 · "+time(data.observed)));
  if (data.current) {
    root.append(record(data.current,q,data.observed));
    const tabs=node("nav");
    for(const [view,label] of Object.entries(views).slice(1)) {
      const tab=button(label,{...q,view,after:null});
      tab.disabled=q.view===view && !q.after;
      tabs.append(tab);
    }
    root.append(tabs);
    if (q.view==="tasks") return root;
    root.append(node("h2",views[q.view]),node("p","과거 기록과 테스트 결과는 현재 권한이나 완료를 증명하지 않습니다."));
  }
  if (!data.items.length) root.append(node("p","표시할 항목이 없습니다. 현재 확인할 수 없는 근거가 있는 항목은 제외됩니다."));
  for (const row of data.items) {
    if (q.view==="handoffs") {
      const o=row.offer;
      check(o.scope.workspace_id===q.workspace_id && o.scope.project_id===q.project_id &&
        (o.status==="accepted")===Boolean(row.successor) && uuid(o.id) && o.scope.task_id===q.task_id && row.source.id===o.checkpoint_id &&
        (row.successor?.id ?? null)===o.accepted_checkpoint_id && uuid(o.source_id) && uuid(o.target_id) &&
        ["offered","accepted","rejected","revoked","expired"].includes(o.status) &&
        ["available","expired","stale","closed"].includes(row.availability));
      const box=node("article");
      box.append(node("h3",o.status+" · "+row.availability),fields([["인계 ID",o.id],["보낸 사람",o.source_id],
        ["받는 사람",o.target_id],["제안 시점","r"+o.expected_revision+" · fence "+o.fence],["만료",time(o.expires_at)]]),
        fold("원본 체크포인트",record(row.source,q,data.observed,true)));
      if(row.successor) box.append(fold("수락 후 체크포인트",record(row.successor,q,data.observed,true)));
      root.append(box);
    } else {
      check((q.view==="checkpoints")===Boolean(row.notes));
      const entry=record(row,q,data.observed,!!q.task_id);
      root.append(q.task_id ? fold("과거 r"+row.task.revision+" · "+(row.notes?.summary ?? row.task.details.objective),entry) : entry);
    }
  }
  if(data.after) root.append(button("다음 페이지",{...q,after:data.after}));
  return root;
}
function reset() {
  ++epoch;
  pending?.abort();
  get("results").replaceChildren();
  get("status").textContent="";
}
function clear() {
  reset();
  token=get("token").value=get("scope").textContent="";
  query=null;
  get("session").hidden=true;
  get("login").hidden=false;
}
async function load(q) {
  reset();
  query=q;
  const version=epoch;
  const controller=pending=new AbortController();
  const timer=setTimeout(()=>controller.abort(),15000);
  get("status").textContent="현재 권한과 근거 확인 중…";
  try {
    const r=await fetch("/v2/task-operations",{method:"POST",redirect:"error",credentials:"omit",cache:"no-store",
      signal:controller.signal,headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:JSON.stringify(q)});
    if(version!==epoch) return;
    check(r.status===200 && r.headers.get("content-type")==="application/json" &&
      Number(r.headers.get("content-length"))>0 && Number(r.headers.get("content-length"))<=1048576);
    const bytes=await r.arrayBuffer();
    if(version!==epoch) return;
    check(bytes.byteLength===Number(r.headers.get("content-length")));
    const data=JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(bytes));
    if(version!==epoch) return;
    get("results").replaceChildren(render(data,q));
    get("status").textContent="읽기 전용 · "+(q.task_id?"작업 상세":views.tasks);
  } catch {
    if(version!==epoch) return;
    clear();
    get("status").textContent="조회 불가 · 로컬 서버 지원 여부, 권한, 범위와 근거를 확인하고 다시 연결하세요.";
  } finally {clearTimeout(timer);}
  get("status").focus();
}
get("login").oninput=e=>{
  const value=e.target.value;
  clear();
  e.target.value=value;
};
get("login").onsubmit=e=>{
  e.preventDefault();
  const workspace_id=get("workspace").value.trim().toLowerCase(), project_id=get("project").value.trim().toLowerCase();
  token=get("token").value;
  get("token").value="";
  if (!uuid(workspace_id)||!uuid(project_id)||!["localhost","127.0.0.1"].includes(location.hostname)) {
    clear();
    get("status").textContent="로컬 서버와 두 UUID를 확인하세요.";
    return;
  }
  get("login").hidden=true;
  get("session").hidden=false;
  get("scope").textContent="작업공간 "+workspace_id+" / 프로젝트 "+project_id;
  load({workspace_id,project_id,view:"tasks",task_id:null,after:null,limit:5});
};
get("home").onclick=()=>load({...query,view:"tasks",task_id:null,after:null});
get("refresh").onclick=()=>load(query);
get("clear").onclick=()=>{clear();get("workspace").focus();};
window.addEventListener("pagehide",clear);
