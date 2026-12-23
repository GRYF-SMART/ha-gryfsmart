const {test} = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs/promises");
const {chromium} = require(process.env.GRYFSMART_PLAYWRIGHT || "playwright");

test("GRYFEXPERT in HA reports the shared port and checks it without a write", async () => {
  const browser = await chromium.launch({headless:true, executablePath:process.env.GRYFSMART_CHROME || undefined});
  try {
    const page = await browser.newPage({viewport:{width:420,height:1000}});
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    const frontend = path.join(__dirname,"../custom_components/gryfsmart/frontend");
    await page.route("http://gryfsmart.test/**", async route => {
      const name = new URL(route.request().url()).pathname.slice(1);
      if (!name) return route.fulfill({contentType:"text/html", body:"<main></main>"});
      assert.match(name,/^[a-z-]+\.js$/);
      await route.fulfill({contentType:"text/javascript", body:await fs.readFile(path.join(frontend,name),"utf8")});
    });
    await page.goto("http://gryfsmart.test/");
    await page.addScriptTag({url:"http://gryfsmart.test/panel.js",type:"module"});
    await page.evaluate(async () => {
      await customElements.whenDefined("gryfsmart-config");
      window.calls = [];
      window.failCheck = false;
      window.net = {entry:"home",title:"Dom",connection:{transport:"serial",target:"/dev/ttyUSB0",parameters:"115200 · 8N1",connected:true,session:"ready"},modules:[
        {id:1,model:"R0806T",firmware:"39",online:true,editable:true,shutters:0,outputs:6,inputs:8},
        {id:9,model:"S0804",firmware:"39",online:true,editable:true,shutters:4,outputs:0,inputs:8}
      ]};
      window.panel = document.createElement("gryfsmart-config");
      document.querySelector("main").append(panel);
      panel.hass = {callWS:async message => {
        calls.push(message);
        if (message.action === "audit") return {running:false,modules:{1:{
          model:"R0806T",firmware:"43",at:12345,read:16,find:false,Discovery:true,Info:true,reset:[],
          enabled:[1,3],keys:8,covers:0,missing:["identity"],errors:[],warnings:["slot bez akcji"]
        }}};
        if (message.type === "gryfsmart/config" && message.action === "modules") return [structuredClone(net)];
        if (message.type === "gryfsmart/config" && message.action === "diagnostics") {
          if (failCheck) throw new Error("Połączenie zostało zerwane");
          net.modules[1].online = false;
          net.diagnostics = {checked_at:Date.now()/1000,duration_ms:45,responding:1,total:2};
          return structuredClone(net);
        }
        if (message.type === "gryfsmart/config" && message.action === "service")
          return {...structuredClone(net),note:"Odpowiedź ID "+message.module};
        if (message.type === "gryfsmart/firmware") return {state:"idle",progress:0,message:"Wybierz moduł",busy:false,pending:"",prepared:false};
        return [];
      }};
    });
    const panel = page.locator("gryfsmart-config");
    await panel.locator("#module option").nth(1).waitFor({state:"attached"});
    assert.equal(await panel.locator("h1").textContent(),"GRYFEXPERT");
    assert(await panel.locator("#connections").textContent().then(text => text.includes("/dev/ttyUSB0") && text.includes("115200 · 8N1")));
    assert(await panel.locator("gryfsmart-names-editor").count());
    assert(await panel.locator("gryfsmart-firmware").count());
    const check = panel.getByRole("button",{name:"Sprawdź połączenie (odczyt)",exact:true});
    await check.click();
    await panel.locator(".connection-report").filter({hasText:"1/2 modułów"}).waitFor();
    assert.equal(await panel.locator(".connection-table tr").nth(2).textContent(),"9S080439Brak potwierdzenia");
    const sent = await page.evaluate(() => calls.filter(c => c.type === "gryfsmart/config"));
    assert.deepEqual(sent.map(c => c.action),["modules","modules","diagnostics"]);
    assert.equal(sent.at(-1).entry,"home");
    await page.evaluate(() => window.failCheck = true);
    await check.click();
    await panel.locator(".connection-error").filter({hasText:"Połączenie zostało zerwane"}).waitFor();
    assert.equal(await check.isDisabled(),false);
    await page.evaluate(async () => {
      failCheck = false;
      net.connection.session = "recovery";
      await panel.load();
    });
    await panel.locator(".connection-state").filter({hasText:"Niedokończona aktualizacja Flash"}).waitFor();
    assert.equal(await check.isDisabled(),true);
    assert(await panel.evaluate(element => element.scrollWidth <= document.documentElement.clientWidth));
    await page.evaluate(async () => {
      net.version="0.3.22";
      net.connection.session="ready";
      net.modules[0].pwm=true;
      net.modules[0].service_supported=true;
      net.modules[0].health={position:1,received:12345,ms:17,errors:3,missing:["AT+Find=1"],
        groups:{identity:"missing",outputs:"ok",pwm:"ok"},outputs:[1,0,0,0,0,1],pwm:37,
        led:{},uart:{0:{tx:1,rx:0,at:12345}},history:[{BOOTS:"13",SW:"1",PLANNED:"1"}]};
      await panel.load();
    });
    const details=panel.locator(".health-detail");
    for(const message of ["TX 1","WY1 wł.","PWM 37%","AT+Find=1","planowany"])
      assert((await details.textContent()).includes(message),message);
    assert((await panel.locator(".connection-table").textContent()).includes("Częściowo"));
    assert(await panel.evaluate(el=>el.scrollWidth <= document.documentElement.clientWidth));
    await panel.getByText("Audyt reguł i monitor komunikacji").click();
    await panel.getByRole("button",{name:"Pokaż wyniki"}).click();
    await panel.getByText(/Reguły 16\/16/).waitFor();
    assert((await panel.locator("pre").first().textContent()).includes("slot bez akcji"));
    const serviceCalls=()=>page.evaluate(()=>calls.filter(m=>m.action==="service"));
    const restart=panel.getByRole("button",{name:"Restartuj wybrany moduł"});
    page.once("dialog", dialog=>dialog.dismiss());
    await restart.click();
    assert.deepEqual(await serviceCalls(),[]);
    await panel.getByRole("button",{name:"Odczytaj adres po pozycji"}).click();
    await panel.getByText("Odpowiedź ID 1",{exact:true}).waitFor();
    page.once("dialog",dialog=>dialog.accept());
    await restart.click();
    assert.deepEqual((await serviceCalls()).map(m=>[m.operation,m.module,m.confirmed]),
      [["position",1,false],["restart",1,true]]);
    await page.evaluate(async()=>{net.connection.session="active";await panel.load();});
    assert(await restart.isDisabled());
    assert.deepEqual(errors,[]);
  } finally { await browser.close(); }
});
