const {chromium}=require("playwright");
const assert=require("node:assert/strict");
const {BASE,WORKSPACE,PROJECT,USER_TOKEN,STATE,PHASE1_BROWSER_SCREENSHOTS:dir}=process.env;
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
 try {
  const page=await browser.newPage({viewport:{width:1280,height:900}});
  page.setDefaultTimeout(4500);
  const external=[];
  await page.route("**/*",r=>{
    if(new URL(r.request().url()).origin===BASE) return r.continue();
    external.push(true);
    return r.abort();
  });
  const login=async token=>{
    await page.fill("#workspace",WORKSPACE);
    if(page.url().endsWith("/tasks/")) await page.fill("#project",PROJECT);
    await page.fill("#token",token);
    await page.press("#token","Enter");
  };
  const click=async name=>page.getByRole("button",{name,exact:true}).press("Enter");
  await page.goto(BASE+"/tasks/");
  await login("unauthorized");
  await page.getByText(/조회 불가/).waitFor();
  await login(USER_TOKEN);
  if (STATE==="empty") {
    await page.getByText(/표시할 항목이 없습니다/).waitFor();
    return;
  }
  if (STATE==="만료") {
    await page.getByText(/ · 만료$/).first().waitFor();
    return;
  }
  if (STATE==="차단") {
    await page.getByText(/현재 · 차단/).waitFor();
    return;
  }
  await click("상세 보기");
  await page.getByText("현재 · "+STATE,{exact:false}).first().waitFor();
  assert.equal(await page.inputValue("#token"),"");
  assert(!(await page.content()).includes(USER_TOKEN));
  await click("판 이력");
  await page.getByText("다음 페이지").waitFor();
  await click("다음 페이지");
  await page.getByText(/^과거 r1 /).waitFor();
  await click("체크포인트");
  await page.locator("#results summary").filter({hasText:"observed"}).first().click();
  await page.getByText("과거 메모 · 결정 · 테스트").first().waitFor();
  await click("보낸 인계 · 받은 인계");
  await page.getByText("accepted · closed").waitFor();
  await page.getByText("수락 후 체크포인트").click();
  await page.getByText("현재 검증된 근거",{exact:false}).first().click();
  for(const width of [1280,390,320]){
    await page.setViewportSize({width,height:840});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    if(width!==320) await page.screenshot({path:dir+"/tasks-"+width+".png",fullPage:true});
  }
  const url="**/v2/task-operations";
  let release,seen;
  const hold=new Promise(r=>{release=r}),sent=new Promise(r=>{seen=r});
  await page.route(url,async route=>{
    const response=await route.fetch();
    seen();
    await hold;
    await route.fulfill({response}).catch(()=>{});
  },{times:1});
  await click("새로고침");
  await sent;
  await click("연결 해제");
  await login(USER_TOKEN);
  await page.getByText("상세 보기").waitFor();
  release();
  await page.waitForTimeout(100);
  assert.equal(await page.getByText("accepted · closed").count(),0);
  // Mutate real projections only after the local server has authorized them.
  for (const [view,alter] of [
    ["detail",d=>d.current.evidence[0].storage_ref="SYNTHETIC_PRIVATE_FIELD"],
    ["list",d=>d.items[0].evidence[0].sha256="bad-digest"],
    ["list",d=>d.after=PROJECT],
    ["list",d=>d.items[0].task.scope.project_id=WORKSPACE],
    ["list",d=>d.items[0].task.details.criteria[0].evidence.push(PROJECT)],
    ["list",d=>d.items[0].evidence[0].provenance.push({locator:"whole"})],
    ["list",d=>d.items[0].evidence.push(d.items[0].evidence[0])],
    ["list",d=>d.query.extra="invalid"],
    ["offer",d=>d.items[0].source.notes.tests.push({result:"passed"})],
    ["offer",d=>d.items[0].successor.notes.summary="unrelated"],
    ["offer",d=>d.items[0].offer.target_id=PROJECT],
    ["list",d=>d.items.push(d.items[0])],
    ["offer",d=>Object.assign(d.items[0].successor.task,{revision:99,fence:99})]
  ]) {
    if(view==="offer") {
      await click("상세 보기");
      await page.getByText("보낸 인계 · 받은 인계").waitFor();
    }
    await page.route(url,async route=>{
      const response=await route.fetch(), data=await response.json();
      alter(data);
      await route.fulfill({json:data});
    },{times:1});
    await click(view==="detail"?"상세 보기":view==="offer"?"보낸 인계 · 받은 인계":"새로고침");
    await page.getByText(/조회 불가/).waitFor();
    assert.equal(await page.innerText("#results"),"");
    assert(!(await page.content()).includes("SYNTHETIC_PRIVATE_FIELD"));
    await login(USER_TOKEN);
    await page.getByText("상세 보기").waitFor();
  }
  for(const body of ["{}","x".repeat(1048577)]) {
    await page.route(url,r=>r.fulfill({contentType:"application/json",body}),{times:1});
    await click("새로고침");
    await page.getByText(/조회 불가/).waitFor();
    assert.equal(await page.innerText("#results"),"");
    await login(USER_TOKEN);
    await page.getByText("상세 보기").waitFor();
  }
  await click("연결 해제");
  assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length),0);
  await page.goto(BASE+"/connections/");
  let sentChanges=0, allow=false;
  page.on("dialog",d=>allow ? d.accept() : d.dismiss());
  page.on("request",r=>{if(r.postDataJSON()?.operation==="replace") sentChanges++});
  await login(USER_TOKEN);
  const profile=page.locator("article").first();
  await profile.locator(".edit summary").click();
  assert.equal(await profile.locator(".task:visible").count(),6);
  await profile.locator(".apply").click();
  assert.equal(sentChanges,0);
  allow=true;
  await profile.locator(".apply").click();
  await page.locator("#status").filter({hasText:"권한 변경 완료"}).waitFor();
  assert.equal(sentChanges,1);
  assert.equal(external.length,0);
 }finally{await browser.close()}
})().catch(e=>{console.error(e.message.split("Call log")[0],e.stack.match(/tasks\.cjs:\d+/g));process.exitCode=1});
