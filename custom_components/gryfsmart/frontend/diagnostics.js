// Only cached values on panel open. No arbitrary serial commands from the UI.
const groupNames = {identity:"ID",inputs:"Wejścia",outputs:"Wyjścia",pwm:"PWM",led:"LED",
  flags:"Flagi",shutters:"Rolety",thermostats:"Termostaty",temperatures:"Temperatura"};
const stamp = t => t ? new Date(t*1000).toLocaleString("pl-PL") : "—";
const labels = {ok:"OK", partial:"Częściowo", missing:"Brak"};
const colors = {ok:"good", partial:"warn", missing:"error"};
function add(parent, tag, text="", cls="") {
  const node=document.createElement(tag);
  node.textContent=text;
  node.className=cls;
  parent.append(node);
  return node;
}
export function branchCard(net, open) {
  const c=net.connection||{}, serial=c.transport==="serial";
  const first=net.modules.find(m=>m.id===1);
  const card=document.createElement("details");
  card.className="connection-card";
  card.dataset.entry=net.entry;
  card.open=open;
  const head=add(card,"summary","","branch-head");
  const title=add(head,"span","","branch-title");
  add(title,"strong",net.title);
  const ready=c.connected&&c.session==="ready";
  const state=c.session==="recovery"?"Niedokończona aktualizacja Flash — wymagane odzyskanie":
    c.session==="active"?"Sesja serwisowa — sterowanie HA wstrzymane":
    ready?"Połączono":c.connected?"Oczekiwanie na gotowość":"Brak połączenia";
  add(title,"span",state,"connection-state "+(ready?"connection-good":"connection-warn"));
  const info=add(head,"span","","branch-info");
  function field(label,value) {
    const metric=add(info,"span");
    add(metric,"small",label,"hint");
    add(metric,"span",value);
  }
  field(serial?"Moduł ID 1":"Model bramki",c.model||first?.model||"—");
  field("Firmware",c.firmware||first?.firmware||"—");
  field("Moduły",String(net.modules.length));
  if(serial) {
    field("RS-232",c.target||"—");
    field("Parametry",c.parameters||"—");
  } else {
    field("Adres i port",c.host&&c.port?`${c.host}:${c.port}`:c.target||"—");
    field("MAC",c.mac||"Brak odczytu");
    if(c.duplicate_mac) add(head,"span","Powtórzony MAC. Sprawdź bramki pojedynczo.","connection-error");
    else if(c.stable_mac===false) add(head,"span","Brak stałego MAC. Sprawdź przypisanie gałęzi przed importem.","connection-warn");
    if(c.invalid_dns) add(head,"span","Sprawdź adres DNS w ustawieniach bramki.","connection-warn");
  }
  add(head,"span","Monitoring i diagnostyka","branch-toggle");
  return card;
}
function overall(m) {
  if (!m.online || m.health?.mismatch) return "missing";
  return Object.values(m.health?.groups||{}).some(v=>v!=="ok") ? "partial" : "ok";
}
function summary(parent, net) {
  const box=add(parent,"div","","health-scroll");
  const table=add(box,"table","","connection-table");
  const head=add(table,"tr");
  const cols=Object.keys(groupNames).filter(k=>k!=="identity" && net.modules.some(m=>m.health?.groups[k]));
  const extended=net.modules.some(m=>m.health);
  for(const name of ["ID","Model","FW","Odpowiedź",...cols.map(k=>groupNames[k]),...(extended?["Błędy"]:[])]) add(head,"th",name);
  for(const m of net.modules) {
    const row=add(table,"tr"), level=overall(m);
    for(const v of [m.id,m.model,m.firmware]) add(row,"td",v);
    add(row,"td",m.health?.mismatch?"Inne ID lub model":level==="missing"?"Brak potwierdzenia":labels[level],"connection-"+colors[level]);
    for(const key of cols) {
      const status=m.health?.groups[key];
      add(row,"td",labels[status]||"—",status?"connection-"+colors[status]:"hint");
    }
    if(extended) add(row,"td",m.health?.errors??"—");
  }
}
function details(parent, m) {
  const h=m.health;
  if(!h) return;
  const part=add(parent,"div","","health-detail");
  add(part,"strong",m.model+" · ID "+m.id+" · "+(h.position?"Pozycja "+h.position:"Połączenie bezpośrednie"));
  add(part,"div","Ostatnia odpowiedź "+stamp(h.received)+" · czas zapytania "+(h.ms==null?"—":h.ms+" ms"));
  add(part,"div","Nieudane próby odczytu od uruchomienia integracji "+h.errors);
  if(h.last_error) add(part,"div","Ostatni błąd · "+h.last_error);
  if(h.missing.length) add(part,"div","Niepotwierdzone · "+h.missing.join(", "),"connection-warn");
  if(h.observed) add(part,"div","Odczyt pozycji · "+h.observed.model+" · ID "+h.observed.id+" · FW "+h.observed.firmware+" · "+stamp(h.observed.at),h.mismatch?"connection-error":"connection-good");
  const readings=add(part,"div","","row");
  (h.outputs||[]).forEach((value,i)=>add(readings,"span","WY"+(i+1)+" "+(value?"wł.":"wył."),value?"connection-good":"hint"));
  if(h.pwm!=null) add(readings,"span","PWM "+h.pwm+"%");
  for(const [ch,value] of Object.entries(h.led)) add(readings,"span","LED "+ch+" · "+value+"%");
  if(!Object.keys(h.uart).length) add(part,"div","Brak raportów o przepełnieniu TX/RX od połączenia.","hint");
  for(const [port,v] of Object.entries(h.uart))
    add(part,"div","UART "+port+" · TX "+v.tx+" · RX "+v.rx+" · "+stamp(v.at),"connection-warn");
  if(h.history.length) {
    const block=add(part,"details"); block.open=true;
    add(block,"summary","Historia restartów · od najnowszego");
    for(const r of h.history.filter(r=>r.INDEX!=null || h.history.length===1)) {
      const cause=r.LAST||r.CAUSE||(r.PLANNED==="1"?"planowany":r.MCUSR?resetCause(r.MCUSR):"brak danych");
      add(block,"div","Start "+r.BOOTS+" · "+cause+" · WDT "+(r.WDT??"—")+" · programowe "+(r.SW??"—")+(r.MCUSR?" · MCUSR "+r.MCUSR:""));
    }
  }
}
function resetCause(hex) {
  const code=parseInt(hex,16);
  return ["zasilanie","zewnętrzny","spadek napięcia","watchdog"].filter((_,i)=>code&(1<<i)).join(", ")||"nieznana";
}
export function diagnosticCard(panel,card,net) {
  summary(card,net);
  const report=add(card,"p","","hint connection-report");
  report.setAttribute("role","status");
  const d=net.diagnostics;
  report.textContent=d?"Ostatni test · "+stamp(d.checked_at)+" · odpowiedziało "+d.responding+"/"+d.total+" modułów · "+d.duration_ms+" ms.":
    "Odczyt nie zmienia konfiguracji ani stanów wyjść.";
  const check=add(card,"button","Sprawdź połączenie (odczyt)","check-connection");
  check.dataset.entry=net.entry;
  check.onclick=()=>panel.testConnection(net,report);
  if(!net.modules.length || !net.version) return;
  add(card,"p","Driver "+net.version+" · Wyniki z chwili odczytu. Kreska oznacza brak funkcji lub danych.","hint");
  const row=add(card,"div","","row");
  const selection=add(row,"select");
  selection.setAttribute("aria-label","Moduł do diagnostyki");
  panel.healthSelection??=new Map();
  for(const m of net.modules) panel.option(selection,m.id,"ID "+m.id+" · "+m.model);
  const initial=panel.healthSelection.get(net.entry)??net.modules.find(m=>overall(m)!=="ok")?.id;
  if(net.modules.some(m=>m.id===initial)) selection.value=String(initial);
  const content=add(card,"div");
  function select(){
    const m=net.modules.find(item=>item.id===Number(selection.value));
    panel.healthSelection.set(net.entry,m.id);
    content.replaceChildren();
    details(content,m);
    const actions=add(content,"div","","row");
    const note=add(content,"div","","hint");
    note.setAttribute("role","status");
    if(net.note && net.noteId===m.id) note.textContent=net.note;
    function button(operation,label){
      const b=add(actions,"button",label,"check-connection");
      b.dataset.entry=net.entry;
      b.disabled=panel.busy||!net.connection.connected||net.connection.session!=="ready";
      b.onclick=async()=>{
        if(panel.busy) return;
        const restart=operation==="restart";
        if(restart && !confirm("Zrestartować "+m.model+" ID "+m.id+" w instalacji "+net.title+"? Wyjścia i PWM mogą chwilowo zgasnąć. Niezapisane ustawienia w RAM zostaną utracone.")) return;
        panel.busy=true;panel.state();
        note.textContent=restart?"Sprawdzanie adresu i restart…":"Odczytywanie…";
        try {
          const result=await panel.api("service",{entry:net.entry,module:m.id,operation,confirmed:restart});
          result.noteId=m.id;
          const index=panel.networks.indexOf(net);
          if(index>=0) panel.networks[index]=result;
          panel.connections();
        } catch(e) {
          note.className="connection-error";
          note.textContent=e.message||"Nie udało się potwierdzić operacji.";
        } finally {panel.busy=false;panel.state();}
      };
    }
    button("position","Odczytaj adres po pozycji");
    if(m.health?.mismatch) return;
    button("module","Sprawdź moduł");
    if(m.outputs && (m.model!=="R0806T-OLD"||Number(m.firmware)>=11)) button("outputs","Odczytaj wszystkie wyjścia");
    if(m.pwm || m.led_channels) button("pwm","Odczytaj PWM");
    if(m.service_supported) {
      button("history","Odczytaj historię restartów");
      button("restart","Restartuj wybrany moduł");
    }
  }
  selection.onchange=select;
  select();
  if(["0.3.22","0.3.23","0.3.24","0.3.25","0.3.26","0.3.27"].includes(net.version)) auditTools(panel,card,net);
  if(net.error_history) errorHistory(panel,card,net);
}

function auditTools(panel,card,net){
  const area=add(card,"details");
  add(area,"summary","Audyt reguł i monitor komunikacji");
  add(area,"p","Audyt odczytuje 16 reguł na moduł, czasy wejść i rolet. Może potrwać kilka minut. Nie zmienia ustawień. Wyniki pozostają w pamięci HA do kolejnego audytu lub restartu.","hint");
  const controls=add(area,"div","","row"), filter=add(controls,"select");
  filter.setAttribute("aria-label","Zakres audytu i monitora");
  panel.option(filter,0,"Wszystkie moduły");
  for(const m of net.modules) panel.option(filter,m.id,"ID "+m.id+" · "+m.model);
  const output=add(area,"div"), note=add(output,"p");
  note.setAttribute("role","status");
  const body=add(output,"pre");
  body.style.cssText="white-space:pre-wrap;overflow-wrap:anywhere;max-height:26rem;overflow:auto";
  let latest=null,sequence=0;
  function button(parent,title,fn){
    const b=add(parent,"button",title);
    b.onclick=async()=>{try{await fn();}catch(e){note.textContent=e.message||"Nie udało się wykonać operacji."; }};
  }
  function call(mode,data={}){
    const module=Number(filter.value);
    return panel.api("audit",{entry:net.entry,mode,...(module?{module}:{}),...data});
  }
  function display(result){
    latest=result;
    const rows=[];
    for(const [id,m] of Object.entries(result.modules)){
      const test=v=>v==null?"—":v?"OK":"brak";
      rows.push("ID "+id+" · "+m.model+" · FW "+m.firmware+" · "+stamp(m.at),
        "Find "+test(m.find)+" / Discovery "+test(m.Discovery)+" / Info "+test(m.Info)+" / ResetStats "+test(m.reset),
        "Reguły "+m.read+"/16 · włączone "+(m.enabled.join(", ")||"—")+" · wejścia "+m.keys+" · rolety "+m.covers,
        "Braki w odczycie: "+(m.missing.join(", ")||"—"),...m.errors,...m.warnings,"");
    }
    note.textContent=result.running?"Trwa audyt. Odczytano modułów: "+Object.keys(result.modules).length:"Ostatni audyt · moduły: "+Object.keys(result.modules).length;
    body.textContent=rows.join("\n");
  }
  async function summary(run){
    const seq=++sequence;
    if(run){await call("scan");note.textContent="Rozpoczęto odczyt…";}
    while(seq===sequence && area.isConnected){
      const response=await call("summary");
      if(seq!==sequence)return;
      display(response);
      if(!response.running || !area.open)return;
      await new Promise(resolve=>setTimeout(resolve,3000));
    }
  }
  button(controls,"Rozpocznij audyt",()=>summary(true));
  button(controls,"Pokaż wyniki",()=>summary(false));
  function download(data){
    const link=document.createElement("a");
    link.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
    link.download="gryfsmart-"+Date.now()+".json";
    link.click();setTimeout(()=>URL.revokeObjectURL(link.href),3000);
  }
  button(controls,"Pobierz odczyt reguł",async()=>download(await call("details")));
  const compare=add(area,"div","","row"), file=add(compare,"input");
  file.type="file";file.accept=".json";file.setAttribute("aria-label","Plik projektu do porównania");
  file.style.maxWidth="100%";
  async function difference(source){
    ++sequence;
    latest=await call("compare",source);
    note.textContent="Porównanie projektu z ostatnim audytem całej instalacji";
    body.textContent=Object.entries(latest.differences).map(([id,rows])=>"ID "+id+" · "+(rows.join(" / ")||"zgodne")).join("\n");
  }
  button(compare,"Porównaj z plikiem",async()=>{
    const chosen=file.files[0];
    if(!chosen||chosen.size>5000000)throw Error("Wybierz projekt .gryf.json do 5 MB.");
    const doc=JSON.parse((await chosen.text()).replace(/^\uFEFF/,""));
    const get=(o,k)=>Object.entries(o||{}).find(([key])=>key.toLowerCase()===k)?.[1];
    const devices=get(doc,"devices");
    if(!Array.isArray(devices))throw Error("Brak modułów w pliku.");
    const project={devices:devices.map(d=>{
      const c=get(d,"configuration");
      return {id:get(d,"id"),model:get(d,"model"),firmware:get(d,"firmware"),position:get(d,"position"),
        configuration:{rules:get(c,"rules"),inputs:get(c,"inputs"),shutters:get(c,"shutters")}};
    })};
    await difference({project});
  });
  button(compare,"Porównaj z otwartym projektem Cloud",()=>{
    if(!panel.cloudProject?.token)throw Error("Najpierw otwórz projekt w chmurze.");
    return difference({token:panel.cloudProject.token});
  });
  add(area,"p","Monitor zapisuje wybrane ramki w RAM przez maks. 24 h. Pokazuje do 500 ostatnich z bufora 1500. Następstwo WE i WY w ciągu 2 s nie dowodzi związku przyczynowego.","hint");
  const tools=add(area,"div","","row");
  async function monitor(mode,live=false){
    const seq=++sequence;
    do{
      const data=await call(mode);
      if(seq!==sequence)return;
      latest=data;
      const lines=[];
      for(const [id,values] of Object.entries(data.metrics)){
        if(Number(filter.value)&&Number(filter.value)!==Number(id))continue;
        lines.push("ID "+id+" · "+values.success+"% · błędów "+values.errors+"/"+values.reads+" · średnio "+(values.mean_ms??"—")+" ms");
        for(const [name,r] of Object.entries(data.commands[id]||{}))
          lines.push(name+" · "+(r.ok?"OK":"błąd")+" · "+r.ms+" ms · prób "+r.attempts+" · błędów "+r.errors+" · "+stamp(r.at));
      }
      note.textContent=(data.seconds?"Monitor aktywny · pozostało "+data.seconds+" s":"Monitor zatrzymany")+" · błędne ramki "+data.invalid;
      body.textContent=lines.concat(data.events.map(r=>stamp(r.at)+" ID "+r.id+" · "+r.event+(r.after?" po "+r.after+" · "+r.ms+" ms":"")),
        data.frames.slice().reverse().map(r=>stamp(r.at)+" "+r.dir+" "+r.ascii.trim()+" "+r.note+"\n"+r.hex)).join("\n");
      if(!live||!area.open||!area.isConnected)return;
      await new Promise(resolve=>setTimeout(resolve,3000));
      mode="report";
    }while(seq===sequence);
  }
  button(tools,"Włącz rejestrację 24 h",()=>monitor("start",true));
  button(tools,"Podgląd na żywo",()=>monitor("report",true));
  button(tools,"Zatrzymaj rejestrację",()=>monitor("stop"));
  button(tools,"Eksportuj widoczny raport",()=>{if(latest)download(latest);else throw Error("Najpierw odczytaj raport.");});
  filter.onchange=()=>{++sequence;latest=null;body.textContent="";note.textContent="Wybierz odczyt.";};
}

function errorHistory(panel,card,net){
  const area=add(card,"details");
  add(area,"summary","Historia błędów komunikacji");
  add(area,"p","Ostatnie 500 błędów instalacji, od najnowszego. Każda nieudana próba ma własny wpis. Kolejny cykl odczytów nie jest ponowieniem.","hint");
  const tools=add(area,"div","","row"),filter=add(tools,"select");
  filter.setAttribute("aria-label","Historia błędów modułu");
  panel.option(filter,0,"Wszystkie moduły");
  for(const m of net.modules)panel.option(filter,m.id,"ID "+m.id+" · "+m.model);
  const refresh=add(tools,"button","Odśwież historię");
  const note=add(area,"p");note.setAttribute("role","status");
  const box=add(area,"div","","health-scroll");
  let rows=[],loading=false;
  const time=t=>new Date(t*1000).toLocaleString("pl-PL",{timeZone:panel._hass.config?.time_zone,
    year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",fractionalSecondDigits:3});
  function render(){
    const visible=rows.filter(r=>!Number(filter.value)||r.id===Number(filter.value));
    note.textContent=visible.length?"Liczba błędów · "+visible.length+" · czas "+(panel._hass.config?.time_zone||"przeglądarki"):"Brak zarejestrowanych błędów w tym zakresie.";
    box.replaceChildren();
    if(!visible.length)return;
    const table=add(box,"table","","connection-table"),head=add(table,"tr");
    for(const text of ["Data i godzina","ID","Komenda","Próba","Przyczyna","Czas","Kolejna próba"])add(head,"th",text);
    for(const r of visible){
      const tr=add(table,"tr");
      for(const value of [time(r.at),r.id,r.command,r.attempt??"—",r.reason,r.ms==null?"—":r.ms+" ms"])add(tr,"td",value);
      add(tr,"td",r.attempt==null?"Raport UART":r.retry_ok==null?"Nie ponowiono":(r.retry_ok?"Sukces":"Błąd")+" · "+time(r.retry_at),
        r.retry_ok==null?"":r.retry_ok?"connection-good":"connection-error");
    }
  }
  async function load(){
    if(loading)return;
    loading=true;refresh.disabled=true;note.textContent="Pobieranie historii…";
    try{rows=(await panel.api("errors",{entry:net.entry})).errors.slice().reverse();render();}
    catch(e){rows=[];box.replaceChildren();note.textContent=e.message||"Nie udało się odczytać historii.";}
    finally{loading=false;refresh.disabled=panel.busy;}
  }
  filter.onchange=render;refresh.onclick=load;area.ontoggle=()=>{if(area.open)load();};
}
