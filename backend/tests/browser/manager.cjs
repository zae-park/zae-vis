const {chromium}=require("playwright");
const assert=require("node:assert/strict");
const {BASE,USER_TOKEN,WORKSPACE,OTHER,PROFILE,SECOND}=process.env;
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
  try {
    const page=await browser.newPage();
    page.setDefaultTimeout(6500);
    page.on("dialog",d=>d.accept());
    const url="**/v2/connections";
    const login=async(w=WORKSPACE,key=USER_TOKEN)=>{
      await page.fill("#workspace",w);
      await page.fill("#token",key);
      await page.click("#login button");
      if(w===WORKSPACE && key===USER_TOKEN) await page.waitForSelector("#desk");
      else await page.getByText(/로그인할 수 없습니다/).waitFor();
    };
    const card=id=>page.locator('[data-id="'+id+'"]');
    const mutate=async(id,name)=>{
      await card(id).locator(".advanced summary").click();
      await card(id).locator("."+name).click();
    };
    const alert=page.locator("#warnings");
    const count=async n=>{
      await page.waitForFunction(n=>document.querySelectorAll("#warnings button").length===n,n);
    };
    const writes=[];
    page.on("request",r=>{
      if(!r.url().endsWith("/v2/connections")) return;
      const op=r.postDataJSON().operation;
      if(op!=="list") writes.push(op);
    });
    async function disconnect(action,holdList=false) {
      let release,received;
      const hold=new Promise(r=>release=r),sent=new Promise(r=>received=r);
      await page.route(url,async r=>{
        const response=await r.fetch();
        assert.equal(response.status(),200);
        if(holdList && r.request().postDataJSON().operation!=="list") return r.fulfill({response});
        received();
        await hold;
        await r.fulfill({response});
      },{times:holdList?2:1});
      await action();
      await sent;
      await page.click("#clear");
      assert.match(await alert.innerText(),/수동 확인 필요/);
      assert(!(await page.content()).includes(PROFILE));
      const done=page.waitForResponse(r=>r.url().endsWith("/v2/connections"));
      release();
      await done;
      assert.equal(await page.locator("article").count(),0);
    }
    await page.goto(BASE+"/connections/");
    await login();
    // Registry commit precedes delivery. A second click cannot send another register.
    await disconnect(()=>page.evaluate(()=>{
      document.querySelector("#add").click();
      document.querySelector("#add").click();
    }));
    await login(OTHER);
    await login(WORKSPACE,"wrong");
    assert.match(await alert.innerText(),/1건/);
    assert(!(await page.content()).includes(PROFILE));
    await login();
    assert(await page.isDisabled("#add"));
    assert.equal(await page.locator("article").count(),3);
    await disconnect(()=>mutate(PROFILE,"remove"),true);
    await login();
    await count(2);
    assert.match(await alert.innerText(),/현재 상태 일치/);
    assert(await card(PROFILE).locator(".remove").isDisabled());
    assert.equal(await card(PROFILE).locator("li").innerText(),"권한 없음");
    await alert.locator("button").last().click();
    await count(1);
    assert(await page.isDisabled("#add"));
    await alert.locator("button").click();
    await page.waitForSelector("#desk");
    await count(0);
    // A fabricated successful replace cannot be a receipt.
    await page.route(url,r=>r.fulfill({json:{connections:[]}}),{times:1});
    await mutate(SECOND,"remove");
    await page.getByText(/결과를 확인할 수 없습니다/).waitFor();
    await login();
    assert.equal(await card(SECOND).locator(".task").count(),6+1);
    assert.match(await alert.innerText(),/결과 특정 불가/);
    await alert.locator("button").click();
    await page.waitForSelector("#desk");
    // No send, then a committed revoke whose follow-up cannot be delivered.
    await page.route(url,r=>r.abort(),{times:1});
    await mutate(SECOND,"rotate");
    await page.getByText(/결과를 확인할 수 없습니다/).waitFor();
    await login();
    assert.match(await card(SECOND).locator(".generation").textContent(),/세대 1/);
    await alert.locator("button").click();
    await page.waitForSelector("#desk");
    await page.route(url,async r=>{
      if(r.request().postDataJSON().operation==="list") return r.abort();
      await r.continue();
    },{times:2});
    await mutate(SECOND,"revoke");
    await page.getByText(/결과를 확인할 수 없습니다/).waitFor();
    await login();
    assert.match(await alert.innerText(),/현재 상태 일치/);
    assert.match(await card(SECOND).locator("strong").innerText(),/폐기됨/);
    assert.deepEqual(writes,["register","replace","replace","rotate","revoke"]);
    await page.reload();
    await page.getByText(/재시작이나 새로고침/).waitFor();
    assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length),0);
    assert.equal(await page.inputValue("#token"),"");
    assert(!(await page.content()).includes(PROFILE));
    for(const body of ["x".repeat(1048577),'{"connections":[],"connections":[]}', '{"connections":[],"extra":1}']) {
      await page.route(url,r=>r.fulfill({contentType:"application/json",body}),{times:1});
      await page.fill("#workspace",WORKSPACE);
      await page.fill("#token",USER_TOKEN);
      await page.click("#login button");
      await page.getByText(/로그인할 수 없습니다/).waitFor();
      assert.equal(await page.locator("article").count(),0);
    }
  } finally {await browser.close()}
})().catch(e=>{console.error(e.name,e.stack.match(/manager\.cjs:\d+/g));process.exitCode=1});
