const {chromium}=require("playwright");
const assert=require("node:assert/strict");
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
 try{
  const page=await browser.newPage({viewport:{width:920,height:720}});
  page.setDefaultTimeout(5000);
  page.on("dialog",d=>d.accept());
  const login=async()=>{
   await page.fill("#workspace",process.env.WORKSPACE);
   await page.fill("#token",process.env.USER_TOKEN);
   await page.click("#login button");
  };
  await page.goto(process.env.BASE+"/connections/");
  await login();
  await page.waitForSelector("article");
  assert.equal(await page.inputValue("#token"),"");
  assert(!(await page.content()).includes(process.env.USER_TOKEN));
  await page.click("summary");
  await page.fill(".project",process.env.PROJECT);
  await page.fill(".expires","2099-01-01T12:00");
  await page.check("input[value=read]");
  await page.click(".apply");
  await page.getByText(/만료 예정/).waitFor();
  assert((await page.innerText("li")).includes(process.env.PROJECT));
  await page.click("summary");
  await page.click(".remove");
  await page.getByText("권한 없음",{exact:true}).waitFor();
  await page.click("summary");
  await page.click(".rotate");
  await page.getByText(/세대 2/).waitFor();
  await page.click("summary");
  await page.click(".revoke");
  await page.getByText("폐기됨").waitFor();
  await page.click("#add");
  await page.waitForSelector("article:nth-child(2)");
  await page.click("#clear");
  let release,received;
  const wait=new Promise(resolve=>{release=resolve});
  const seen=new Promise(resolve=>{received=resolve});
  await page.route("**/v2/connections",async route=>{
    const response=await route.fetch();received();await wait;await route.fulfill({response});
  });
  await login();
  await seen;
  await page.fill("#workspace","changed");
  const delivered=page.waitForResponse(r=>r.url().endsWith("/v2/connections"));
  release();await delivered;
  await page.waitForTimeout(150);
  assert.equal(await page.locator("article").count(),0);
  assert.equal(await page.innerText("#status"),"");
  assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length),0);
 }finally{await browser.close()}
})().catch(()=>{console.error("Connection management check failed");process.exitCode=1});
