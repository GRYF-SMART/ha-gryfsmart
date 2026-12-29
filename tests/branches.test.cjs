const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs/promises");
const path=require("node:path");
const {chromium}=require(process.env.GRYFSMART_PLAYWRIGHT||"playwright");
const frontend=path.join(__dirname,"../custom_components/gryfsmart/frontend");
const project={
  schemaVersion:2,notes:"secret-note",password:"secret-password",
  roomGroups:[{id:"g1",name:"Kuchnia",icon:"🏠",token:"secret-room"}],
  branches:[
    {id:"serial",name:"Piętro",connection:{mode:"RTI",rtiKey:"secret-RTI",host:"secret-host",identity:"secret-id"},
      devices:[{id:1,model:"R0806T",name:"Góra",basicSource:"secret-code",connectionIdentity:"secret-link",
        outputNames:["Lampa"],outputGroups:{"1":"g1"},pwmName:"LED",pwmGroup:"g1"}]},
    {id:"mini",name:"Parter",connection:{mode:"TCP",host:"192.168.1.201",tcpPort:5002,
      haKey:"secret-key",gateway:{mac:"02:11:22:33:44:55",host:"192.168.1.201",model:"ETH-Mini-0404T",port:5002,key:"secret-udp"}},
      devices:[{id:1,model:"ETH-Mini-0404T",temperatureNames:["Kuchnia"],configuration:{password:"secret-device"}}]},
    {id:"eth",name:"Garaż",connection:{mode:"TCP",host:"192.168.1.203",tcpPort:5002,auth:"secret-auth"},
      devices:[{id:1,model:"ETH0606T",inputNames:["<b>Drzwi</b>"],inputGroups:{"1":"g1"}},
        {id:2,model:"R0808",regulatorNames:["Kocioł"],thermostatGroups:{"1":"g1"}}]}
  ]
};

test("HA branch cards, local project filtering, preview, mapping and token-only apply",async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.GRYFSMART_CHROME||undefined});
  try {
    const page=await browser.newPage({viewport:{width:360,height:800}});
    page.setDefaultTimeout(5000);
    const errors=[];
    page.on("pageerror",err=>errors.push(err.message));
    await page.route("**/*",async route=>{
      const url=new URL(route.request().url());
      assert.equal(url.origin,"http://gryfsmart.test");
      if(url.pathname==="/")return route.fulfill({contentType:"text/html",body:"<main></main>"});
      const file=url.pathname.slice(1);
      assert.match(file,/^[a-z-]+\.js$/);
      return route.fulfill({contentType:"text/javascript",body:await fs.readFile(path.join(frontend,file),"utf8")});
    });
    await page.goto("http://gryfsmart.test/");
    await page.addScriptTag({url:"http://gryfsmart.test/panel.js",type:"module"});
    await page.evaluate(async()=>{
      await customElements.whenDefined("gryfsmart-config");
      window.calls=[];
      window.missing=false;
      window.previews=0;
      const module=(model,firmware,id=1)=>({id,model,firmware,online:true,names:{},thermostats:0});
      const base={connected:true,session:"ready"};
      const networks=[
        {entry:"a",title:"Port A",modules:[module("R0806T",40)],connection:{...base,transport:"serial",target:"/dev/tty0",parameters:"115200 · 8N1"}},
        {entry:"b",title:"Port B",modules:[module("ETH-Mini-0404T",12)],connection:{...base,model:"ETH-Mini-0404T",mac:"02:11:22:33:44:55",host:"192.168.1.201",port:5002,firmware:12,stable_mac:true}},
        {entry:"c",title:"Port C",modules:[module("ETH0606T",46),module("R0808",30,2)],connection:{...base,connected:false,host:"192.168.1.203",port:5000,duplicate_mac:true,invalid_dns:true}}
      ];
      const panel=document.createElement("gryfsmart-config");
      panel.hass={callWS:async msg=>{
        calls.push(structuredClone(msg));
        if(msg.type==="gryfsmart/config"&&msg.action==="modules")return structuredClone(networks);
        if(msg.type==="gryfsmart/firmware")return {state:"idle",progress:0,busy:false,pending:"",prepared:false};
        if(msg.type!=="gryfsmart/names")return [];
        if(msg.action==="list")return structuredClone(networks);
        if(msg.action==="branches_preview"){
          previews++;
          const entries=networks.map(({entry,title})=>({entry,title}));
          const ready=!missing&&msg.mapping.serial==="a";
          return {entries,ready,token:ready?"ticket-"+previews:null,count:6,branches:[
            {id:"serial",name:"Piętro",entry:ready?"a":null,candidates:missing?[]:["a"],modules:1,count:3,reason:ready?"Przypisano ręcznie":"Sprawdź połączenie."},
            {id:"mini",name:"Parter",entry:"b",candidates:["b"],modules:1,count:1,reason:"Zgodny MAC bramki"},
            {id:"eth",name:"Garaż",entry:"c",candidates:["c"],modules:2,count:2,reason:"Zgodny adres bramki"}]};
        }
        if(msg.action==="branches_apply"){
          if(msg.token!=="ticket-"+previews)throw Error("Stary token");
          ["Piętro","Parter","Garaż"].forEach((title,i)=>networks[i].title=title);
          return {count:6,branches:3};
        }
        throw Error("Nieoczekiwany zapis");
      }};
      document.querySelector("main").append(panel);
    });
    const card=page.locator(".branch-head");
    await card.nth(2).waitFor();
    assert.equal(await card.count(),3);
    for(const text of ["Port B","192.168.1.201:5002","02:11:22:33:44:55","ETH-Mini-0404T","Firmware12","Połączono"])
      assert((await card.nth(1).textContent()).includes(text),text);
    for(const text of ["Brak połączenia","Powtórzony MAC","DNS","Moduły2"])
      assert((await card.nth(2).textContent()).includes(text),text);
    const editor=page.locator("gryfsmart-names-editor");
    const choose=data=>editor.locator('input[type="file"]').setInputFiles({
      name:"Dom.gryf.json",mimeType:"application/json",buffer:Buffer.from(JSON.stringify(data))});
    const preview=editor.getByRole("button",{name:"Pokaż podgląd importu"});
    const accept=editor.getByRole("button",{name:"Zatwierdź import do HA"});
    const writes=()=>page.evaluate(()=>calls.filter(m=>m.action==="branches_apply"||m.action==="import"));
    const bad=structuredClone(project);
    bad.branches[1].devices[0].temperatureNames=[{rtiKey:"secret-hidden"}];
    await choose(bad);
    await preview.click();
    await editor.getByText(/Nieprawidłowa struktura/).waitFor();
    assert.equal(await page.evaluate(()=>previews),0);
    await choose(project);
    await preview.click();
    assert(await accept.isDisabled());
    const sent=await page.evaluate(()=>calls.find(m=>m.action==="branches_preview"));
    assert.deepEqual(sent.project.branches[0].connection,{mode:"RTI"});
    assert.equal(sent.project.branches[1].connection.gateway.port,5002);
    assert.equal(sent.project.branches[2].connection.tcpport,5002);
    assert.equal(sent.project.branches[2].devices[1].thermostatgroups["1"],"g1");
    assert.equal(sent.project.branches[0].devices[0].outputnames[0],"Lampa");
    assert.equal(sent.project.roomgroups[0].name,"Kuchnia");
    assert.doesNotMatch(JSON.stringify(sent),/secret-/);
    assert.equal(await editor.locator(".channels b").count(),0);
    await editor.getByText("Nazwy i obwody",{exact:true}).first().click();
    await editor.getByText("Wyjście 1 · Lampa · Kuchnia").waitFor();
    for(const width of [320,390,1280]){
      await page.setViewportSize({width,height:800});
      for(const where of [editor,card.nth(1)])assert(await where.evaluate(e=>e.scrollWidth<=e.clientWidth+1&&e.getBoundingClientRect().right<=innerWidth));
    }
    const select=editor.getByLabel("Połączenie dla Piętro");
    await select.selectOption("a");
    assert(await accept.isEnabled());
    assert.deepEqual(await writes(),[]);
    await editor.getByRole("button",{name:"Anuluj",exact:true}).click();
    assert(await accept.isHidden());
    await page.evaluate(()=>window.missing=true);
    await preview.click();
    await editor.getByText(/Ustawienia → Urządzenia i usługi → GRYFSMART → Dodaj wpis/).waitFor();
    assert(await accept.isDisabled());
    assert(await select.isDisabled());
    await page.evaluate(()=>window.missing=false);
    await preview.click();
    await select.selectOption("a");
    await choose(bad);
    assert(await accept.isHidden());
    assert.deepEqual(await writes(),[]);
    await choose(project);
    await preview.click();
    await select.selectOption("a");
    const current=await page.evaluate(()=>previews);
    await accept.click();
    await editor.getByText(/Zaimportowano 6/).waitFor();
    assert.deepEqual(await writes(),[{type:"gryfsmart/names",action:"branches_apply",token:"ticket-"+current}]);
    assert(await accept.isHidden());
    assert.match(await card.nth(1).textContent(),/Parter/);
    assert.equal(await page.evaluate(()=>calls.some(c=>JSON.stringify(c).includes("secret-"))),false);
    assert.equal(await page.evaluate(()=>localStorage.length+sessionStorage.length),0);
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
});
