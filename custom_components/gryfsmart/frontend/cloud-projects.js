class GryfCloudProjects extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:"open"});
    this.projects=[];this.versions=[];this._entry="";this.signedIn=false;this.busy=false;
  }
  set hass(value) { this._hass=value;if(this.isConnected&&!this.started)this.start(); }
  set entry(value) {
    value=String(value || "");
    if(value===this._entry)return;
    this._entry=value;
    this.clearPreview();
    if(this.started){this.monitoring=false;this.q(".monitor-guide").hidden=true;this.controls();this.status("Wybrano inną instalację. Pobierz podgląd projektu przed importem lub edycją.");}
  }
  get entry() { return this._entry; }
  get currentPreview() { return this.preview ? {...this.preview,modules:this.preview.modules.map(module=>({...module}))} : null; }
  connectedCallback() { if(this._hass&&!this.started)this.start(); }
  disconnectedCallback() { clearTimeout(this.sessionTimer);clearTimeout(this.previewTimer); }
  q(selector) { return this.shadowRoot.querySelector(selector); }
  start() {
    this.started=true;
    this.shadowRoot.innerHTML=`<style>
      :host{display:block;margin:20px 0;padding-top:18px;border-top:1px solid var(--divider-color,#ddd);min-width:0}
      h3{font-size:21px;margin:0 0 12px}h4{margin:12px 0 6px;font-size:17px}
      label{display:block;margin:12px 0}input,select,button{font:inherit;color:inherit;background:var(--card-background-color,white);border:1px solid var(--divider-color,#ccc);border-radius:7px;padding:10px;box-sizing:border-box;max-width:100%}
      input,select{display:block;width:100%;margin-top:5px}button{cursor:pointer;margin:4px 4px 4px 0;white-space:normal}button:disabled{opacity:.5;cursor:default}
      .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,230px),1fr));gap:0 14px}.hint,.account{color:var(--secondary-text-color);line-height:1.6;overflow-wrap:anywhere}
      .status{white-space:pre-wrap;overflow-wrap:anywhere}.error{color:var(--error-color,#ba263e)}.preview{padding:14px;border:1px solid var(--divider-color,#ddd);border-radius:9px;margin:12px 0;overflow-wrap:anywhere}
      ul{padding-left:22px;line-height:1.6}.primary{background:var(--primary-color,#713b87);color:var(--text-primary-color,white)}[hidden]{display:none!important}
    </style>
    <h3>Projekt z chmury GRYFSMART</h3>
    <p class="monitor-guide" hidden></p>
    <p class="hint">Wczytaj projekt, aby włączyć monitoring GRYF360, zaimportować nazwy i pomieszczenia lub edytować reguły. Sam podgląd nie zmienia instalacji ani pliku w chmurze.</p>
    <div class="login-block">
      <p class="hint">Użyj loginu lub e-maila i hasła konta chmury GRYFSMART. To osobne dane od konta Home Assistant. Logowanie przez Google nie jest dostępne w tym panelu. Użyj konta z loginem i hasłem.</p>
      <div class="grid"><label>Login lub e-mail chmury<input class="login" autocomplete="username" autocapitalize="none" spellcheck="false" aria-label="Login lub e-mail chmury"></label>
      <label>Hasło chmury GRYFSMART<input class="password" type="password" autocomplete="current-password" aria-label="Hasło chmury GRYFSMART"></label></div>
      <button class="sign-in">Zaloguj do chmury</button>
    </div>
    <div class="signed-block" hidden>
      <p class="account"></p><button class="sign-out">Wyloguj z chmury</button><button class="projects-load">Pobierz listę projektów</button>
      <label>Projekt w chmurze<select class="project" aria-label="Projekt w chmurze"></select></label>
      <button class="projects-more" hidden>Pokaż kolejne projekty</button>
      <label>Wersja projektu<select class="revision" aria-label="Wersja projektu"></select></label>
      <button class="versions-more" hidden>Pokaż starsze wersje</button>
      <p class="hint">Sesja chmury jest tymczasowa. Hasło i token logowania nie są zapisywane przez ten panel na urządzeniu.</p>
      <button class="preview-load">Pobierz podgląd</button>
      <div class="preview" hidden><h4>Wczytany projekt</h4><p class="preview-title"></p><p class="preview-counts"></p><ul class="preview-modules"></ul>
        <div class="monitor"></div>
        <p class="hint">Import poniżej zapisuje w HA wyłącznie nazwy i przypisania pomieszczeń. Zapis reguł w module lub nowej wersji projektu to osobna czynność w edytorze.</p>
        <button class="import primary">Importuj nazwy i pomieszczenia do HA</button>
      </div>
    </div><p class="status" role="status" aria-live="polite"></p>`;
    this.q(".sign-in").onclick=()=>this.run(async()=>{
      const login=this.q(".login").value.trim(),password=this.q(".password").value;
      this.q(".password").value="";
      if(!login||!password)throw new Error("Podaj login lub e-mail oraz hasło chmury GRYFSMART.");
      this.session(await this.api("login",{login,password}));
      if(this.monitoring)await this.loadProjects(false);
      else this.status("Zalogowano do chmury. Pobierz listę projektów.");
    },"Logowanie do chmury…");
    this.q(".sign-out").onclick=()=>this.run(async()=>{
      try { await this.api("logout"); }
      finally { this.session({signed_in:false}); }
      this.status("Wylogowano z chmury GRYFSMART.");
    },"Wylogowywanie z chmury…");
    this.q(".projects-load").onclick=()=>this.run(()=>this.loadProjects(false),"Pobieranie listy projektów…");
    this.q(".projects-more").onclick=()=>this.run(()=>this.loadProjects(true),"Pobieranie kolejnych projektów…");
    this.q(".versions-more").onclick=()=>this.run(()=>this.loadVersions(true),"Pobieranie starszych wersji…");
    this.q(".project").onchange=()=>{
      this.clearVersions();
      if(this.selectedProject())void this.run(()=>this.loadVersions(false),"Pobieranie wersji projektu…");
      else {this.controls();this.status("Wybierz projekt w chmurze.");}
    };
    this.q(".revision").onchange=()=>{this.clearPreview();this.controls();this.status("Pobierz podgląd wybranej wersji.");};
    this.q(".preview-load").onclick=()=>this.run(async()=>{
      const project=this.selectedProject(),revision=this.selectedRevision(),entry=this.entry;
      if(!project||!revision||!entry)throw new Error("Wybierz instalację HA, projekt i wersję.");
      this.clearPreview();
      const result=await this.api("preview",{entry,project:project.local_uuid,revision:revision.revision});
      if(entry!==this.entry||project.local_uuid!==this.q(".project").value||String(revision.revision)!==this.q(".revision").value){
        this.status("Wybór zmienił się podczas pobierania. Pobierz podgląd ponownie.");return;
      }
      this.openPreview(result,{entry,project:project.local_uuid});
      this.status("Podgląd gotowy. Monitoring GRYF360 i import nazw włączasz osobno.");
    },"Pobieranie podglądu projektu…");
    this.q(".import").onclick=()=>this.run(async()=>{
      const preview=this.currentPreview;
      if(!preview||preview.entry!==this.entry||this.namesImported)throw new Error("Pobierz aktualny podgląd projektu.");
      const result=await this.api("import",{entry:this.entry,token:preview.token});
      if(this.preview?.token===preview.token)this.namesImported=true;
      this.dispatchEvent(new CustomEvent("names-imported",{detail:{count:result.count},bubbles:true,composed:true}));
      this.status(`Zaimportowano ${result.count} nazw i przypisania pomieszczeń do HA.`);
    },"Importowanie nazw i pomieszczeń do HA…");
    this.fillProjects();this.fillVersions();this.controls();
    void this.run(async()=>{
      this.session(await this.api("status"));
      this.status(this.signedIn?"Sesja chmury gotowa. Pobierz listę projektów.":"Zaloguj się do chmury GRYFSMART, aby wybrać projekt.");
    },"Sprawdzanie sesji chmury…");
  }
  focusMonitoring() {
    this.monitoring=true;
    const guide=this.q(".monitor-guide");
    guide.textContent=`GRYF360 · ${this.entryTitle || this.entry}. Wybierz projekt i pobierz podgląd najnowszej wersji. Potem wybierz „Włącz monitoring”.`;
    guide.hidden=false;
    if(this.signedIn&&!this.busy&&!this.projects.length)
      void this.run(()=>this.loadProjects(false),"Pobieranie listy projektów…");
    const active=this.q(".monitor gryfsmart-monitoring");
    (active||this).scrollIntoView({block:"start"});
    if(!active)this.q(this.signedIn?".project":".login").focus({preventScroll:true});
  }
  async api(action,data={}) {
    let timer;
    try { return await Promise.race([
      this._hass.callWS({type:"gryfsmart/cloud",action,...data}),
      new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error("Brak odpowiedzi chmury. Sprawdź połączenie. Jeśli import trwał, odśwież nazwy w HA przed ponowieniem.")),action==="preview"?60000:35000);})
    ]); } finally {clearTimeout(timer);}
  }
  async run(work,message) {
    if(this.busy)return;
    this.busy=true;this.controls();this.status(message);
    try {await work();}
    catch(error) {
      this.q(".password").value="";
      if(["cloud_login_required","cloud_session_expired","cloud_login_failed"].includes(error.code))this.session({signed_in:false});
      if(error.code==="cloud_preview_expired")this.clearPreview();
      this.status(error.message||String(error),true);
    } finally {this.busy=false;this.controls();}
  }
  session(data) {
    clearTimeout(this.sessionTimer);
    this.sessionGeneration=(this.sessionGeneration||0)+1;
    this.signedIn=Boolean(data.signed_in);this.user=data.user||null;this.expiresAt=data.expires_at||null;
    if(!this.signedIn){
      this.projects=[];this.nextProjects=null;this.clearVersions();this.fillProjects();this.q(".password").value="";
    } else if(this.expiresAt) {
      const delay=Date.parse(this.expiresAt)-Date.now();
      if(Number.isFinite(delay))this.sessionTimer=setTimeout(()=>{
        this.session({signed_in:false});this.controls();this.status("Sesja chmury wygasła. Zaloguj się ponownie.",true);
      },Math.max(0,delay));
    }
    this.q(".account").textContent=this.user?.username||this.user?.email?`Zalogowano: ${this.user.username||this.user.email}`:"Zalogowano do chmury GRYFSMART";
    this.controls();
  }
  async loadProjects(more) {
    const selected=this.q(".project").value,generation=this.sessionGeneration;
    const result=await this.api("projects",more&&this.nextProjects!==null?{after:this.nextProjects}:{});
    if(generation!==this.sessionGeneration||!this.signedIn)return;
    if(!more){this.projects=[];this.clearVersions();}
    for(const project of result.projects||[])if(!this.projects.some(item=>item.local_uuid===project.local_uuid))this.projects.push(project);
    this.nextProjects=result.next_after_id??null;
    this.fillProjects(more?selected:"");
    this.status(this.projects.length?"Wybierz projekt i jego wersję.":"Na tym koncie nie ma zapisanych projektów.");
  }
  async loadVersions(more) {
    const project=this.selectedProject();
    if(!project)throw new Error("Wybierz projekt w chmurze.");
    const selected=this.q(".revision").value,generation=this.sessionGeneration;
    const result=await this.api("versions",{project:project.local_uuid,...(more&&this.nextVersions!==null?{before:this.nextVersions}:{})});
    if(generation!==this.sessionGeneration||!this.signedIn||project.local_uuid!==this.q(".project").value)return;
    if(!more)this.versions=[];
    for(const version of result.versions||[])if(!this.versions.some(item=>item.revision===version.revision))this.versions.push(version);
    this.nextVersions=result.next_before_revision??null;
    this.fillVersions(more?selected:"");
    if(this.monitoring&&!more&&this.versions.some(v=>v.revision===project.current_revision)){
      this.q(".revision").value=String(project.current_revision);
      this.status("Wybrano najnowszą wersję. Pobierz podgląd, aby sprawdzić moduły.");
      return;
    }
    this.status(this.versions.length?"Wybierz wersję i pobierz podgląd projektu.":"Projekt nie ma dostępnych wersji.");
  }
  option(select,value,text) {const option=document.createElement("option");option.value=String(value);option.textContent=String(text);select.append(option);}
  fillProjects(selected="") {
    const select=this.q(".project");select.replaceChildren();this.option(select,"","— Wybierz projekt —");
    for(const project of this.projects)this.option(select,project.local_uuid,`${project.name} · wersja ${project.current_revision}`);
    if(this.projects.some(item=>item.local_uuid===selected))select.value=selected;
  }
  fillVersions(selected="") {
    const select=this.q(".revision");select.replaceChildren();this.option(select,"","— Wybierz wersję —");
    for(const version of this.versions)this.option(select,version.revision,`Wersja ${version.revision} · ${version.created_at||"brak daty"}${version.app_version?" · GRYFEXPERT "+version.app_version:""}`);
    if(this.versions.some(item=>String(item.revision)===selected))select.value=selected;
  }
  selectedProject() {return this.projects.find(project=>project.local_uuid===this.q(".project").value);}
  selectedRevision() {return this.versions.find(version=>String(version.revision)===this.q(".revision").value);}
  clearVersions() {this.versions=[];this.nextVersions=null;this.clearPreview();if(this.started)this.fillVersions();}
  clearPreview() {
    const hadPreview=Boolean(this.preview);this.preview=null;this.namesImported=false;clearTimeout(this.previewTimer);
    if(this.started){this.q(".preview").hidden=true;this.q(".monitor").replaceChildren();}
    if(hadPreview)this.dispatchEvent(new CustomEvent("cloud-project-cleared",{bubbles:true,composed:true}));
  }
  openPreview(data,context) {
    this.preview={...data,...context,modules:(data.modules||[]).map(module=>({...module}))};this.namesImported=false;
    this.q(".preview-title").textContent=`${data.name} · wersja ${data.revision}`;
    this.q(".preview-counts").textContent=`Moduły: ${this.preview.modules.length} · Nazwy: ${data.names} · Pomieszczenia: ${data.rooms}`;
    const list=this.q(".preview-modules");list.replaceChildren();
    for(const module of this.preview.modules){const item=document.createElement("li");item.textContent=`ID ${module.id} · ${module.model}${module.name?" · "+module.name:""}`;list.append(item);}
    this.q(".preview").hidden=false;
    const monitor=document.createElement("gryfsmart-monitoring");
    monitor.context={owner:this,entry:this.entry,title:this.entryTitle||this.entry,preview:this.preview};
    this.q(".monitor").replaceChildren(monitor);
    clearTimeout(this.previewTimer);
    this.previewTimer=setTimeout(()=>{this.clearPreview();this.controls();this.status("Podgląd projektu wygasł. Pobierz go ponownie przed edycją lub importem.",true);},600000);
    this.controls();
    this.dispatchEvent(new CustomEvent("project-opened",{detail:this.currentPreview,bubbles:true,composed:true}));
  }
  refreshAfterSave(data) {
    if(!this.preview)return;
    this.openPreview(data,{entry:this.preview.entry,project:this.preview.project});
    const version={revision:data.revision,app_version:"",created_at:"zapisana przed chwilą"};
    if(!this.versions.some(item=>item.revision===data.revision))this.versions.unshift(version);
    const project=this.selectedProject();if(project){project.current_revision=data.current_revision??data.revision;this.fillProjects(project.local_uuid);}
    this.fillVersions(String(data.revision));this.controls();this.status(`Zapisano nową wersję ${data.revision} projektu w chmurze.`);
  }
  controls() {
    if(!this.started)return;
    for(const element of this.shadowRoot.querySelectorAll("button,input,select"))element.disabled=this.busy;
    this.q(".login-block").hidden=this.signedIn;this.q(".signed-block").hidden=!this.signedIn;
    this.q(".project").disabled=this.busy||!this.projects.length;
    this.q(".revision").disabled=this.busy||!this.versions.length;
    this.q(".projects-more").hidden=this.nextProjects===undefined||this.nextProjects===null;
    this.q(".versions-more").hidden=this.nextVersions===undefined||this.nextVersions===null;
    this.q(".preview-load").disabled=this.busy||!this.signedIn||!this.entry||!this.selectedProject()||!this.selectedRevision();
    this.q(".import").disabled=this.busy||!this.preview||!this.entry||this.preview.entry!==this.entry||this.namesImported;
  }
  status(text,error=false) {const element=this.q(".status");element.textContent=text;element.classList.toggle("error",error);}
}
if(!customElements.get("gryfsmart-cloud-projects"))customElements.define("gryfsmart-cloud-projects",GryfCloudProjects);
