"use strict";
const byId = id => document.getElementById(id);
let epoch = 0, key = "";
function clear() {
  ++epoch;
  key = "";
  byId("cards").replaceChildren();
  byId("desk").hidden = true;
  byId("token").value = "";
  byId("status").textContent = "";
}
function render(profile) {
  const card = byId("card").content.firstElementChild.cloneNode(true);
  const find = selector => card.querySelector(selector);
  find("code").textContent = profile.id;
  find("strong").textContent = profile.active ? "활성 · 세대 "+profile.generation : "폐기됨";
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
  if (!profile.grants.length) item("권한 없음");
  for (const g of profile.grants) {
    const expiry = g.expires_at ? new Date(g.expires_at) : null;
    item([g.action === "read" ? "조회" : "제안", g.project_id || "작업공간 전체",
      g.task_id, expiry ? (expiry <= new Date() ? "만료됨 " : "만료 예정 ")+expiry.toLocaleString() : "만료 없음"].filter(Boolean).join(" · "));
  }
  function change(operation, message, grants) {
    if (confirm(message)) request({operation, profile_id:profile.id,generation:profile.generation,grants});
  }
  find(".apply").onclick = () => {
    const project_id = find(".project").value.trim() || null;
    const when = find(".expires").value;
    const expires_at = when ? new Date(when).toISOString() : null;
    const grants = [...card.querySelectorAll("input:checked")].map(el => ({action:el.value,project_id,expires_at}));
    if (!grants.length) return;
    change("replace",(project_id || "작업공간 전체")+" 범위로 모든 기존 권한을 교체할까요?",grants);
  };
  find(".remove").onclick = () => change("replace","모든 권한을 회수할까요?",[]);
  find(".rotate").onclick = () => change("rotate","이전 키는 즉시 만료됩니다. 교체할까요?");
  find(".revoke").onclick = () => change("revoke","이 연결을 영구 폐기할까요?");
  byId("cards").append(card);
}
async function request(action) {
  const version = ++epoch;
  const workspace_id = byId("workspace").value.trim();
  byId("desk").hidden = true;
  byId("cards").replaceChildren();
  byId("status").textContent = "확인 중…";
  try {
    const r = await fetch("/v2/connections",{method:"POST",cache:"no-store",redirect:"error",
      headers:{Authorization:"Bearer "+key,"Content-Type":"application/json"},
      body:JSON.stringify({workspace_id,...action})});
    if (!r.ok) throw Error();
    const result = await r.json();
    if (version !== epoch) return;
    result.connections.forEach(render);
    byId("desk").hidden = false;
    byId("status").textContent = "연결 "+result.connections.length+"개";
  } catch {
    if (version !== epoch) return;
    clear();
    byId("status").textContent = "처리 결과를 확인할 수 없습니다. 다시 연결해 상태를 확인하세요.";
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
