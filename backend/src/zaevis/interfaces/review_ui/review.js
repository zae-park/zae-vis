const $ = (id) => document.getElementById(id);
const evolution = location.pathname.startsWith("/evolution/");
const uid = () => crypto.randomUUID();
const detail = $("detail"),
  list = $("list");
let token = "",
  epoch = 0,
  mode,
  selected,
  scroll,
  writing = false;
const titles = {
  create: "신규 기록",
  update: "정정",
  archive: "보관",
  pending: "검토 대기",
  approved: "제안 승인",
  rejected: "거부됨",
  conflict: "충돌",
  deferred: "보류",
  applied: "적용됨",
  blocked: "적용 차단",
  stale: "재검토 필요",
  awaiting_execution_approval: "실행 승인 대기",
  ready_to_apply: "적용 가능",
  approve: "승인",
  reject: "반려",
  withdraw: "철회",
  keep: "기존 유지",
  defer: "보류",
  active: "유효",
  add_evidence: "근거 추가",
  review_conflict: "충돌 검토",
  no_change: "변경 없음",
  hold: "보류",
  block: "차단",
  withdrawn: "철회됨",
};
const nameOf = (key) => (Object.hasOwn(titles, key) ? titles[key] : key);
function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (text != null) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
function note(text = "", error = false) {
  $("notice").className = error ? "error" : "";
  $("notice").textContent = text;
}
function forgetResult() {
  $("receipt").replaceChildren();
  note();
}
function clear() {
  epoch++;
  $("question").textContent = $("summary").textContent = "";
  $("confirm").onclick = null;
  selected = null;
  dialog.close();
  detail.replaceChildren();
  $("desk").classList.remove("open");
}
function run(fn) {
  return async (event) => {
    if (writing) return;
    try {
      await fn(event);
    } catch (err) {
      if (err.name === "AbortError") return;
      if ([401, 403, 404].includes(err.status)) {
        forgetResult();
        clear();
        list.replaceChildren();
        $("modes").replaceChildren();
        if (err.status === 401) disconnect();
      }
      note(err.message || "다시 연결해 주세요.", true);
    }
  };
}
function button(label, fn, primary = false) {
  const b = el("button", label, primary ? "primary" : "");
  b.onclick = run(fn);
  return b;
}
function option(text, value) {
  return new Option(text, value);
}
function field(label, control) {
  const n = el("label", label);
  n.append(control);
  return n;
}
function more(label, object) {
  const n = el("details");
  n.append(el("summary", label), el("pre", JSON.stringify(object, null, 2)));
  return n;
}
function card(...children) {
  const n = el("div", null, "card");
  n.append(...children);
  return n;
}
const payload = (candidate) => candidate?.content.payload_json || "";
const human = (candidate) => {
  if (!candidate) return "기록 없음";
  return Object.entries(JSON.parse(payload(candidate)))
    .map(([k, v]) => k + " · " + (typeof v === "string" ? v : JSON.stringify(v)))
    .join("\n");
};
function proof(items) {
  const n = el("details");
  n.append(el("summary", "근거 확인 · " + items.length + "건"));
  for (const item of items)
    n.append(
      el("b", item.ref.locator + " · " + nameOf(item.status)),
      el("p", item.excerpt ?? "인용문을 표시할 수 없습니다."),
      more("관찰 정보", item.ref),
    );
  n.append(el("p", "파일의 무결성과 내용이 제안을 뒷받침하는지는 별도로 확인하세요."));
  return n;
}
async function api(path, body, key, params = {}) {
  const ticket = epoch;
  const url = new URL(
    path.startsWith("/") ? path : "/v2/workspaces/" + $("space").value + "/" + path,
    location.origin,
  );
  if (!evolution && $("project").value && !path.startsWith("/")) params.project_id = $("project").value;
  url.search = new URLSearchParams(params);
  const headers = { Authorization: "Bearer " + token };
  if (key) headers["Idempotency-Key"] = key;
  if (body) headers["Content-Type"] = "application/json";
  let response, data;
  try {
    response = await fetch(url, {
      method: body ? "POST" : "GET",
      headers,
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(path === "review/llm-preview" ? 35000 : 20000),
    });
    data = response.ok ? await response.json() : await response.json().catch(() => ({}));
  } catch {
    if (ticket !== epoch) throw new DOMException("", "AbortError");
    throw new Error("서버에 연결할 수 없습니다. 연결 상태를 확인하세요.");
  }
  if (ticket !== epoch) throw new DOMException("", "AbortError");
  if (!response.ok) {
    const reasons = {
      401: "토큰을 확인하세요.",
      403: "현재 범위에 대한 권한이 없습니다.",
      404: "이 항목을 열 수 없습니다.",
      409: "근거 또는 버전이 변경됐습니다. 새로고침 후 다시 검토하세요.",
      422: "입력과 계획의 유효성을 다시 확인하세요.",
    };
    throw Object.assign(
      new Error(
        (reasons[response.status] || "요청을 완료하지 못했습니다.") + " " + (data.error?.code || ""),
      ),
      { status: response.status },
    );
  }
  return data;
}
const dialog = document.querySelector("dialog");
$("cancel").onclick = () => dialog.close();
const conflictReasons = {
  stale_revision: "검토 중에 기준 버전이 변경됐습니다.",
  additional_evidence: "같은 사실이 이미 있습니다. 근거 추가 여부를 확인하세요.",
  conflict: "같은 기간에 기존 값과 다른 값이 제안됐습니다.",
};
const conflictAdvice =
  "정본은 변경되지 않았습니다. 현재 기록과 근거를 비교하고 새 제안으로 재검토하세요.";

function showReceipt(receipt) {
  const messages = {
    pending: receipt.operation === "activation.prepare" ? "계획 저장 완료" : "제안 접수 · 검토 대기",
    approved: receipt.operation === "activation.approve" ? "실행 승인 완료 · 적용 전" : "승인 완료",
    applied: "적용 완료",
    rejected: receipt.operation === "evolution.review" ? "기존 유지 결정" : "반려 완료",
    withdrawn: "철회 완료",
    deferred: "보류 완료",
    replayed: "기존 처리 결과 확인",
    conflict: "충돌 · " + conflictAdvice,
  };
  const result = $("receipt");
  result.className = receipt.outcome === "conflict" ? "error" : "";
  const message = messages[receipt.outcome] ?? "처리 상태를 확인하세요";
  result.textContent =
    message +
    " · 영수증 " +
    receipt.id +
    (receipt.after_revision ? " · 버전 " + receipt.after_revision : "");
}

// Retry only reads. Each load invalidates earlier responses via epoch.
async function refreshResult(after) {
  try {
    await load("queue");
    if (after) {
      await after();
      $("desk").classList.add("open");
    }
  } catch (err) {
    if (err.name === "AbortError" || [401, 403, 404].includes(err.status)) throw err;
    note("처리 후 화면을 갱신하지 못했습니다. ", true);
    $("notice").append(button("조회만 다시 시도", () => refreshResult(after)));
  }
}

function confirmWrite(label, summary, path, body, operation, after) {
  const key = uid();
  $("question").textContent = label + "하시겠습니까?";
  $("summary").textContent = summary;
  $("confirm").textContent = label;
  $("confirm").onclick = run(async () => {
    dialog.close();
    forgetResult();
    writing = true;
    $("desk").inert = $("tools").inert = true;
    $("logout").disabled = true;
    try {
      let receipt;
      try {
        receipt = await api(path, body, key);
      } catch (err) {
        if (err.status && err.status < 500) throw err;
        try {
          receipt = await api("receipts/" + operation + "/" + key);
        } catch (lookupError) {
          if ([401, 403].includes(lookupError.status)) throw lookupError;
          throw new Error(
            "결과 미확인 · 새로고침 후 처리 이력을 확인하세요. 자동으로 재시도하지 않습니다. 요청 키 " +
              key,
          );
        }
      }
      showReceipt(receipt);
      await refreshResult(after);
    } finally {
      writing = false;
      $("desk").inert = $("tools").inert = false;
      $("logout").disabled = false;
    }
  });
  dialog.showModal();
}
function disconnect() {
  forgetResult();
  clear();
  token = "";
  selected = null;
  for (const id of ["list", "space", "project", "modes"]) $(id).replaceChildren();
  $("login").hidden = false;
  $("tools").hidden = $("logout").hidden = $("desk").hidden = true;
  note();
}
$("login").onsubmit = run(async (e) => {
  e.preventDefault();
  clear();
  token = $("token").value.trim();
  $("token").value = "";
  const data = await api("/v2/workspaces");
  if (!data.items.length) throw new Error("읽을 수 있는 워크스페이스가 없습니다.");
  $("space").replaceChildren(...data.items.map((w) => option(w.name, w.id)));
  $("login").hidden = true;
  $("tools").hidden = $("logout").hidden = $("desk").hidden = false;
  await scopeChanged();
});
async function scopeChanged() {
  forgetResult();
  clear();
  list.replaceChildren();
  $("modes").replaceChildren();
  $("project").replaceChildren(option("워크스페이스 전체", ""));
  if (!evolution) {
    const projects = await all("/v2/workspaces/" + $("space").value + "/projects");
    for (const p of projects) $("project").add(option(p.objective, p.scope.project_id));
  }
  await load("queue");
}
async function all(path) {
  const items = [];
  let after;
  do {
    const page = await api(path, null, null, after ? { after } : {});
    items.push(...page.items);
    after = page.next;
  } while (after);
  return items;
}
$("projects").hidden = evolution;
$("space").onchange = run(scopeChanged);
$("project").onchange = run(() => {
  forgetResult();
  return load("queue");
});
$("refresh").onclick = run(() => load(mode));
$("logout").onclick = disconnect;
$("back").onclick = () => {
  const previous = selected;
  clear();
  previous?.focus();
  window.scrollTo(0, scroll || 0);
};
document
  .querySelector('a[href="' + (evolution ? "/evolution/" : "/review/") + '"]')
  .setAttribute("aria-current", "page");
$("section").textContent = evolution ? "EVOLUTION CENTER" : "KNOWLEDGE REVIEW";
document.title =
  (document.querySelector("h1").textContent = evolution ? "개념 변경" : "지식 검토") + " · zaevis";
$("intro").textContent = evolution
  ? "개념을 추가하기 전에 기존 기록에 미치는 영향과 변경 근거를 확인하세요."
  : "원본과 현재 기록을 비교하고 정본에 반영할 내용을 결정하세요.";
async function load(which, after) {
  clear();
  note();
  mode = which;
  selected = null;
  const tabs = evolution
    ? { queue: "변경 제안", new: "새 제안" }
    : { queue: "검토 대기", new: "원본", archive: "보관 요청" };
  list.replaceChildren();
  $("modes").replaceChildren(
    ...Object.entries(tabs).map(([k, v]) => {
      const b = button(v, () => load(k));
      if (k === mode) b.className = "selected";
      return b;
    }),
  );
  detail.append(
    el("h2", "항목을 선택하세요"),
    el("p", "목록에서 선택하면 근거와 가능한 작업이 표시됩니다."),
  );
  const path =
    mode === "archive"
      ? "knowledge"
      : mode === "new"
        ? evolution
          ? "evolution/definitions"
          : "review/sources"
        : evolution
          ? "evolution/proposals"
          : "review/proposals";
  const data = await api(path, null, null, after ? { after } : {});
  if (data.can_submit === false) {
    for (const tab of $("modes").children) if (tab.textContent !== tabs.queue) tab.hidden = true;
    if (mode !== "queue") throw new Error("제안 권한이 없습니다.");
  }
  for (const item of data.items) {
    const p = item.record?.proposal;
    const title =
      item.title || item.concept?.definition || item.excerpt || (p ? human(p.candidate) : item.type_id);
    const status =
      item.status ||
      p?.operation ||
      (item.concept ? "준비된 정의" : item.ref ? "관리 원본" : "버전 " + item.current_revision);
    const b = button((title || "자료").slice(0, 90), async () => {
      clear();
      forgetResult();
      scroll = window.scrollY;
      selected = b;
      for (const row of list.children) row.classList.toggle("selected", row === b);
      $("desk").classList.add("open");
      document.querySelector("article").focus();
      if (mode === "archive") return archive(item);
      if (mode === "new") return evolution ? add(item.concept, data.revision) : preview(item);
      return evolution ? change(item.id) : knowledge(p.id);
    });
    b.prepend(el("span", nameOf(status)));
    list.append(b);
  }
  if (!data.items.length)
    list.append(el("p", mode === "new" ? "준비된 자료가 없습니다." : "표시할 항목이 없습니다."));
  if (after) list.append(button("첫 페이지", () => load(mode)));
  if (data.next) list.append(button("다음 페이지", () => load(mode, data.next)));
}
async function knowledge(id) {
  const d = await api("review/proposals/" + id);
  const p = d.view.record.proposal;
  const { status, conflict } = d.view.record;
  detail.replaceChildren(
    el("small", status === "rejected" ? "반려됨" : nameOf(status)),
    el("h2", nameOf(p.operation)),
  );
  if (status === "conflict") {
    const reason = conflictReasons[conflict?.kind] ?? "현재 기록과 충돌합니다.";
    detail.append(card(el("p", reason + " " + conflictAdvice)));
  }
  if (d.prior)
    detail.append(
      card(el("b", "현재 비교 기준 · 버전 " + p.expected_revision), el("p", human(d.prior.candidate))),
    );
  if (p.candidate) detail.append(el("p", human(p.candidate)), more("유효 기간", p.candidate.validity));
  if (p.reason) detail.append(el("p", p.reason));
  detail.append(proof(d.evidence), more("비교 및 검토 이력", d.view));
  if (!d.actions.length) return;
  const check = el("input");
  check.type = "checkbox";
  const reason = el("textarea");
  if (p.candidate) detail.append(field("근거가 이 내용을 뒷받침함을 확인했습니다 ", check));
  detail.append(field("검토 의견", reason));
  const actions = el("div", null, "actions");
  for (const choice of d.actions) {
    const withdraw = choice === "withdraw";
    actions.append(
      button(
        nameOf(choice),
        () =>
          confirmWrite(
            nameOf(choice),
            nameOf(p.operation) + " · " + human(p.candidate || d.prior?.candidate) + "\n" + reason.value,
            "proposals/" + id + (withdraw ? "/withdraw" : "/review"),
            withdraw
              ? {}
              : {
                  choice,
                  evidence_support_confirmed: choice === "approve" && check.checked,
                  explanation: reason.value || null,
                },
            withdraw ? "knowledge.withdraw" : "knowledge.review",
            () => knowledge(id),
          ),
        choice === "approve",
      ),
    );
  }
  detail.append(actions);
}
async function archive(item) {
  const current = await api("knowledge/" + item.id, null, null, { revision: item.current_revision });
  const reason = el("textarea");
  detail.append(
    el("h2", "보관 요청"),
    el("p", human(current.revision.candidate)),
    field("보관 사유", reason),
  );
  if (item.lifecycle === "active")
    detail.append(
      button("보관 제안", () => {
        if (!reason.value.trim()) throw new Error("보관 사유를 입력하세요.");
        confirmWrite(
          "보관 제안",
          "버전 " + item.current_revision + " · " + reason.value,
          "review/archive",
          {
            proposal_id: uid(),
            asset_id: item.id,
            revision: item.current_revision,
            reason: reason.value,
          },
          "knowledge.submit",
        );
      }),
    );
}
function modelReview(item, request) {
  const panel = card(el("b", "오프라인 합성 평가"));
  const show = button("모델 후보 보기", async () => {
    clear();
    $("desk").classList.add("open");
    const result = await api("review/llm-preview", request);
    detail.append(
      el("h2", "모델 후보 · 미확정"),
      el(
        "p",
        "인용 위치가 일치해도 내용의 타당성은 별도 검토가 필요합니다. 모델 후보는 직접 제출할 수 없습니다.",
      ),
    );
    for (const issue of result.extraction.issues) detail.append(el("p", "추출 보류 · " + issue.code));
    for (const row of result.report.candidates) {
      const candidate = result.extraction.candidates.find((c) => c.fingerprint === row.fingerprint).value
        .candidate;
      const citation = result.citations[row.fingerprint];
      detail.append(
        card(
          el("b", nameOf(row.recommendation)),
          el("p", human(candidate)),
          el("blockquote", citation.text),
          el("small", citation.locator),
          el("p", "근거 상태 · " + row.support),
          more("기존 기록과 충돌 비교", row),
        ),
      );
    }
    detail.append(
      button("수동 원본 다시 검토", async () => {
        clear();
        $("desk").classList.add("open");
        await preview(item);
      }),
    );
  });
  panel.append(show);
  return panel;
}
async function preview(item) {
  const request = { id: uid(), source: item.ref };
  const { draft, digest, offline_preview } = await api("review/preview", request);
  const rows = draft.report.candidates;
  detail.append(el("h2", "전체 배치 검토"), proof([item]));
  if (offline_preview) detail.append(modelReview(item, request));
  const blocked = rows.some((r) =>
    r.batch.some((m) => ["conflicting_value", "uncertain_identity_or_equivalence"].includes(m.relation)),
  );
  if (blocked || !rows.length)
    detail.append(el("p", "후보를 제출할 수 없습니다. 원본과 배치 충돌을 확인하세요."));
  detail.append(more("검증 정보", { issues: draft.extraction.issues, reasons: draft.report.reasons }));
  for (const row of rows) {
    const candidate = draft.extraction.candidates.find((v) => v.fingerprint === row.fingerprint).value
      .candidate;
    const box = card(
      el("b", nameOf(row.recommendation)),
      el("p", human(candidate)),
      more("유효 기간 및 충돌", { validity: candidate.validity, ...row }),
    );
    const reason = el("textarea");
    const conflict = row.recommendation === "review_conflict";
    const matches = row.canonical.filter(
      (m) => m.relation === (conflict ? "conflicting_value" : "additional_evidence"),
    );
    for (const m of row.canonical) {
      const old = await api("knowledge/" + m.asset_id, null, null, { revision: m.revision });
      box.append(el("b", "비교 기록 · 버전 " + m.revision), el("p", human(old.revision.candidate)));
    }
    const evidenceChange = el("select");
    evidenceChange.add(option("기존 근거 유지", "preserve"));
    evidenceChange.add(option("근거 정정", "correct"));
    evidenceChange.add(option("기존 근거 철회", "withdraw"));
    if (conflict) box.append(field("근거 처리", evidenceChange), field("정정 사유", reason));
    if (
      row.support === "match" &&
      !blocked &&
      ["create", "add_evidence", "review_conflict"].includes(row.recommendation) &&
      (!conflict || new Set(matches.map((m) => m.asset_id)).size === 1)
    ) {
      const targets =
        row.recommendation === "create"
          ? [null]
          : matches.filter((m) => m.current_revision === m.revision);
      for (const m of targets)
        box.append(
          button(
            "검토 요청" + (m ? " · " + m.asset_id.slice(0, 8) : ""),
            () => {
              if (conflict && !reason.value.trim()) throw new Error("정정 사유를 입력하세요.");
              const selection = {
                proposal_id: uid(),
                fingerprint: row.fingerprint,
                target_id: m?.asset_id,
                expected_revision: m?.revision,
                reason: reason.value || null,
                evidence_change: evidenceChange.value,
              };
              confirmWrite(
                "검토 요청",
                human(candidate) + "\n" + (m ? m.asset_id + " · 버전 " + m.revision : "신규 기록"),
                "review/submit",
                { ...request, digest, selection },
                "knowledge.submit",
              );
            },
            true,
          ),
        );
    }
    detail.append(box);
  }
}
async function add(concept, revision) {
  const sources = await all("review/sources");
  const select = el("select"),
    reason = el("textarea");
  select.add(option("근거 선택", ""));
  sources.forEach((s, i) => select.add(option(s.excerpt.slice(0, 90), i)));
  const evidence = el("div");
  select.onchange = () =>
    evidence.replaceChildren(...(select.value ? [proof([sources[select.value]])] : []));
  detail.append(
    el("h2", concept.definition),
    more("정의와 스키마", concept),
    field("관리 원본", select),
    evidence,
    field("변경 이유", reason),
    button(
      "변경 제안 제출",
      () => {
        if (!select.value || !reason.value.trim()) throw new Error("근거와 변경 이유를 확인하세요.");
        confirmWrite(
          "변경 제안 제출",
          concept.definition + " · " + reason.value,
          "evolution/proposals",
          {
            id: uid(),
            revision,
            definition: concept.ref,
            reason: reason.value,
            source: sources[select.value].ref,
          },
          "evolution.submit",
        );
      },
      true,
    ),
  );
}
function impact(plan) {
  return (
    "Registry " +
    plan.before_revision +
    " → " +
    plan.after.revision +
    " · 영향 대상 " +
    plan.targets.length +
    "건" +
    (plan.ambiguous.length ? " · 확인 필요 " + plan.ambiguous.join(", ") : "")
  );
}
async function change(id) {
  const path = "evolution/proposals/" + id;
  const d = await api(path);
  const p = d.record.proposal;
  const title = d.definitions.map((c) => c?.definition).join(", ");
  detail.replaceChildren(
    el("small", nameOf(d.status)),
    el(
      "h2",
      p.kind === "add"
        ? d.applied
          ? title + " 개념을 추가했습니다"
          : title + " 개념을 추가할까요?"
        : p.kind,
    ),
    el("p", p.plan),
    proof(d.evidence),
    more("현재 Registry와 제안 정의", { current: d.baseline, proposed: d.definitions }),
    more("원 제안과 결정 이력", d.record),
  );
  if (!d.fresh && !d.applied)
    detail.append(el("p", "기준 버전이 변경됐습니다. 새 제안으로 다시 검토하세요."));
  if (p.kind !== "add") detail.append(el("p", "추가 외의 변경은 읽기 전용입니다."));
  for (const w of d.plans) {
    const plan = w.plan;
    const box = card(el("b", nameOf(w.state)), el("p", impact(plan)), more("계획 및 실행 이력", w));
    const action =
      w.state === "awaiting_execution_approval"
        ? "approve"
        : w.state === "ready_to_apply"
          ? "apply"
          : null;
    if (action && d.actions.includes(action)) {
      const label = action === "approve" ? "실행 승인" : "지금 적용";
      box.append(
        button(
          label,
          () =>
            confirmWrite(
              label,
              title +
                "\n" +
                impact(plan) +
                "\n계획 " +
                plan.id +
                (action === "approve"
                  ? "\n승인해도 아직 적용되지 않습니다."
                  : "\n활성 Registry가 변경됩니다."),
              "evolution/plans/" + plan.id + "/" + action,
              { digest: plan.hash },
              "activation." + action,
              () => change(id),
            ),
          true,
        ),
      );
    }
    if (w.state === "stale")
      box.append(el("p", "기존 승인은 사용할 수 없습니다. 근거와 영향을 다시 확인하세요."));
    detail.append(box);
  }
  const controls = el("div", null, "actions");
  const reason = el("textarea");
  if (d.actions.includes("keep")) detail.append(field("결정 사유", reason));
  for (const action of ["keep", "defer"])
    if (d.actions.includes(action))
      controls.append(
        button(nameOf(action), () =>
          confirmWrite(
            nameOf(action),
            title + "\n" + reason.value,
            path + "/review",
            { choice: action, digest: d.record.plan_hash, explanation: reason.value || null },
            "evolution.review",
            () => change(id),
          ),
        ),
      );
  const dry = el("div");
  if (d.actions.includes("preview"))
    controls.append(
      button("영향 미리보기", async () => {
        const body = { id: uid() };
        const { plan } = await api(path + "/preview", body);
        dry.replaceChildren(el("h3", impact(plan)), more("실행 계획", plan));
        if (d.actions.includes("prepare") && !plan.targets.length && !plan.ambiguous.length)
          dry.append(
            button(
              "계획 저장",
              () =>
                confirmWrite(
                  "계획 저장",
                  impact(plan),
                  path + "/prepare",
                  body,
                  "activation.prepare",
                  async () => {
                    const { workflow } = await api("evolution/plans/" + body.id);
                    await change(id);
                    if (plan.hash !== workflow.plan.hash)
                      note("계획이 변경됐습니다. 저장된 계획을 다시 확인하세요.", true);
                  },
                ),
              true,
            ),
          );
      }),
    );
  detail.append(controls, dry);
}
