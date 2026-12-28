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
const textValue = s => typeof s==="string" && s.length<=65536;
const nonempty = s => textValue(s) && s.trim().length>0;
const digest = s => typeof s==="string" && /^[0-9a-f]{64}$/.test(s);
const result = s => ["passed","failed","not_run"].includes(s);
function unique(values,validate) {
  check(Array.isArray(values) && values.every(validate) && new Set(values).size===values.length);
}
function scopeOf(s,q) {
  shape(s,"workspace_id project_id task_id");
  check(uuid(s.task_id) && (!q.task_id || s.task_id===q.task_id) &&
    s.workspace_id===q.workspace_id && s.project_id===q.project_id);
}
function validateVersion(v) {
  shape(v,"id artifact sha256 bytes media_type locator provenance");
  check(uuid(v.id) && uuid(v.artifact) && digest(v.sha256) && v.locator==="whole" &&
    Number.isSafeInteger(v.bytes) && v.bytes>=0 && nonempty(v.media_type) && Array.isArray(v.provenance));
  for(const ref of v.provenance) {
    shape(ref,"locator observed_hash event_id artifact_version_id");
    const range=typeof ref.locator==="string" && /^bytes:(0|[1-9]\d{0,6}):(0|[1-9]\d{0,6})$/.exec(ref.locator);
    check((ref.locator==="whole" || (range && +range[1]<+range[2])) && digest(ref.observed_hash) &&
      (ref.event_id===null ? uuid(ref.artifact_version_id) : uuid(ref.event_id) && ref.artifact_version_id===null));
  }
}
function validateNotes(n) {
  shape(n,"summary completed remaining decisions artifacts tests");
  check(nonempty(n.summary) && Array.isArray(n.completed) && n.completed.every(textValue) &&
    Array.isArray(n.remaining) && n.remaining.every(textValue) && Array.isArray(n.decisions) && Array.isArray(n.tests));
  unique(n.artifacts,uuid);
  for(const ref of n.decisions) {
    shape(ref,"asset_id revision");
    check(uuid(ref.asset_id) && positive(ref.revision));
  }
  for(const test of n.tests) {
    shape(test,"name result");
    check(nonempty(test.name) && result(test.result));
  }
}
function validateRow(row,q,current,checkpoint=false) {
  shape(row,checkpoint?"id task evidence notes created_by":"task evidence notes created_by");
  const {task:t,notes:n,evidence}=row;
  shape(t,"details fence lease_until owner_id revision scope status");
  scopeOf(t.scope,q);
  check(positive(t.revision) && Number.isSafeInteger(t.fence) && t.fence>=0 &&
    typeof t.status==="string" && Object.hasOwn(states,t.status));
  if(t.status==="in_progress") {
    check(uuid(t.owner_id) && positive(t.fence));
    timestamp(t.lease_until);
  } else check(t.owner_id===null && t.lease_until===null);
  if(current) {
    check(t.revision<=current.revision && t.fence<=current.fence);
    if(t.revision===current.revision) check(JSON.stringify(t)===JSON.stringify(current));
  }
  if(checkpoint) {
    check(uuid(row.id) && uuid(row.created_by));
    validateNotes(n);
  } else check(n===null && row.created_by===null);
  const d=t.details;
  shape(d,"blockers criteria next_action objective");
  check(nonempty(d.objective) && textValue(d.next_action) && Array.isArray(d.blockers) &&
    d.blockers.every(textValue) && Array.isArray(d.criteria) && Array.isArray(evidence));
  unique(d.criteria.map(c=>c.id),nonempty);
  const refs=new Set(n?.artifacts || []);
  for(const c of d.criteria) {
    shape(c,"description evidence id result");
    unique(c.evidence,uuid);
    check(nonempty(c.description) && result(c.result) && (c.result!=="passed" || c.evidence.length));
    for(const id of c.evidence) refs.add(id);
  }
  for(const v of evidence) {
    validateVersion(v);
    check(refs.delete(v.id));
  }
  check(!refs.size);
}
function validateOffer(row,q,current,now) {
  shape(row,"offer availability source successor");
  const {offer:o,source:a,successor:b,availability}=row;
  shape(o,"id scope checkpoint_id expected_revision source_id target_id fence expires_at status accepted_checkpoint_id");
  scopeOf(o.scope,q);
  validateRow(a,q,current,true);
  check(uuid(o.id) && uuid(o.target_id) && o.source_id!==o.target_id &&
    ["offered","accepted","rejected","revoked","expired"].includes(o.status) &&
    a.id===o.checkpoint_id && a.created_by===o.source_id && a.task.owner_id===o.source_id &&
    a.task.revision===o.expected_revision && a.task.fence===o.fence);
  const expires=instant(o.expires_at);
  if(o.status!=="offered") check(availability==="closed");
  else if(expires<=now) check(availability==="expired");
  else if(availability!=="stale") check(availability==="available" &&
    current.revision===o.expected_revision && instant(current.lease_until)>now);
  if(o.status==="accepted") {
    validateRow(b,q,current,true);
    check(b.id!==a.id && b.id===o.accepted_checkpoint_id && b.created_by===o.target_id &&
      b.task.owner_id===o.target_id && b.task.revision===o.expected_revision+1 && b.task.fence===o.fence+1 &&
      JSON.stringify(a.task.details)===JSON.stringify(b.task.details) &&
      JSON.stringify(a.notes)===JSON.stringify(b.notes) && JSON.stringify(a.evidence)===JSON.stringify(b.evidence));
  } else check(b===null && o.accepted_checkpoint_id===null);
}
function validatePage(data,q) {
  check(uuid(q.workspace_id) && uuid(q.project_id) && Object.hasOwn(views,q.view) &&
    positive(q.limit) && q.limit<=25 && (q.task_id===null || uuid(q.task_id)) &&
    (q.after===null || (q.view==="revisions" ? typeof q.after==="string" &&
      /^[1-9]\d*$/.test(q.after) && positive(Number(q.after)) : uuid(q.after))));
  shape(data,"after current items observed query");
  shape(data.query,"workspace_id project_id task_id view after limit");
  const now=instant(data.observed);
  check(Object.keys(q).every(k=>data.query[k]===q[k]) && Array.isArray(data.items) && data.items.length<=q.limit);
  if(q.task_id) {
    validateRow(data.current,q,null);
    if(q.view==="tasks") check(!data.items.length);
    if(q.view==="revisions" && !q.after) check(data.items.length);
  } else check(data.current===null && q.view==="tasks");
  const seen=new Set([q.after]);
  let last=q.after, rank=null;
  for(const row of data.items) {
    const current=data.current?.task;
    if(q.view==="handoffs") validateOffer(row,q,current,now);
    else validateRow(row,q,current,q.view==="checkpoints");
    const key=row.offer?.id ?? row.id ?? (q.view==="tasks"?row.task.scope.task_id:String(row.task.revision));
    const order=row.offer?.expected_revision ?? row.task.revision;
    check(!seen.has(key));
    seen.add(key);
    if(q.view==="tasks") check(!last || key>last);
    else if(q.view==="revisions") check(!last ? order===current.revision : order<Number(last));
    else if(rank!==null) check(order<rank || (order===rank && key>last));
    last=key;
    rank=order;
  }
  check(data.after===null || (data.items.length===q.limit && data.after===last));
}
function time(value) { return new Date(timestamp(value)).toLocaleString(); }
function record(row, q, observed, historical = false) {
  const {task:t,evidence,notes} = row, d=t.details, id=t.scope.task_id;
  const box=node("article");
  const lease=t.lease_until ? time(t.lease_until) + (historical ? " (기록)" :
    instant(observed)>=instant(t.lease_until) ? " · 만료" : " · 유효") : null;
  box.append(node("small",(historical?"과거 기록":"현재")+" · "+states[t.status]+" · r"+t.revision),
    node("h3",d.objective),fields([["작업 ID",id],["다음 행동",d.next_action],["차단 사유",d.blockers.join("\n")],
    ["소유자",t.owner_id],["점유 만료",lease],["Fence",String(t.fence)]]));
  if (!q.task_id) {
    box.append(button("상세 보기",{...q,task_id:id,after:null}));
    return box;
  }
  if (notes) {
    box.append(fields([["기록 ID",row.id],["작성자",row.created_by],["요약",notes.summary]]),
      fold("과거 메모 · 결정 · 테스트",node("pre",JSON.stringify(notes,null,2))));
  }
  box.append(node("h3","인수 기준"));
  if (!d.criteria.length) box.append(node("p","등록된 기준 없음"));
  for (const c of d.criteria) {
    box.append(fields([[c.id,c.description],["기록 결과",c.result],["근거 버전",c.evidence.join("\n")]]));
  }
  for (const v of evidence) {
    box.append(fold("현재 검증된 근거 · "+v.id,node("pre",JSON.stringify(v,null,2))));
  }
  return box;
}
function render(data,q) {
  validatePage(data,q);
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
      const box=node("article");
      box.append(node("h3",o.status+" · "+row.availability),fields([["인계 ID",o.id],["보낸 사람",o.source_id],
        ["받는 사람",o.target_id],["제안 시점","r"+o.expected_revision+" · fence "+o.fence],["만료",time(o.expires_at)]]),
        fold("원본 체크포인트",record(row.source,q,data.observed,true)));
      if(row.successor) box.append(fold("수락 후 체크포인트",record(row.successor,q,data.observed,true)));
      root.append(box);
    } else {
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
    check(r.status===200);
    const data=await readResponse(r,()=>version===epoch);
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
