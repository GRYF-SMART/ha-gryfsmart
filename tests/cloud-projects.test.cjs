const {test}=require("node:test");
const assert=require("node:assert/strict");
const path=require("node:path");
const {chromium}=require(process.env.GRYFSMART_PLAYWRIGHT||"playwright");

const frontend=path.join(__dirname,"../custom_components/gryfsmart/frontend");
const projectId="46bc79ec-0b21-4fa9-8e51-f70fd824bc76";

async function fixture(browser,{namesEditor=false,fastTimeout=false}={}) {
  const page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];
  page.on("pageerror",error=>errors.push(error.message));
  await page.route("http://gryfsmart.test/**",route=>route.fulfill({contentType:"text/html",body:"<main></main>"}));
  await page.goto("http://gryfsmart.test/");
  await page.evaluate(fastTimeout=>{
    const original=window.setTimeout;
    window.cloudTimeouts=[];
    window.setTimeout=(callback,delay,...args)=>{if(delay===35000||delay===60000)cloudTimeouts.push(delay);return original(callback,fastTimeout&&(delay===35000||delay===60000)?25:delay,...args);};
  },fastTimeout);
  await page.addScriptTag({path:path.join(frontend,"cloud-projects.js")});
  if(namesEditor)await page.addScriptTag({path:path.join(frontend,"names-editor.js")});
  await page.evaluate(({namesEditor,projectId})=>{
    window.calls=[];window.events=[];window.mode="normal";window.nameLists=0;
    window.account={signed_in:true,user:{username:"<img src=x onerror=alert(1)>",email:"user@example.test"},expires_at:new Date(Date.now()+900000).toISOString()};
    window.backend=async message=>{
      calls.push(structuredClone(message));
      if(message.type==="gryfsmart/names"){
        if(message.action==="list"){nameLists++;return [{entry:"home",title:"Dom",modules:[{id:2,model:"R0806T",names:{thermostat_1:"Pokój"},thermostats:2}]}];}
        return {count:1};
      }
      if(mode==="expired"&&message.action!=="status")throw {code:"cloud_session_expired",message:"Sesja chmury wygasła. Zaloguj się ponownie."};
      switch(message.action){
        case "status":return {signed_in:false,user:null,expires_at:null};
        case "login":
          if(mode==="timeout")return new Promise(()=>{});
          if(message.password!=="test-password")throw {code:"cloud_login_failed",message:"Nieprawidłowy login lub hasło"};
          return structuredClone(account);
        case "logout":return {signed_in:false,user:null,expires_at:null};
        case "projects":
          if(mode==="projects-pending")return new Promise(resolve=>window.finishProjects=()=>resolve({projects:[{local_uuid:projectId,name:"Poprzednie konto",current_revision:3}],next_after_id:null}));
          return message.after
          ?{projects:[{local_uuid:projectId,name:"Powtórzony",current_revision:3},{local_uuid:"98363856-2887-43cb-baf9-ff3b0a94e882",name:"Drugi dom",current_revision:1}],next_after_id:null}
          :{projects:[{local_uuid:projectId,name:"<img src=x onerror=alert(1)>",current_revision:3,updated_at:"2026-12-15T10:00:00Z"}],next_after_id:11};
        case "versions":return message.before
          ?{versions:[{revision:2,app_version:"0.5.94",created_at:"2026-12-14T10:00:00Z"},{revision:1,app_version:"0.5.93",created_at:"2026-12-13T10:00:00Z"}],next_before_revision:null}
          :{versions:[{revision:3,app_version:"<svg onload=alert(1)>",created_at:"2026-12-15T10:00:00Z"},{revision:2,app_version:"0.5.94",created_at:"2026-12-14T10:00:00Z"}],next_before_revision:2};
        case "preview":
          if(mode==="preview-pending")return new Promise(resolve=>window.finishPreview=()=>resolve(preview(message)));
          return preview(message);
        case "import":return {count:6};
        default:throw new Error("Nieznana akcja "+message.action);
      }
    };
    window.preview=message=>({token:`preview-${message.entry}-${message.revision}`,name:"<script>alert(1)</script>",revision:message.revision,current_revision:3,
      modules:[{id:2,model:"R0806T",name:"<svg onload=alert(1)>"}],names:6,rooms:2});
    window.hass={callWS:message=>backend(message)};
    if(namesEditor){
      window.names=document.createElement("gryfsmart-names-editor");names.hass=hass;document.querySelector("main").append(names);
      window.cloud=names.shadowRoot.querySelector("gryfsmart-cloud-projects");
    } else {
      window.cloud=document.createElement("gryfsmart-cloud-projects");cloud.entry="home";cloud.hass=hass;document.querySelector("main").append(cloud);
    }
    for(const name of ["names-imported","project-opened","cloud-project-cleared"])cloud.addEventListener(name,event=>events.push({name,detail:event.detail}));
  },{namesEditor,projectId});
  const cloud=page.locator("gryfsmart-cloud-projects");
  await cloud.getByRole("button",{name:"Zaloguj do chmury",exact:true}).waitFor();
  await cloud.getByRole("button",{name:"Zaloguj do chmury",exact:true}).isEnabled();
  return {page,cloud,errors};
}

async function login(cloud,password="test-password") {
  await cloud.getByLabel("Login lub e-mail chmury",{exact:true}).fill("tester");
  await cloud.getByLabel("Hasło chmury GRYFSMART",{exact:true}).fill(password);
  await cloud.getByRole("button",{name:"Zaloguj do chmury",exact:true}).click();
}

async function choose(cloud) {
  await cloud.getByRole("button",{name:"Pobierz listę projektów",exact:true}).click();
  await cloud.getByLabel("Projekt w chmurze",{exact:true}).selectOption(projectId);
  await cloud.getByLabel("Wersja projektu",{exact:true}).selectOption("3");
}

test("cloud project selection, pagination, isolated preview and explicit names import",async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.GRYFSMART_CHROME||undefined});
  try{
    const {page,cloud,errors}=await fixture(browser);
    assert.deepEqual(await page.evaluate(()=>calls.map(call=>call.action)),["status"],"opening the panel must only check the session");
    await login(cloud);
    await cloud.getByRole("button",{name:"Wyloguj z chmury",exact:true}).waitFor();
    assert.equal(await cloud.getByLabel("Hasło chmury GRYFSMART",{exact:true}).evaluate(input=>input.value),"");
    assert.deepEqual(await page.evaluate(()=>calls.map(call=>call.action)),["status","login"]);
    await cloud.getByRole("button",{name:"Pobierz listę projektów",exact:true}).click();
    const projects=cloud.getByLabel("Projekt w chmurze",{exact:true});
    assert.equal(await projects.evaluate(select=>select.value),"");
    assert(await cloud.getByRole("button",{name:"Pobierz podgląd",exact:true}).isDisabled());
    await projects.selectOption(projectId);
    const versions=cloud.getByLabel("Wersja projektu",{exact:true});
    await versions.locator("option").filter({hasText:"Wersja 3"}).waitFor({state:"attached"});
    assert.equal(await versions.evaluate(select=>select.value),"");
    await versions.selectOption("3");
    await cloud.getByRole("button",{name:"Pokaż kolejne projekty",exact:true}).click();
    assert.equal(await projects.locator("option").count(),3,"duplicate project IDs must not create duplicate options");
    assert.equal(await projects.evaluate(select=>select.value),projectId);
    await cloud.getByRole("button",{name:"Pokaż starsze wersje",exact:true}).click();
    assert.equal(await versions.locator("option").count(),4);
    assert.equal(await versions.evaluate(select=>select.value),"3");
    assert.deepEqual(await page.evaluate(()=>calls.filter(call=>call.action==="projects").at(-1).after),11);
    assert.equal(await page.evaluate(()=>calls.filter(call=>call.action==="versions").at(-1).before),2);
    await cloud.getByRole("button",{name:"Pobierz podgląd",exact:true}).click();
    await cloud.getByText("Moduły: 1 · Nazwy: 6 · Pomieszczenia: 2",{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>cloudTimeouts.at(-1)),60000,"preview allows both bounded backend requests to complete");
    assert.equal(await cloud.locator("img,svg,script").count(),0,"untrusted names and version metadata must remain text");
    assert.equal(await page.evaluate(()=>calls.filter(call=>call.action==="import").length),0);
    assert.equal(await page.evaluate(()=>cloud.currentPreview.entry),"home");
    assert.equal(await page.evaluate(()=>events.filter(event=>event.name==="project-opened").length),1);
    await page.evaluate(()=>cloud.entry="other");
    assert.equal(await page.evaluate(()=>cloud.currentPreview),null);
    assert(await cloud.getByRole("button",{name:"Importuj nazwy i pomieszczenia do HA",exact:true}).isHidden());
    assert.equal(await page.evaluate(()=>events.filter(event=>event.name==="cloud-project-cleared").length),1);
    await cloud.getByRole("button",{name:"Pobierz podgląd",exact:true}).click();
    const importButton=cloud.getByRole("button",{name:"Importuj nazwy i pomieszczenia do HA",exact:true});
    await importButton.click();
    await cloud.getByRole("status").filter({hasText:"Zaimportowano 6 nazw"}).waitFor();
    const imported=await page.evaluate(()=>calls.find(call=>call.action==="import"));
    assert.deepEqual(imported,{type:"gryfsmart/cloud",action:"import",entry:"other",token:"preview-other-3"});
    assert(await importButton.isDisabled());
    assert.equal(await page.evaluate(()=>cloud.currentPreview.token),"preview-other-3","names import must leave the cloud project loaded for rule editing");
    await page.evaluate(()=>cloud.refreshAfterSave({...cloud.currentPreview,token:"new-token",revision:4,current_revision:4}));
    assert.equal(await page.evaluate(()=>cloud.currentPreview.token),"new-token");
    assert.equal(await versions.evaluate(select=>select.value),"4");
    assert(!(await importButton.isDisabled()));
    assert.equal(await page.evaluate(()=>Object.keys(localStorage).length),0);
    assert(await cloud.evaluate(element=>element.scrollWidth<=document.documentElement.clientWidth));
    await cloud.getByRole("button",{name:"Wyloguj z chmury",exact:true}).click();
    await cloud.getByRole("button",{name:"Zaloguj do chmury",exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>cloud.currentPreview),null);
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
});

test("password failures and request timeout clear the password and restore controls",async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.GRYFSMART_CHROME||undefined});
  try{
    const {page,cloud,errors}=await fixture(browser,{fastTimeout:true});
    await login(cloud,"incorrect");
    await cloud.getByRole("status").filter({hasText:"Nieprawidłowy login lub hasło"}).waitFor();
    assert.equal(await cloud.getByLabel("Hasło chmury GRYFSMART",{exact:true}).evaluate(input=>input.value),"");
    await page.evaluate(()=>window.mode="timeout");
    await login(cloud);
    await cloud.getByRole("status").filter({hasText:"Brak odpowiedzi chmury"}).waitFor();
    assert.equal(await cloud.getByLabel("Hasło chmury GRYFSMART",{exact:true}).evaluate(input=>input.value),"");
    assert(await cloud.getByRole("button",{name:"Zaloguj do chmury",exact:true}).isEnabled());
    assert.equal(await page.evaluate(()=>Object.keys(localStorage).length),0);
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
});

test("changing the target while fetching discards the old preview; expired sessions clear loaded project",async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.GRYFSMART_CHROME||undefined});
  try{
    const {page,cloud,errors}=await fixture(browser);
    await login(cloud);await choose(cloud);
    await page.evaluate(()=>window.mode="preview-pending");
    await cloud.getByRole("button",{name:"Pobierz podgląd",exact:true}).click();
    await page.waitForFunction(()=>typeof finishPreview==="function");
    await page.evaluate(()=>{cloud.entry="other";finishPreview();});
    await cloud.getByRole("status").filter({hasText:"Wybór zmienił się podczas pobierania"}).waitFor();
    assert.equal(await page.evaluate(()=>cloud.currentPreview),null);
    assert.equal(await page.evaluate(()=>events.filter(event=>event.name==="project-opened").length),0);
    await page.evaluate(()=>window.mode="normal");
    await cloud.getByRole("button",{name:"Pobierz podgląd",exact:true}).click();
    await cloud.getByText("Moduły: 1 · Nazwy: 6 · Pomieszczenia: 2",{exact:true}).waitFor();
    await page.evaluate(()=>window.mode="expired");
    await cloud.getByRole("button",{name:"Pobierz listę projektów",exact:true}).click();
    await cloud.getByRole("status").filter({hasText:"Sesja chmury wygasła"}).waitFor();
    assert(await cloud.getByRole("button",{name:"Zaloguj do chmury",exact:true}).isVisible());
    assert.equal(await page.evaluate(()=>cloud.currentPreview),null);
    assert.equal(await page.evaluate(()=>cloud.projects.length),0);
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
});

test("names editor refreshes imported names without replacing the cloud component or account",async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.GRYFSMART_CHROME||undefined});
  try{
    const {page,cloud,errors}=await fixture(browser,{namesEditor:true});
    await login(cloud);await choose(cloud);
    await cloud.getByRole("button",{name:"Pobierz podgląd",exact:true}).click();
    await cloud.getByRole("button",{name:"Importuj nazwy i pomieszczenia do HA",exact:true}).click();
    await page.waitForFunction(()=>nameLists===2);
    assert.equal(await page.evaluate(()=>names.shadowRoot.querySelector("gryfsmart-cloud-projects")===cloud),true);
    assert.equal(await page.evaluate(()=>cloud.signedIn),true);
    assert.equal(await page.evaluate(()=>cloud.currentPreview.token),"preview-home-3");
    assert.equal(await page.evaluate(()=>calls.filter(call=>call.type==="gryfsmart/cloud"&&call.action==="status").length),1);
    assert.equal(await page.evaluate(()=>calls.some(call=>call.type==="gryfsmart/config"||call.type==="gryfsmart/firmware")),false);
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
});

test("an in-flight project list from an expired session cannot appear after another login",async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.GRYFSMART_CHROME||undefined});
  try{
    const {page,cloud,errors}=await fixture(browser);
    await login(cloud);
    await page.evaluate(()=>window.mode="projects-pending");
    await cloud.getByRole("button",{name:"Pobierz listę projektów",exact:true}).click();
    await page.waitForFunction(()=>typeof finishProjects==="function");
    await page.evaluate(()=>{cloud.session({signed_in:false});finishProjects();});
    await page.waitForFunction(()=>!cloud.busy);
    assert.equal(await page.evaluate(()=>cloud.projects.length),0);
    await page.evaluate(()=>window.mode="normal");
    await login(cloud);
    assert.equal(await cloud.getByLabel("Projekt w chmurze",{exact:true}).locator("option").count(),1);
    assert.equal(await page.evaluate(()=>cloud.currentPreview),null);
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
});
