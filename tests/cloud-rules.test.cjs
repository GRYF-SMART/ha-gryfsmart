const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs/promises");
const path=require("node:path");
const {chromium}=require(process.env.GRYFSMART_PLAYWRIGHT||"playwright");

const frontend=path.join(__dirname,"../custom_components/gryfsmart/frontend");
const projectId="46bc79ec-0b21-4fa9-8e51-f70fd824bc76";

async function fixture(browser) {
  const page=await browser.newPage({viewport:{width:420,height:1000}}),errors=[];
  page.on("pageerror",error=>errors.push(error.message));
  page.on("dialog",dialog=>dialog.accept());
  await page.route("http://gryfsmart.test/**",async route=>{
    const name=new URL(route.request().url()).pathname.slice(1);
    if(!name)return route.fulfill({contentType:"text/html",body:"<main></main>"});
    assert.match(name,/^[a-z-]+\.js$/);
    return route.fulfill({contentType:"text/javascript",body:await fs.readFile(path.join(frontend,name),"utf8")});
  });
  await page.goto("http://gryfsmart.test/");
  await page.addScriptTag({url:"http://gryfsmart.test/panel.js",type:"module"});
  await page.evaluate(async projectId=>{
    await customElements.whenDefined("gryfsmart-config");
    window.calls=[];window.services=[];window.saveMode="normal";window.readMode="normal";
    window.net={entry:"home",title:"Dom",connection:{transport:"serial",target:"/dev/ttyUSB0",parameters:"115200 · 8N1",connected:true,session:"ready"},modules:[
      {id:2,model:"R0806T",firmware:"40",editable:true,shutters:0,outputs:6,inputs:8,pwm:true,thermostats:2,flags:8,online:true},
      {id:9,model:"S0804",firmware:"39",editable:true,shutters:4,outputs:0,inputs:8,pwm:false,thermostats:0,flags:8,online:true}
    ]};
    window.configuration=(module,fresh=false)=>({enabled:fresh?0:1,events:[fresh?0:1,0,0,0,0,0,0,0],
      actions:Array.from({length:module===9?4:6},(_,index)=>index===0&&!fresh?1:0),positions:Array(module===9?4:6).fill(0),
      slots:Array.from({length:4},()=>({target:0,type:0,data:[]})),pwm:module===9?null:[0,0,0],
      temperature:module===9?null:[0,0,1,0,220,5,20],flags:Array(15).fill(0)});
    window.projectPreview=(revision=3,token="project-3",name="<img src=x onerror=alert(1)>")=>({token,name,revision,current_revision:revision,
      modules:net.modules.map(module=>({id:module.id,model:module.model,name:"<svg onload=alert(1)>"})),names:14,rooms:2});
    window.backend=async message=>{
      calls.push(structuredClone(message));
      if(message.type==="gryfsmart/config"){
        if(message.action==="modules")return [structuredClone(net)];
        if(message.action==="read")return {token:"hardware-token",configuration:configuration(message.module)};
        if(message.action==="save")return {};
      }
      if(message.type==="gryfsmart/system_entities")return [
        {entry:"home",module_id:2,channel:1,entity_id:"switch.test",kind:"relay",name:"Wyjście"},
        {entry:"home",module_id:2,channel:0,entity_id:"number.pwm",kind:"pwm",name:"PWM"}
      ];
      if(message.type==="gryfsmart/names"&&message.action==="list")return [{entry:"home",title:"Dom",modules:net.modules.map(module=>({...module,names:{}}))}];
      if(message.type==="gryfsmart/firmware")return {state:"idle",progress:0,busy:false,pending:"",prepared:false};
      if(message.type==="gryfsmart/cloud")switch(message.action){
        case "status":return {signed_in:false};
        case "login":return {signed_in:true,user:{username:"Tester"},expires_at:new Date(Date.now()+900000).toISOString()};
        case "logout":return {signed_in:false};
        case "projects":return {projects:[{local_uuid:projectId,name:"Projekt testowy",current_revision:3}],next_after_id:null};
        case "versions":return {versions:[{revision:3,created_at:"2026-12-15T10:00:00Z",app_version:"0.5.94"}],next_before_revision:null};
        case "preview":return projectPreview();
        case "rule_read":
          if(readMode==="pending")return new Promise(resolve=>window.finishRead=()=>resolve({configuration:configuration(message.module),name:"Stara nazwa",edit_token:"stale-read-token"}));
          return {configuration:configuration(message.module),name:"Istniejąca reguła",edit_token:"edit-existing"};
        case "rule_new":return {configuration:configuration(message.module,true),name:"",edit_token:"edit-new"};
        case "rule_save":
          if(saveMode==="conflict")throw {code:"cloud_revision_conflict",message:"Projekt ma nowszą wersję. Odczytaj ją przed ponownym zapisem."};
          if(saveMode==="network")throw {code:"cloud_network_error",message:"Połączenie z chmurą przerwane"};
          if(saveMode==="pending")return new Promise(resolve=>window.finishSave=()=>resolve({preview:projectPreview(4,"project-4","Stary zapis")}));
          return {preview:projectPreview(4,"project-4")};
      }
      throw new Error("Nieoczekiwane żądanie "+JSON.stringify(message));
    };
    window.panel=document.createElement("gryfsmart-config");
    panel.hass={connected:true,states:{"switch.test":{state:"on"},"number.pwm":{state:"30"}},callWS:message=>backend(message),callService:(...args)=>services.push(args)};
    document.querySelector("main").append(panel);
  },projectId);
  const panel=page.locator("gryfsmart-config"),cloud=panel.locator("gryfsmart-cloud-projects");
  await panel.getByLabel("Moduł",{exact:true}).locator("option").nth(1).waitFor({state:"attached"});
  await cloud.getByLabel("Login lub e-mail chmury",{exact:true}).fill("tester");
  await cloud.getByLabel("Hasło chmury GRYFSMART",{exact:true}).fill("test-password");
  await cloud.getByRole("button",{name:"Zaloguj do chmury",exact:true}).click();
  await cloud.getByRole("button",{name:"Pobierz listę projektów",exact:true}).click();
  await cloud.getByLabel("Projekt w chmurze",{exact:true}).selectOption(projectId);
  await cloud.getByLabel("Wersja projektu",{exact:true}).selectOption("3");
  await cloud.getByRole("button",{name:"Pobierz podgląd",exact:true}).click();
  await cloud.getByText("Moduły: 2 · Nazwy: 14 · Pomieszczenia: 2",{exact:true}).waitFor();
  return {page,panel,cloud,errors};
}

test("cloud rule read/edit/save creates a project version and never writes hardware",async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.GRYFSMART_CHROME||undefined});
  try{
    const {page,panel,errors}=await fixture(browser);
    assert.equal(await page.evaluate(()=>panel.cloudProject.token),"project-3","the component event must reach the editor");
    await panel.getByLabel("Źródło reguł",{exact:true}).selectOption("cloud");
    await panel.getByRole("button",{name:"Odczytaj regułę z projektu",exact:true}).click();
    const form=panel.locator("#form");
    await form.getByLabel("Nazwa reguły w projekcie",{exact:true}).fill("<script>reguła</script>");
    await form.locator(".inputrow").nth(1).getByLabel("Długie naciśnięcie",{exact:true}).check();
    await form.getByLabel("Wyjście 1",{exact:true}).selectOption("3");
    assert.equal(await form.locator(".rule-live").count(),0,"cloud drafts must not expose physical controls");
    assert.equal(await form.locator("script,img,svg").count(),0);
    await panel.getByRole("button",{name:"Zapisz regułę w chmurze",exact:true}).click();
    await panel.locator("#status").filter({hasText:"wersja 4"}).waitFor();
    const saved=await page.evaluate(()=>calls.find(call=>call.type==="gryfsmart/cloud"&&call.action==="rule_save"));
    assert.equal(saved.token,"project-3");assert.equal(saved.edit_token,"edit-existing");
    assert.equal(saved.entry,"home");assert.equal(saved.module,2);assert.equal(saved.rule,1);
    assert.equal(saved.name,"<script>reguła</script>");
    assert.equal(saved.configuration.events[1],2);assert.equal(saved.configuration.actions[0],3);
    assert.equal(await page.evaluate(()=>panel.cloudProject.token),"project-4");
    assert.equal(await page.evaluate(()=>panel.cloudComponent().currentPreview.revision),4);
    assert.equal(await page.evaluate(()=>calls.filter(call=>call.type==="gryfsmart/config"&&call.action!=="modules").length),0);
    assert.deepEqual(await page.evaluate(()=>services),[]);
    assert(await panel.evaluate(element=>element.scrollWidth<=document.documentElement.clientWidth));
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
});

test("a new shutter rule starts as an empty cloud draft and hardware remains a separate source",async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.GRYFSMART_CHROME||undefined});
  try{
    const {page,panel,errors}=await fixture(browser);
    await panel.getByLabel("Źródło reguł",{exact:true}).selectOption("cloud");
    await panel.getByLabel("Moduł",{exact:true}).selectOption("0:9");
    await panel.getByLabel("Reguła",{exact:true}).selectOption("16");
    await panel.getByRole("button",{name:"Nowa reguła w projekcie",exact:true}).click();
    assert.deepEqual(await page.evaluate(()=>[panel.draft.enabled,panel.draft.events,panel.draft.actions,panel.cloudDraftName,panel.cloudEditToken]),[0,Array(8).fill(0),Array(4).fill(0),"","edit-new"]);
    assert.equal(await page.evaluate(()=>calls.find(call=>call.action==="rule_new").rule),16);
    await panel.locator("#form").getByLabel("Roleta 1",{exact:true}).selectOption("7");
    await panel.locator("#form").getByLabel("Otwarcie [%]",{exact:true}).fill("65");
    await panel.locator("#form").getByLabel("Otwarcie [%]",{exact:true}).press("Tab");
    assert.equal(await page.evaluate(()=>panel.draft.positions[0]),65);
    assert.equal(await panel.locator("#form .rule-live").count(),0);
    assert.equal(await page.evaluate(()=>calls.filter(call=>call.action==="rule_save").length),0,"new drafts must not upload automatically");
    await panel.getByLabel("Źródło reguł",{exact:true}).selectOption("hardware");
    await panel.getByRole("button",{name:"Odczytaj regułę",exact:true}).click();
    await panel.getByRole("button",{name:"Wyślij i zapisz w module",exact:true}).click();
    await panel.locator("#status").filter({hasText:"Brak zmian do wysłania"}).waitFor();
    assert.equal(await page.evaluate(()=>calls.filter(c=>c.action==="save").length),0);
    await panel.locator("#form").getByLabel("Roleta 1",{exact:true}).selectOption("7");
    await panel.locator("#form").getByLabel("Otwarcie [%]",{exact:true}).fill("45");
    await panel.locator("#form").getByLabel("Otwarcie [%]",{exact:true}).press("Tab");
    await panel.getByRole("button",{name:"Wyślij i zapisz w module",exact:true}).click();
    await panel.locator("#status").filter({hasText:"zapisana w EEPROM"}).waitFor();
    const hardware=await page.evaluate(()=>calls.filter(call=>call.type==="gryfsmart/config"));
    assert.deepEqual(hardware.filter(call=>call.action!=="modules").map(call=>call.action),["read","save"]);
    assert.equal(hardware.at(-1).token,"hardware-token");
    assert.equal(hardware.at(-1).module,9);assert.equal(hardware.at(-1).rule,16);
    assert.equal(await page.evaluate(()=>calls.filter(call=>call.action==="rule_save").length),0);
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
});

test("network failures retain the edit token; terminal conflicts and logout invalidate save without erasing the form",async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.GRYFSMART_CHROME||undefined});
  try{
    const {page,panel,cloud,errors}=await fixture(browser);
    await panel.getByLabel("Źródło reguł",{exact:true}).selectOption("cloud");
    await panel.getByRole("button",{name:"Odczytaj regułę z projektu",exact:true}).click();
    await panel.locator("#form").getByLabel("Nazwa reguły w projekcie",{exact:true}).fill("Nowa nazwa");
    const before=await page.evaluate(()=>structuredClone(panel.draft));
    for(const mode of ["network","conflict"]){
      await page.evaluate(mode=>window.saveMode=mode,mode);
      await panel.getByRole("button",{name:"Zapisz regułę w chmurze",exact:true}).click();
      await panel.locator("#status.error").filter({hasText:mode==="network"?"Połączenie z chmurą przerwane":"Projekt ma nowszą wersję"}).waitFor();
      assert.deepEqual(await page.evaluate(()=>panel.draft),before);
      assert.equal(await page.evaluate(()=>panel.cloudEditToken),mode==="network"?"edit-existing":null);
      assert.equal(await panel.locator("#form").getByLabel("Nazwa reguły w projekcie",{exact:true}).evaluate(input=>input.value),"Nowa nazwa");
      assert.equal(await panel.getByRole("button",{name:"Zapisz regułę w chmurze",exact:true}).isEnabled(),mode==="network");
    }
    await cloud.getByRole("button",{name:"Wyloguj z chmury",exact:true}).click();
    assert.equal(await page.evaluate(()=>panel.cloudEditToken),null);
    assert.equal(await page.evaluate(()=>panel.cloudProject),null);
    assert.deepEqual(await page.evaluate(()=>panel.draft),before);
    assert.equal(await panel.locator("#form").getByLabel("Nazwa reguły w projekcie",{exact:true}).evaluate(input=>input.value),"Nowa nazwa");
    assert(await panel.getByRole("button",{name:"Zapisz regułę w chmurze",exact:true}).isDisabled());
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
});

test("a delayed rule read is discarded after project replacement or logout",async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.GRYFSMART_CHROME||undefined});
  try{
    const {page,panel,cloud,errors}=await fixture(browser);
    await panel.getByLabel("Źródło reguł",{exact:true}).selectOption("cloud");
    await page.evaluate(()=>window.readMode="pending");
    await panel.getByRole("button",{name:"Odczytaj regułę z projektu",exact:true}).click();
    await page.waitForFunction(()=>typeof finishRead==="function");
    await page.evaluate(()=>{
      panel.cloudComponent().openPreview(projectPreview(7,"different-project","Nowy projekt"),{entry:"home",project:"98363856-2887-43cb-baf9-ff3b0a94e882"});
      finishRead();window.finishRead=null;
    });
    await page.waitForFunction(()=>!panel.busy);
    assert.equal(await page.evaluate(()=>panel.cloudProject.token),"different-project");
    assert.equal(await page.evaluate(()=>panel.cloudEditToken),null);
    assert.equal(await page.evaluate(()=>panel.draft),null);
    assert.equal(await panel.locator("#form").getByLabel("Nazwa reguły w projekcie",{exact:true}).count(),0);
    await panel.getByRole("button",{name:"Odczytaj regułę z projektu",exact:true}).click();
    await page.waitForFunction(()=>typeof finishRead==="function");
    await cloud.getByRole("button",{name:"Wyloguj z chmury",exact:true}).click();
    await page.evaluate(()=>finishRead());
    await page.waitForFunction(()=>!panel.busy);
    assert.equal(await page.evaluate(()=>panel.cloudProject),null);
    assert.equal(await page.evaluate(()=>panel.cloudEditToken),null);
    assert.equal(await page.evaluate(()=>panel.draft),null);
    assert(await panel.getByRole("button",{name:"Zapisz regułę w chmurze",exact:true}).isDisabled());
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
});

test("a late save response cannot replace a different newly opened cloud project",async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.GRYFSMART_CHROME||undefined});
  try{
    const {page,panel,errors}=await fixture(browser);
    await panel.getByLabel("Źródło reguł",{exact:true}).selectOption("cloud");
    await panel.getByRole("button",{name:"Odczytaj regułę z projektu",exact:true}).click();
    await panel.locator("#form").getByLabel("Nazwa reguły w projekcie",{exact:true}).fill("Zachowaj formularz");
    await page.evaluate(()=>window.saveMode="pending");
    await panel.getByRole("button",{name:"Zapisz regułę w chmurze",exact:true}).click();
    await page.waitForFunction(()=>typeof finishSave==="function");
    await page.evaluate(()=>{
      panel.cloudComponent().openPreview(projectPreview(7,"different-project","Nowy projekt"),{entry:"home",project:"98363856-2887-43cb-baf9-ff3b0a94e882"});
      finishSave();
    });
    await page.waitForFunction(()=>!panel.busy);
    assert.equal(await page.evaluate(()=>panel.cloudProject.token),"different-project");
    assert.equal(await page.evaluate(()=>panel.cloudComponent().currentPreview.name),"Nowy projekt");
    assert.equal(await page.evaluate(()=>panel.dirty),true);
    assert.equal(await panel.locator("#form").getByLabel("Nazwa reguły w projekcie",{exact:true}).evaluate(input=>input.value),"Zachowaj formularz");
    assert(await panel.getByRole("button",{name:"Zapisz regułę w chmurze",exact:true}).isDisabled());
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
});

test("LED0812 local and remote channel editing, cloud isolation and live dimming",async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.GRYFSMART_CHROME||undefined});
  try{
    const {page,panel,errors}=await fixture(browser);
    await page.evaluate(async()=>{
      net.modules=[1,2].map(id=>({id,model:"LED0812-STM",firmware:"1",led_channels:12,inputs:8,outputs:0,shutters:0,editable:true,online:true}));
      window.configuration=()=>({enabled:0,events:Array(8).fill(0),actions:[],positions:[],pwm:null,temperature:null,
        led:Array.from({length:12},()=>[0,0,0]),slots:Array.from({length:4},()=>({target:0,type:0,data:[]}))});
      panel._hass.states["light.test"]={state:"on",attributes:{percent:42}};
      await panel.load();
      panel.live.rows=[{entry:"home",module_id:1,channel:12,entity_id:"light.test",kind:"led",name:"LED"}];
    });
    const form=panel.locator("#form");
    await panel.locator("#read").click();
    assert.equal(await form.locator(".rule-live").count(),12);
    const slider=form.locator(".rule-live input").nth(11);
    assert.equal(await slider.inputValue(),"42");
    await slider.evaluate(el=>{el.value="67";el.dispatchEvent(new Event("change"));});
    assert.deepEqual(await page.evaluate(()=>services),[["light","turn_on",{entity_id:"light.test",brightness_pct:67}]]);
    assert.match(await panel.locator("#save-hint").innerText(),/Flash modułu/);
    await panel.locator("#source").selectOption("cloud");
    await panel.locator("#new-cloud").click();
    await form.getByLabel("Akcja PWM 12",{exact:true}).selectOption("4");
    await form.getByLabel("Poziom PWM 12 [%]").fill("75");
    await form.getByLabel("Rampa PWM 12 [s]").fill("2.3");
    await form.getByLabel("Rodzaj slotu 1").selectOption("7");
    assert.equal(await form.getByLabel("Cel slotu 1").inputValue(),"2");
    await form.getByLabel("Kanał LED 1").fill("11");
    await form.getByLabel("Akcja LED w slocie 1").selectOption("1");
    assert.equal(await form.locator(".rule-live").count(),0);
    await panel.locator("#save-cloud").click();
    const saved=await page.evaluate(()=>calls.find(c=>c.action==="rule_save").configuration);
    assert.deepEqual(saved.led[11],[4,75,23]);
    assert.deepEqual(saved.slots[0],{type:7,target:2,data:[11,1,0,0]});
    assert.equal(await page.evaluate(()=>services.length),1);
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
});

test("detect a fresh press, skip occupied rules, keep hardware and cloud independent",async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.GRYFSMART_CHROME||undefined});
 try{
  const {page,panel,errors}=await fixture(browser);
  page.setDefaultTimeout(5000);
  await page.evaluate(()=>{
   net.version="0.3.23";net.error_history=true;
   const fallback=backend;
   window.backend=async m=>{
    if(["errors","inputs","cloud_free","read_free"].includes(m.action))calls.push(structuredClone(m));
    if(m.action==="errors")return {errors:[{id:2,attempt:1,command:"AT+Find=2",at:1234,retry_at:1235,reason:"RuleERROR",ms:17,retry_ok:true}]};
    if(m.action==="inputs")return {epoch:"e",cursor:1,events:m.epoch?[{id:2,channel:4,event:"long_press",at:120}]:[]};
    if(m.action==="read_free")return m.rule===3?{token:"fresh",configuration:configuration(2,true)}:{occupied:true};
    if(m.action==="cloud_free")return {rule:5};
    return fallback(m);
   };
   return panel.load();
  });
  await panel.getByText("Historia błędów komunikacji",{exact:true}).click();
  await panel.getByText(/Sukces · /).waitFor();
  await panel.getByText("Wykrywanie wejść",{exact:true}).click();
  const detect=async()=>{
   await panel.locator("#listen").click();
   await panel.locator("#input-list button").click();
   await panel.getByText(/Szkic · ID 2/).waitFor();
   assert.deepEqual(await page.evaluate(()=>panel.draft.events),[0,0,0,2,0,0,0,0]);
   assert.equal(await page.evaluate(()=>panel.draft.enabled),1);
   assert.equal(await page.evaluate(()=>calls.filter(m=>["save","rule_save"].includes(m.action)).length),0);
  };
  await panel.getByLabel("Moduł",{exact:true}).selectOption("0:9");
  await detect();
  assert.equal(await panel.locator("#rule").inputValue(),"3");
  assert.deepEqual(await page.evaluate(()=>calls.filter(m=>m.action==="read_free").map(m=>m.rule)),[1,2,3]);
  await panel.locator("#source").selectOption("cloud");
  await detect();
  assert.equal(await panel.locator("#rule").inputValue(),"5");
  assert.equal(await panel.locator(".rule-live").count(),0);
  await panel.getByText("Testuj wyjścia online",{exact:true}).click();
  await panel.locator(".rule-live button").first().click();
  assert.deepEqual(await page.evaluate(()=>services),[["switch","toggle",{entity_id:"switch.test"}]]);
  assert.equal(await page.evaluate(()=>panel.draft.actions[0]),0);
  assert.equal(await page.evaluate(()=>calls.filter(m=>m.action==="read_free").length),3);
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
});
