// Live controls never edit the rule draft or write EEPROM.
export class RuleLive {
  constructor(panel){this.panel=panel;this.nodes=[];this.rows=[];this.pending=false;}
  add(parent,module,domain,channel){
    const box=document.createElement('div');box.className='rule-live';box.setAttribute('aria-label','Sterowanie online');
    const label=document.createElement("small"),state=document.createElement("span");box.append(label,state);
    const r={box,label,state,module,domain,channel,buttons:[]};
    const button=(text,service)=>{const b=document.createElement('button');b.type='button';b.textContent=text;b.onclick=()=>this.control(r,service);r.buttons.push(b);box.append(b);};
    if(domain==='switch')button('Przełącz','toggle');
    if(domain==='cover'){button('↑ Open','open_cover');button('■ Stop','stop_cover');button('↓ Close','close_cover');}
    if(domain==='number'||domain==='light'){
      const slider=document.createElement('input');slider.type='range';slider.min=0;slider.max=100;slider.step=1;slider.setAttribute('aria-label','Poziom PWM online');
      slider.oninput=()=>{r.dragging=true;state.textContent=slider.value+'%';};
      slider.onchange=()=>{r.dragging=false;const value=Number(slider.value);
        if(domain==='light')this.control(r,value?'turn_on':'turn_off',value?{brightness_pct:value}:{});
        else this.control(r,'set_value',{value});};
      slider.onblur=()=>{r.dragging=false;this.update();};r.slider=slider;box.append(slider);
    }
    parent.append(box);this.nodes.push(r);this.update();
  }
  entity(r){
    const p=this.panel,{net,entry}=p.selected(),id=r.module();
    const target=net?.modules.find(m=>m.id===id);
    if(net&&(!target||target.health?.mismatch))return;
    if(p.source==="cloud"&&(!p.cloudLive||!p.cloudReady()||!p.cloudEditToken||
      !p.cloudProject.modules?.some(m=>m.id===id&&m.model===target?.model)))return;
    return this.rows.find(e=>e.entry===entry&&e.module_id===id&&(!e.model||e.model===target?.model)&&(e.entity_id.startsWith(r.domain+'.')||r.domain==='switch'&&e.entity_id.startsWith('light.'))&&e.channel===r.channel()&&e.kind!=="flag"&&(r.domain!=="light"||e.kind==="led")&&(r.domain!=="switch"||e.kind!=="led"&&e.kind!=="rgbw"&&e.kind!=="cct"));}
  update(){
    if(!this.panel.el('module'))return;
    for(const r of this.nodes){
      const entity=this.entity(r),state=entity&&this.panel._hass.states[entity.entity_id];
      r.label.textContent=["ID "+r.module(),r.domain==="cover"?"Roleta "+r.channel():r.domain==="number"?"PWM":r.domain==="light"?"LED "+r.channel():"WY"+r.channel(),entity?.name].filter(Boolean).join(" · ");
      const available=!!state&&!['unknown','unavailable'].includes(state.state)&&this.panel._hass.connected!==false;
      const active=state?.state==='on';r.state.className=available?(active?'live-on':'live-off'):'live-unknown';
      const percent=r.domain==="light"?(state?.attributes?.percent??Math.round((state?.attributes?.brightness||0)*100/255)):state?.state;
      if(!r.dragging)r.state.textContent=!available?'Offline / brak odczytu':r.domain==='switch'?(active?'Włączone':'Wyłączone'):r.slider?percent+'%':({open:'Otwarte',closed:'Zamknięte',opening:'Otwieranie',closing:'Zamykanie'}[state.state]||state.state);
      for(const b of r.buttons)b.disabled=!available||this.panel.busy||this.pending;
      if(r.domain==="switch"){r.buttons[0].title="Przełącz fizyczne wyjście · "+r.label.textContent;r.buttons[0].textContent=r.state.textContent;r.buttons[0].className=r.state.className;r.state.hidden=true;}
      if(r.slider){r.slider.disabled=!available||this.panel.busy||this.pending;if(!r.dragging)r.slider.value=available?percent:0;}
    }
  }
  async control(r,service,data={}){
    if(this.panel.busy||this.pending||!this.nodes.includes(r))return;
    const entity=this.entity(r),state=entity&&this.panel._hass.states[entity.entity_id];
    if(!state||['unknown','unavailable'].includes(state.state)||this.panel._hass.connected===false)return;
    if(r.domain==='number'&&(!Number.isFinite(data.value)||data.value<0||data.value>100))return;
    this.pending=true;this.update();let timer;
    try{
      await Promise.race([this.panel._hass.callService(entity.entity_id.split('.')[0],service,{entity_id:entity.entity_id,...data}),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('Brak potwierdzenia sterowania. Sprawdź stan przed ponowną próbą.')),15000);})]);
      this.panel.notice(`Sterowanie online: ${entity.name}. Reguła nie została zmieniona; stan aktualizuje raport modułu.`);
    }catch(e){this.panel.notice(e.message||String(e),true);}
    finally{clearTimeout(timer);this.pending=false;this.update();}
  }
}
