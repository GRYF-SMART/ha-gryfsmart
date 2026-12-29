const {test} = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs/promises");
const {chromium} = require(process.env.GRYFSMART_PLAYWRIGHT || "playwright");

const button = (root,name) => root.getByRole("button",{name,exact:true});
const frontend = path.join(__dirname,"../custom_components/gryfsmart/frontend");
const launch = () => chromium.launch({headless:true,executablePath:process.env.GRYFSMART_CHROME || undefined});

async function setup(browser) {
  const page = await browser.newPage({viewport:{width:360,height:800}});
  const errors = [];
  page.on("pageerror",error=>errors.push(error.message));
  page.setDefaultTimeout(5000);
  await page.route("**/*",async route=>{
    const url = new URL(route.request().url());
    assert.equal(url.origin,"http://gryfsmart.test");
    const file = url.pathname.slice(1);
    if (!file) return route.fulfill({contentType:"text/html",body:"<main></main>"});
    assert.match(file,/^[a-z-]+\.js$/);
    return route.fulfill({contentType:"text/javascript",body:await fs.readFile(path.join(frontend,file),"utf8")});
  });
  await page.goto("http://gryfsmart.test/");
  await page.addScriptTag({url:"http://gryfsmart.test/panel.js",type:"module"});
  await page.evaluate(async ()=>{
    await customElements.whenDefined("gryfsmart-config");
    window.panel = document.createElement("gryfsmart-config");
    window.calls = [];
    window.simulate = "";
    window.project = {name:"Dom testowy",local_uuid:"test-id",current_revision:3};
    const net = (entry,title)=>({entry,title,version:"0.3.24",connection:{transport:"serial",connected:true,session:"ready"},
      modules:[{id:1,model:"R0806T",firmware:"40",editable:true,online:true,thermostats:0,names:{}}]});
    const networks = [net("first","Garaż"),net("second","Dom HA")];
    window.states = {
      first:{state:"pilot",name:"",mode:"waiting",count:0},
      second:{state:"off",name:"",mode:"waiting",count:0},
    };
    panel.hass = {callWS:async message=>{
      calls.push(structuredClone(message));
      const {type,entry,action} = message;
      if (type==="gryfsmart/config" && action==="modules" || type==="gryfsmart/names" && action==="list")
        return structuredClone(networks);
      if (type==="gryfsmart/system_entities") return [];
      if (type==="gryfsmart/firmware") return {state:"idle",progress:0,busy:false,pending:"",prepared:false};
      if (type==="gryfsmart/cloud") {
        if (action==="status" || action==="logout") return {signed_in:false};
        if (action==="login") return {signed_in:true,user:{username:"test"}};
        if (action==="projects") return {projects:[project],next_after_id:null};
        if (action==="versions") return {versions:[{revision:3},{revision:2}],next_before_revision:null};
        if (action==="preview") return {name:project.name,revision:message.revision,current_revision:3,
          modules:networks[1].modules,token:"preview-"+entry+"-"+message.revision,names:0,rooms:0};
      }
      if (type!=="gryfsmart/monitoring") throw Error("Unexpected request");
      if (action==="status") return structuredClone(states[entry]);
      if (simulate==="bad-key") throw {code:"bad-key",message:"Klucz nie pasuje do projektu."};
      if (simulate==="delay") await new Promise(resolve=>window.finish=resolve);
      states[entry]={name:project.name,state:action==="pause"?"paused":"running",count:1,
        mode:"ok",last_sent:1747485024,last_scan:1747485014};
      return structuredClone(states[entry]);
    }};
    document.querySelector("main").append(panel);
  });
  const cloud = page.locator("gryfsmart-cloud-projects");
  const cards = page.locator("#connections gryfsmart-monitoring");
  await page.locator("#connections .branch-head").first().click();
  await page.locator("#connections .branch-head").nth(1).click();
  const main = cards.nth(1);
  const preview = cloud.locator("gryfsmart-monitoring");
  await button(main,"Wybierz projekt w chmurze").click();
  assert.equal(await page.getByLabel("Instalacja nazw").inputValue(),"second");
  await cloud.getByLabel("Login lub e-mail chmury").fill("tester");
  await cloud.getByLabel("Hasło chmury GRYFSMART").fill("dummy");
  await button(cloud,"Zaloguj do chmury").click();
  await cloud.getByLabel("Projekt w chmurze",{exact:true}).selectOption("test-id");
  await page.waitForFunction(()=>panel.cloudComponent().q(".revision").value==="3");
  await button(cloud,"Pobierz podgląd").click();
  await button(preview,"Włącz monitoring").waitFor();
  const mutations = ()=>page.evaluate(()=>calls.filter(m=>m.type==="gryfsmart/monitoring" && m.action!=="status"));
  return {page,cloud,cards,main,preview,errors,mutations};
}

test("one-click pairing requires confirmation, respects YAML and keeps local controls after logout",async()=>{
  const browser = await launch();
  try {
    const {page,cloud,cards,main,preview,errors,mutations}=await setup(browser);
    assert.equal(await page.getByText("Audyt reguł i monitor komunikacji",{exact:true}).count(),2);
    assert(await cards.first().getByText(/Drugi nadawca/).isVisible());
    assert.equal(await cards.first().getByRole("button").count(),1);
    assert(await preview.getByLabel("Klucz GRYF360").isHidden());
    assert.deepEqual(await mutations(),[]);
    let prompt;
    page.once("dialog",dialog=>{prompt=dialog.message();return dialog.dismiss();});
    await button(preview,"Włącz monitoring").click();
    assert.match(prompt,/Dom testowy/);
    assert.match(prompt,/Dom HA/);
    assert.deepEqual(await mutations(),[]);
    page.once("dialog",dialog=>dialog.accept());
    await button(preview,"Włącz monitoring").click();
    await main.getByText(/Potwierdzony raport/).waitFor();
    await button(preview,"Wstrzymaj monitoring").waitFor();
    assert.deepEqual(await mutations(),[{type:"gryfsmart/monitoring",action:"enable",entry:"second",token:"preview-second-3"}]);
    page.once("dialog",dialog=>dialog.dismiss());
    await button(main,"Wstrzymaj monitoring").click();
    assert.equal((await mutations()).length,1);
    page.once("dialog",dialog=>dialog.accept());
    await button(main,"Wstrzymaj monitoring").click();
    await button(preview,"Wznów monitoring").waitFor();
    await button(cloud,"Wyloguj z chmury").click();
    page.once("dialog",dialog=>dialog.accept());
    await button(main,"Wznów monitoring").click();
    await button(main,"Wstrzymaj monitoring").waitFor();
    assert.deepEqual((await mutations()).slice(1),["pause","resume"].map(action=>({type:"gryfsmart/monitoring",action,entry:"second"})));
    assert.deepEqual(await page.evaluate(()=>calls.filter(m=>m.type==="gryfsmart/config" && m.action!=="modules")),[]);
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
});

test("manual key is masked, validated, cleared on failure and never put in browser storage",async()=>{
  const browser = await launch();
  try {
    const {page,preview,main,errors,mutations}=await setup(browser);
    await button(preview,"Mam już klucz").click();
    const input=preview.getByLabel("Klucz GRYF360");
    assert.equal(await input.getAttribute("type"),"password");
    assert.equal(await input.getAttribute("autocomplete"),"off");
    await input.fill("a".repeat(32));
    await button(preview,"Połącz z kluczem").click();
    assert.equal(await input.inputValue(),"");
    assert.deepEqual(await mutations(),[]);
    for (const width of [320,390,1280]) {
      await page.setViewportSize({width,height:800});
      assert(await preview.evaluate(card=>card.scrollWidth<=card.clientWidth+1&&card.getBoundingClientRect().right<=innerWidth));
    }
    await page.evaluate(()=>window.simulate="bad-key");
    const key="ba".repeat(32);
    await input.fill(key);
    page.once("dialog",dialog=>dialog.accept());
    await button(preview,"Połącz z kluczem").click();
    await preview.getByText(/Klucz nie pasuje/).waitFor();
    assert.equal(await input.inputValue(),"");
    assert(!(await preview.evaluate(card=>card.shadowRoot.innerHTML)).includes(key));
    await page.evaluate(()=>window.simulate="");
    await input.fill(key);
    page.once("dialog",dialog=>dialog.accept());
    await button(preview,"Połącz z kluczem").click();
    await button(main,"Wstrzymaj monitoring").waitFor();
    assert(await input.isHidden());
    assert.equal(await input.inputValue(),"");
    assert.deepEqual((await mutations()).at(-1),{type:"gryfsmart/monitoring",action:"enable",entry:"second",token:"preview-second-3",key});
    assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length),0);
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
});

test("historical revisions cannot pair, pending retries omit the key and late replies stay scoped",async()=>{
  const browser = await launch();
  try {
    const {page,cloud,preview,main,errors,mutations}=await setup(browser);
    await button(preview,"Mam już klucz").click();
    await preview.getByLabel("Klucz GRYF360").fill("c".repeat(64));
    const field=await preview.getByLabel("Klucz GRYF360").elementHandle();
    await cloud.getByLabel("Wersja projektu").selectOption("2");
    assert.equal(await field.evaluate(e=>e.value),"");
    await button(cloud,"Pobierz podgląd").click();
    await preview.getByText(/otwórz najnowszą wersję/).waitFor();
    assert(await button(preview,"Włącz monitoring").isHidden());
    await page.evaluate(()=>{states.second.state="pending";simulate="delay";});
    await cloud.getByLabel("Wersja projektu").selectOption("3");
    await button(cloud,"Pobierz podgląd").click();
    await button(preview,"Ponów połączenie").waitFor();
    assert(await button(preview,"Mam już klucz").isHidden());
    page.once("dialog",dialog=>dialog.accept());
    await button(preview,"Ponów połączenie").click();
    await page.waitForFunction(()=>typeof finish==="function");
    await page.getByLabel("Instalacja nazw").selectOption("first");
    await page.evaluate(()=>finish());
    await button(main,"Wstrzymaj monitoring").waitFor();
    assert.equal(await preview.count(),0);
    assert.deepEqual(await mutations(),[{type:"gryfsmart/monitoring",action:"enable",entry:"second",token:"preview-second-3"}]);
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
});

test("a paused project can update its list from the latest preview, and an unrelated pending attempt is explained",async()=>{
  const browser = await launch();
  try {
    const {page,cloud,preview,main,errors,mutations}=await setup(browser);
    await page.evaluate(()=>{states.second={state:"paused",name:project.name,count:2};});
    await button(preview,"Odśwież stan").click();
    const update = button(preview,"Zaktualizuj listę modułów i wznów");
    await update.waitFor();
    assert(await button(preview,"Wznów monitoring").isVisible());
    let question;
    page.once("dialog",dialog=>{question=dialog.message();return dialog.dismiss();});
    await update.click();
    assert.match(question,/Zastąpić listę.*Dom HA.*Dom testowy/);
    assert.deepEqual(await mutations(),[]);
    await cloud.getByLabel("Wersja projektu").selectOption("2");
    await button(cloud,"Pobierz podgląd").click();
    await button(preview,"Wznów monitoring").waitFor();
    assert(await update.isHidden());
    await cloud.getByLabel("Wersja projektu").selectOption("3");
    await button(cloud,"Pobierz podgląd").click();
    page.once("dialog",dialog=>dialog.accept());
    await update.click();
    await button(main,"Wstrzymaj monitoring").waitFor();
    await page.evaluate(()=>{states.second={state:"pending",name:"Inna inwestycja",message:"Ponów próbę."};});
    await button(preview,"Odśwież stan").click();
    await preview.getByText(/wznowić poprzednią próbę.*Inna inwestycja/).waitFor();
    page.once("dialog",dialog=>dialog.accept());
    await button(preview,"Włącz monitoring").click();
    await button(preview,"Wstrzymaj monitoring").waitFor();
    assert.deepEqual(await mutations(),Array(2).fill({type:"gryfsmart/monitoring",action:"enable",entry:"second",token:"preview-second-3"}));
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
});
