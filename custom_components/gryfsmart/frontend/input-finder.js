// Listen only to validated events already received by the selected HA entry.
const triggers={short_press:[1,"Krótkie naciśnięcie"],long_press:[2,"Długie naciśnięcie"],
  closed:[4,"Zwarcie"],opened:[8,"Rozwarcie"]};

export class InputFinder {
  constructor(panel){
    this.panel=panel;
    this.button=panel.el("listen");
    this.note=panel.el("input-note");
    this.list=panel.el("input-list");
    this.button.onclick=()=>this.active?this.stop("Nasłuch zatrzymany."):this.start();
    this.clear();
  }
  clear(){
    this.stop("");
    this.list.replaceChildren();
    this.hits=new Map();
  }
  stop(message){
    clearTimeout(this.timer);
    this.active=null;
    this.button.textContent="Wykrywaj wejścia";
    this.note.textContent=message;
  }
  async start(){
    this.clear();
    const p=this.panel,{net,entry}=p.selected();
    if(!net||p.busy)return;
    if(p.source==="cloud"&&!p.cloudReady()){
      this.note.textContent="Najpierw otwórz projekt z chmury dla tej instalacji.";return;
    }
    const session=this.active={entry,source:p.source,project:p.cloudProject?.token};
    this.button.textContent="Zatrzymaj nasłuch";
    this.note.textContent="Uruchamianie nasłuchu…";
    const until=Date.now()+60000;
    let cursor={};
    const poll=async()=>{
      if(this.active!==session||!p.isConnected)return;
      if(Date.now()>until){this.stop(this.hits.size?"Nasłuch zakończony. Wybierz zdarzenie.":"Przez 60 s nie wykryto wejścia.");return;}
      try{
        const data=await p.api("inputs",{entry,...cursor});
        if(this.active!==session||!p.isConnected)return;
        if(!cursor.epoch)this.note.textContent="Nasłuch 60 s · "+net.title+". Naciśnij przycisk w instalacji.";
        cursor={epoch:data.epoch,cursor:data.cursor};
        for(const hit of data.events)this.add(session,hit);
        this.timer=setTimeout(poll,500);
      }catch(e){if(this.active===session)this.stop(e.message||"Nie udało się odczytać wejść.");}
    };
    await poll();
  }
  add(session,hit){
    const p=this.panel,{net}=p.selected(),m=net.modules.find(m=>m.id===hit.id);
    const trigger=triggers[hit.event];
    if(!m||!trigger||hit.channel<1||hit.channel>m.inputs)return;
    const key=[hit.id,hit.channel,hit.event].join("/");
    const entity=p.live.rows.find(e=>e.entry===session.entry&&e.module_id===m.id&&e.kind==="input"&&e.channel===hit.channel);
    const row=this.hits.get(key)||document.createElement("div");
    row.className="row inputrow";
    row.replaceChildren();
    const label=document.createElement("span");
    label.textContent=[new Date(hit.at*1000).toLocaleTimeString("pl-PL"),m.model+" ID "+m.id,"WE"+hit.channel,entity?.name,trigger[1]].filter(Boolean).join(" · ");
    row.append(label);
    if(m.editable){
      const button=document.createElement("button");
      button.textContent="Przejdź do wolnej reguły";
      button.disabled=p.busy;
      button.onclick=()=>this.open(session,hit,trigger);
      row.append(button);
    }else label.textContent+=" · Ten model nie obsługuje edytora reguł";
    this.hits.delete(key);this.hits.set(key,row);
    if(this.hits.size>24){
      const oldest=this.hits.keys().next().value;
      this.hits.get(oldest).remove();this.hits.delete(oldest);
    }
    this.list.append(row);
    this.note.textContent="Wybierz zdarzenie. Odczyt wolnej reguły nie zapisuje zmian.";
  }
  async open(session,hit,[mask,label]){
    const p=this.panel,{entry,net}=p.selected(),source=p.source;
    if(p.busy||entry!==session.entry||source!==session.source)return;
    this.stop("Sprawdzanie wolnych reguł…");
    const cloud=source==="cloud";
    const valid=()=>p.isConnected&&p.selected().entry===entry&&p.source===source&&
      (!cloud||(p.cloudReady()&&p.cloudProject.token===session.project));
    if(!valid()){this.clear();return;}
    if(p.dirty&&!confirm("Odrzucić niezapisany formularz po znalezieniu wolnej reguły?")){
      this.note.textContent="Zachowano bieżący formularz.";return;
    }
    p.busy=true;p.state();
    const module=hit.id;
    try{
      let number,result;
      if(cloud){
        const token=session.project;
        number=(await p.api("cloud_free",{entry,module,token})).rule;
        if(!valid())return;
        result=await p.cloudApi("rule_new",{entry,module,rule:number,token});
      }else{
        for(let rule=1;rule<=16;rule++){
          this.note.textContent="ID "+module+" · sprawdzam regułę "+rule+" z 16…";
          const read=await p.api("read_free",{entry,module,rule});
          if(!valid())return;
          if(read.occupied)continue;
          result=read;number=rule;break;
        }
      }
      if(!valid())return;
      if(!result)throw Error("Brak wolnej reguły na module ID "+module+". Zachowano formularz.");
      const draft=structuredClone(result.configuration);
      if(!Array.isArray(draft.events)||draft.events[hit.channel-1]!==0||
        !Number.isInteger(number)||number<1||number>16||!(cloud?result.edit_token:result.token)){
        throw Error("Nie potwierdzono pustej reguły. Powtórz odczyt.");
      }
      p.el("module").value=p.networks.indexOf(net)+":"+module;
      p.el("rule").value=String(number);
      p.selection();
      if(cloud){
        p.cloudEditToken=result.edit_token;p.cloudDraftName=result.name||"";
      }else p.hardwareSnapshot(result);
      draft.enabled=1;draft.events[hit.channel-1]=mask;
      p.draft=draft;p.dirty=true;p.form();
      p.notice("Szkic · ID "+module+" · reguła "+number+" · WE"+hit.channel+" · "+label+". Wybierz akcje. Niczego jeszcze nie zapisano.");
      p.el("status").scrollIntoView({block:"start"});
    }catch(e){if(valid())this.note.textContent=e.message||e.error?.message||"Nie udało się odczytać reguł. Zachowano formularz.";}
    finally{p.busy=false;p.state();}
  }
}
