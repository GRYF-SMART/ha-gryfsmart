// Build a new label-only payload. Nothing from the parsed project, including
// nested assignments and TCP routes, is passed through as an opaque object.
function projectForNames(raw) {
  function requireField(condition) {
    if(!condition) throw new Error("Nieprawidłowa struktura projektu GRYFEXPERT. Sprawdź plik .gryf.json.");
  }
  function fields(obj) {
    requireField(obj && typeof obj==="object" && !Array.isArray(obj));
    const result=Object.create(null);
    for(const [name,value] of Object.entries(obj)){
      const key=name.toLowerCase();
      requireField(!(key in result));
      result[key]=value;
    }
    return result;
  }
  function text(value) { requireField(typeof value==="string");return value; }
  function number(value) { requireField(Number.isSafeInteger(value));return value; }
  function list(value,convert) { requireField(Array.isArray(value));return value.map(convert); }
  function host(value) {
    requireField(/^[a-z0-9._:-]*$/i.test(text(value)));
    return value;
  }
  function connection(item) {
    const c=fields(item), mode=text(c.mode);
    requireField(["RTI","HA","COM","TCP"].includes(mode));
    const route={mode};
    if(mode!=="TCP") return route;
    if(c.host!==undefined) route.host=host(c.host);
    if(c.tcpport!==undefined) route.tcpport=number(c.tcpport);
    if(c.gateway!=null) {
      const g=fields(c.gateway);
      route.gateway={mac:text(g.mac),model:text(g.model)};
      if(g.host!==undefined) route.gateway.host=host(g.host);
      if(g.port!==undefined) route.gateway.port=number(g.port);
    }
    return route;
  }
  function device(item) {
    const d=fields(item), result={id:number(d.id),model:text(d.model)};
    for(const name of ["name","pwmname","pwmgroup"])
      if(d[name]!=null) result[name]=text(d[name]);
    for(const name of ["inputnames","outputnames","regulatornames","temperaturenames"])
      if(name in d) result[name]=list(d[name],text);
    for(const name of ["inputgroups","outputgroups","thermostatgroups"]) {
      if(d[name]==null) continue;
      result[name]={};
      for(const [channel,room] of Object.entries(fields(d[name]))) {
        requireField(/^[1-9][0-9]*$/.test(channel));
        result[name][channel]=text(room);
      }
    }
    return result;
  }
  const project=fields(raw);
  const result={schemaversion:"schemaversion" in project?number(project.schemaversion):1};
  if(result.schemaversion===1) {
    requireField(!("branches" in project));
    result.devices=list(project.devices,device);
    if(project.connection && "mode" in fields(project.connection))
      result.connection=connection(project.connection);
  } else if(result.schemaversion===2) {
    requireField(!("devices" in project || "connection" in project));
    result.branches=list(project.branches,item=>{
      const b=fields(item);
      return {id:text(b.id),name:text(b.name),connection:connection(b.connection),devices:list(b.devices,device)};
    });
  } else throw new Error("Nieobsługiwana wersja projektu GRYFEXPERT.");
  if("roomgroups" in project) result.roomgroups=list(project.roomgroups,item=>{
    const r=fields(item),room={id:text(r.id),name:text(r.name)};
    if("icon" in r) room.icon=text(r.icon);
    return room;
  });
  return result;
}

class GryfNamesEditor extends HTMLElement {
  constructor() { super(); this.attachShadow({mode:"open"}); }
  set hass(value) { this._hass = value; const cloud=this.shadowRoot.querySelector("gryfsmart-cloud-projects");if(cloud)cloud.hass=value;if (this.isConnected && !this.started) this.start(); }
  connectedCallback() { if (this._hass && !this.started) this.start(); }
  async api(action, data = {}) {
    let timer;
    try {
      return await Promise.race([
        this._hass.callWS({type:"gryfsmart/names",action,...data}),
        new Promise((_,reject) => { timer = setTimeout(() => reject(new Error("Brak odpowiedzi HA. Odśwież listę i sprawdź nazwy przed ponowieniem.")),15000); })
      ]);
    } finally { clearTimeout(timer); }
  }
  start() {
    this.started = true;
    this.shadowRoot.innerHTML = `<style>
    :host{display:block;margin-bottom:18px}*{box-sizing:border-box}
    section{padding:22px;border:1px solid var(--divider-color,#ddd);border-radius:14px;background:var(--card-background-color,white);overflow-wrap:anywhere}
    h2{font-size:19px;margin:0 0 12px}h3{font-size:16px;margin:12px 0}
    label{display:block;margin:12px 0}input,select,button{font:inherit;color:inherit;background:var(--card-background-color,white);border:1px solid var(--divider-color,#ccc);border-radius:7px;padding:10px;max-width:100%}
    button,summary{cursor:pointer}button:disabled,select:disabled{opacity:.55;cursor:default}
    button.primary{background:#73439b;color:white;border-color:#73439b}
    .hint{color:var(--secondary-text-color);line-height:1.55}.status{white-space:pre-wrap}.error{color:var(--error-color,#ba263e)}
    .row{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:12px 0}.row label{min-width:0;margin:0}
    .mapping{margin:10px 0;padding:14px;background:var(--primary-background-color,#f6f5fa);border-radius:10px}
    .mapping h3{margin:0 0 6px}.mapping label{display:grid;grid-template-columns:1fr;gap:5px}
    .mapping select{min-width:0;width:100%}.mapping details{margin-top:8px}.channels{max-height:240px;overflow:auto;line-height:1.65}
    .channels strong{display:block;margin-top:8px}.tools{margin-top:18px;border-top:1px solid var(--divider-color,#ddd);padding-top:8px}
    @media(max-width:500px){section{padding:16px}.row button,.row label,select,input{width:100%}.mapping{padding:10px}}
    </style>
    <section><h2>Import projektu GRYFEXPERT</h2>
    <p class="hint">Wybierz plik .gryf.json z komputera. Sprawdź przypisanie gałęzi, nazwy i obwody przed zapisem w Home Assistant. Reguły, hasła i klucze pozostają na komputerze.</p>
    <div class="row"><label>Projekt GRYFEXPERT <input type="file" accept=".json,.gryf.json" aria-label="Projekt GRYFEXPERT"></label>
    <button class="import">Pokaż podgląd importu</button></div>
    <div class="preview"></div>
    <p class="status" role="status"></p>
    <div class="tools"><h3>Regulatory i projekty w chmurze</h3>
    <div class="row"><label>Gałąź <select class="network" aria-label="Instalacja nazw"></select></label>
    <button class="refresh">Odśwież listę</button></div>
    <label>Regulator <select class="regulator" aria-label="Regulator do nazwania"></select></label>
    <label>Nazwa panelu / regulatora <input class="name" maxlength="18" aria-label="Nazwa panelu / regulatora"></label>
    <button class="rename">Zapisz nazwę w HA</button></div><p class="rename-status" role="status"></p><gryfsmart-cloud-projects></gryfsmart-cloud-projects></section>`;
    const q = s => this.shadowRoot.querySelector(s);
    const cloud=q("gryfsmart-cloud-projects");cloud.hass=this._hass;
    cloud.addEventListener("names-imported",()=>{void this.run(()=>this.load());});
    q(".network").onchange = () => this.selectNetwork();
    q(".regulator").onchange = () => this.selectedName();
    q(".refresh").onclick = () => this.run(() => this.load());
    q(".rename").onclick = () => this.run(async () => {
      const [module,channel] = q(".regulator").value.split(":").map(Number);
      if (!module || !channel) throw new Error("Wybierz regulator");
      await this.api("rename",{entry:q(".network").value,module,channel,name:q(".name").value});
      await this.load();
      this.status("Nazwa regulatora zapisana w HA. Karty bez własnego tytułu użyją tej nazwy.");
    });
    q('input[type="file"]').onchange = () => {this.resetPreview();this.status("");};
    q(".import").onclick = () => this.run(async () => {
      this.resetPreview();
      const file=q('input[type="file"]').files[0];
      if(!file || file.size>10000000) throw new Error("Wybierz projekt GRYFEXPERT (maks. 10 MB).");
      const content=await file.text();
      let parsed;
      try{ parsed=JSON.parse(content); }
      catch {throw new Error("Nie udało się odczytać JSON. Wybierz poprawny plik projektu.");}
      const project=projectForNames(parsed);
      const selected=q(".network").value;
      const mapping=project.schemaversion===1 && this.networks?.length===1 && selected && project.connection?.mode!=="TCP"
        ? {legacy:selected} : {};
      await this.preview(project,mapping);
    },"import");
    void this.run(() => this.load());
  }
  resetPreview() {
    this.shadowRoot.querySelector(".preview").replaceChildren();
    this.token=null;
  }
  async preview(project,mapping) {
    this.token=null;
    const plan=await this.api("branches_preview",{project,mapping});
    const root=this.shadowRoot.querySelector(".preview");
    const add=(parent,tag,value,cls="")=>{
      const node=document.createElement(tag);
      node.className=cls;
      node.textContent=value;
      parent.append(node);
      return node;
    };
    root.replaceChildren();
    const legacy=project.schemaversion===1;
    const sources=new Map(legacy?[["legacy",project]]:project.branches.map(b=>[b.id.trim().normalize("NFC"),b]));
    const rooms=new Map((project.roomgroups||[]).map(r=>[r.id,r.name]));
    add(root,"h3","Podgląd importu");
    add(root,"p","Gałęzie · "+plan.branches.length+"    ·    Nazwy · "+plan.count+
      (project.roomgroups?"    ·    Pomieszczenia · "+rooms.size:"    ·    Projekt bez grup"),"hint");
    for(const row of plan.branches) {
      const block=add(root,"div","","mapping");
      const source=sources.get(row.id);
      const c=source?.connection;
      add(block,"h3",row.name);
      const address=c?.mode==="TCP"?[c.host&&c.host+":"+(c.tcpport??5002),c.gateway?.mac]:[c?.mode];
      add(block,"div",[...address,"Moduły · "+row.modules,"Nazwy · "+row.count].filter(Boolean).join("  ·  "),"hint");
      const label=add(block,"label","Połączenie Home Assistant");
      const select=add(label,"select","");
      select.setAttribute("aria-label","Połączenie dla "+row.name);
      this.option(select,"",row.candidates.length?"Wybierz połączenie":"Brak zgodnego połączenia");
      for(const entry of plan.entries) {
        if(!row.candidates.includes(entry.entry)) continue;
        const connection=this.routes?.get(entry.entry);
        const target=connection?.host?connection.host+":"+connection.port:connection?.target;
        this.option(select,entry.entry,target?entry.title+" · "+target:entry.title);
      }
      select.value=row.entry||"";
      select.dataset.empty=String(!row.candidates.length);
      select.onchange=()=>this.run(async()=>{
        const next={...mapping,[row.id]:select.value};
        if(!select.value) delete next[row.id];
        await this.preview(project,next);
      },"import");
      const missing="Ustawienia → Urządzenia i usługi → GRYFSMART → Dodaj wpis";
      add(block,"div",row.reason+(!row.candidates.length&&!row.reason.includes(missing)?" "+missing+".":""),row.entry?"hint":"error");
      if(source) this.channelPreview(block,source.devices,rooms,add);
    }
    const ready=plan.ready&&!!plan.token;
    if(ready) {
      this.token=plan.token;
      add(root,"p",(legacy?"":"Nazwy gałęzi zastąpią nazwy przypisanych połączeń w HA. ")+
        "Import zapisze nazwy i przypisania pomieszczeń w HA. Własne nazwy encji zachowają pierwszeństwo. Urządzenia pozostaną bez zmian.","hint");
    }
    const controls=add(root,"div","","row");
    const accept=add(controls,"button","Zatwierdź import do HA","primary apply");
    accept.onclick=()=>this.run(async()=>{
      if(!this.token||this.token!==plan.token) return;
      this.resetPreview();
      const result=await this.api("branches_apply",{token:plan.token});
      const imported="Zaimportowano "+result.count+" nazw oraz przypisania grup do HA. Liczba gałęzi · "+result.branches+".";
      this.shadowRoot.querySelector('input[type="file"]').value="";
      try { await this.load(); }
      catch {this.status(imported+" Odśwież listę, aby sprawdzić wynik.",true);return;}
      this.dispatchEvent(new CustomEvent("branches-imported",{detail:this.networks}));
      this.status(imported);
    },"import");
    add(controls,"button","Anuluj").onclick=()=>{this.resetPreview();this.status("Anulowano import.");};
    this.status(ready?"Sprawdź przypisania i zatwierdź import.":"Przed importem przypisz każdej gałęzi oddzielne, zgodne połączenie.",!ready);
  }
  channelPreview(block,devices,rooms,add) {
    const details=add(block,"details","");
    add(details,"summary","Nazwy i obwody");
    const list=add(details,"div","","channels");
    for(const d of devices) {
      add(list,"strong",["ID "+d.id,d.model,d.name].filter(Boolean).join(" · "));
      const channel=(type,name,room)=>{
        if(name||room) add(list,"div",[type,name,rooms.get(room)].filter(Boolean).join(" · "));
      };
      for(const [label,names,groups] of [
        ["Wejście",d.inputnames,d.inputgroups],["Wyjście",d.outputnames,d.outputgroups],
        ["Regulator",d.regulatornames,d.thermostatgroups],["Czujnik",d.temperaturenames]
      ]) {
        const ids=new Set([...(names||[]).map((_,i)=>String(i+1)),...Object.keys(groups||{})]);
        for(const id of ids) channel(label+" "+id,names?.[Number(id)-1],groups?.[id]);
      }
      if(d.pwmgroup||d.pwmname&&d.pwmname!=="PWM") channel("PWM",d.pwmname,d.pwmgroup);
    }
  }
  status(text,error=false) {
    const e=this.shadowRoot.querySelector(this.job==="names"?".rename-status":".status");
    e.textContent=text;
    e.classList.toggle("error",error);
  }
  async run(work,job="names") {
    if(this.busy) return;
    this.job=job;
    this.busy=true;
    const controls=()=>this.shadowRoot.querySelectorAll("button,input,select");
    for(const e of controls()) e.disabled=true;
    this.status(job==="import"?"Sprawdzanie projektu…":"Przetwarzanie nazw…");
    try { await work(); }
    catch(e) { this.status(e.message || e.error?.message || "Operacja nie powiodła się.",true); }
    finally {
      this.busy=false;
      this.job=null;
      for(const e of controls()) e.disabled=e.dataset.empty==="true"||(e.classList.contains("apply")&&!this.token);
    }
  }
  option(select,value,text) { const o=document.createElement("option");o.value=value;o.textContent=text;select.append(o); }
  async load() {
    this.networks=await this.api("list");
    const select=this.shadowRoot.querySelector(".network"), selected=select.value;
    select.replaceChildren();
    for(const n of this.networks) this.option(select,n.entry,n.title);
    if(this.networks.some(n=>n.entry===selected)) select.value=selected;
    this.selectNetwork();this.status("Lista nazw gotowa.");
  }
  selectNetwork() {
    const select=this.shadowRoot.querySelector(".network");
    const cloud=this.shadowRoot.querySelector("gryfsmart-cloud-projects");
    cloud.entryTitle=select.selectedOptions[0]?.textContent || "";
    cloud.entry=select.value;
    this.regulators();
  }
  openMonitoring(entry) {
    const select=this.shadowRoot.querySelector(".network");
    if(this.busy||!this.networks?.some(n=>n.entry===entry))return false;
    select.value=entry;
    this.selectNetwork();
    this.shadowRoot.querySelector("gryfsmart-cloud-projects").focusMonitoring();
    return true;
  }
  regulators() {
    const network=this.networks.find(n=>n.entry===this.shadowRoot.querySelector(".network").value);
    const select=this.shadowRoot.querySelector(".regulator"), selected=select.value;
    select.replaceChildren();
    for(const m of network?.modules || []) for(let n=1;n<=m.thermostats;n++) this.option(select,`${m.id}:${n}`,`${m.names.module || m.model} · ID ${m.id} · ${m.names["thermostat_"+n] || "Regulator "+n}`);
    if([...select.options].some(o=>o.value===selected)) select.value=selected;
    this.selectedName();
  }
  selectedName() {
    const [id,n]=this.shadowRoot.querySelector(".regulator").value.split(":").map(Number);
    const network=this.networks.find(x=>x.entry===this.shadowRoot.querySelector(".network").value);
    this.shadowRoot.querySelector(".name").value=network?.modules.find(m=>m.id===id)?.names["thermostat_"+n] || (n ? "Regulator "+n : "");
  }
}
if(!customElements.get("gryfsmart-names-editor")) customElements.define("gryfsmart-names-editor",GryfNamesEditor);
