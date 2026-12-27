// One view per HA connection, also shown next to a verified cloud preview.
// No cloud credential or upload key is ever needed to read the local status.
const monitorStates = {
  off: "Wyłączony", pilot: "Konfiguracja YAML", pending: "Do potwierdzenia",
  paused: "Wstrzymany", running: "Włączony", error: "Wymaga uwagi",
};
const monitorModes = {
  waiting: "Oczekiwanie na dane", down: "Brak łączności ze sterownikami",
  maintenance: "Tryb serwisowy", mismatch: "Sprawdź zgodność modułów z projektem",
};

class GryfMonitoring extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:"open"});
    this.request = 0;
  }
  q(selector) { return this.shadowRoot.querySelector(selector); }
  connectedCallback() {
    this.shadowRoot.innerHTML = `<style>
      :host{display:block;min-width:0;margin:16px 0 8px;line-height:1.45;overflow-wrap:anywhere}
      *{box-sizing:border-box}[hidden]{display:none!important}
      section{padding:16px;border:1px solid var(--divider-color,#d7d4e3);border-radius:12px;background:var(--card-background-color,#fff)}
      .row{display:flex;align-items:center;gap:8px 12px;flex-wrap:wrap}
      h4{margin:0;font-size:17px}p{margin:8px 0 0}.hint,.time{color:var(--secondary-text-color,#5c5b69)}
      .badge{font-size:14px;font-weight:600;display:flex;align-items:center;gap:6px}
      .badge:before{content:"";width:8px;height:8px;flex:none;border-radius:50%;background:currentColor}
      .badge[data-state=running]{color:var(--success-color,#167042)}
      .badge[data-state=pending],.badge[data-state=paused]{color:var(--warning-color,#975300)}
      .badge[data-state=error],.problem{color:var(--error-color,#b92e36)}
      .actions{margin-top:12px}button,input{color:inherit;background:inherit;font:inherit;border:1px solid var(--divider-color,#c7c5cf);border-radius:8px;min-height:44px;padding:9px 14px;max-width:100%}
      button{cursor:pointer}button:disabled,input:disabled{opacity:.55;cursor:default}
      button:focus-visible,input:focus-visible{outline:2px solid var(--primary-color,#73439b);outline-offset:3px}
      .main-action{background:#73439b;color:white;border-color:#73439b;font-weight:600}
      .toggle,.refresh{font-size:14px;border:0;text-decoration:underline;text-underline-offset:3px;padding:5px}
      .refresh{margin-inline-start:auto}.manual{margin-top:12px}input{display:block;width:100%;margin-top:6px;font-size:16px}
      @media(max-width:500px){section{padding:12px}.main{width:100%}.refresh{margin-inline-start:0}}
    </style>
    <section aria-label="Monitoring GRYF360">
      <div class="row"><h4>GRYF360</h4><span class="badge" role="status">Sprawdzam…</span></div>
      <p class="target" hidden></p>
      <p class="hint" hidden></p>
      <p class="time" hidden></p>
      <div class="manual" id="manual" hidden>
        <label>Klucz GRYF360<input type="password" disabled autocomplete="off" autocapitalize="none" spellcheck="false" aria-describedby="hint-key"></label>
        <p id="hint-key" class="hint">Wklej 64 znaki z aplikacji GRYF360. Home Assistant sprawdzi, czy klucz pasuje do projektu.</p>
      </div>
      <div class="actions row">
        <button class="main" hidden>Włącz monitoring</button>
        <button class="update" hidden>Zaktualizuj listę modułów i wznów</button>
        <button class="toggle" aria-expanded="false" aria-controls="manual" hidden>Mam już klucz</button>
        <button class="refresh">Odśwież stan</button>
      </div>
      <p class="problem" role="alert" hidden></p>
    </section>`;
    this.q(".main").onclick = () => this.act();
    this.q(".update").onclick = () => this.act(true);
    this.q(".toggle").onclick = () => {
      this.problem("");
      this.manual(this.q(".manual").hidden);
      if (!this.q(".manual").hidden) this.q("input").focus();
    };
    this.q(".refresh").onclick = () => this.refresh();
    this.refresh();
  }
  disconnectedCallback() {
    this.request++;
    clearTimeout(this.timer);
    this.q("input").value = "";
    this.busy = false;
  }
  line(selector, text) {
    const node = this.q(selector);
    node.textContent = text || "";
    node.hidden = !text;
  }
  problem(text) { this.line(".problem",text); }
  manual(on) {
    this.q(".manual").hidden = !on;
    this.q("input").value = "";
    this.q("input").disabled = !on;
    this.q(".toggle").setAttribute("aria-expanded",String(on));
    this.q(".toggle").textContent = on ? "Wróć do automatycznego łączenia" : "Mam już klucz";
    this.q(".main").textContent = on ? "Połącz z kluczem" : "Włącz monitoring";
  }
  draw(data) {
    const {preview, title} = this.context;
    const {state, name, mode, count, last_sent, last_scan, message} = data;
    const ready = preview && preview.revision === preview.current_revision;
    const another = state === "pending" && ready && name && name !== preview.name;
    const setup = state === "off" || state === "pending";
    const running = state === "running" || (state === "error" && !!name);
    const canInput = ready && state === "off";
    if (!canInput || this.q(".manual").hidden) this.manual(false);
    this.q(".toggle").hidden = !canInput;
    this.q(".update").hidden = !(ready && state === "paused");
    this.state = data;
    const badge = this.q(".badge");
    badge.dataset.state = state;
    badge.textContent = monitorStates[state];
    let target = name ? `Monitorowany projekt · ${name}` : "";
    let hint = "";
    if (setup) {
      if (!preview) {
        hint = "Wybierz projekt w chmurze GRYFSMART i otwórz jego podgląd.";
      } else if (!ready) {
        hint = "Aby włączyć monitoring, otwórz najnowszą wersję projektu.";
      } else {
        target = `${title} → ${preview.name} · liczba modułów ${preview.modules.length}`;
        if (another) hint = `Możesz włączyć monitoring dla wybranego projektu. Aby wznowić poprzednią próbę, otwórz projekt „${name}”.`;
        else if (state === "pending") hint = message ? "" : "Ponów połączenie z tym samym projektem, aby potwierdzić rejestrację.";
        else hint = "Home Assistant prześle do GRYF360 stan łączności, identyfikatory, modele, wersje i liczniki restartów. Klucz zapisze się automatycznie w HA.";
      }
    } else if (running) {
      hint = message ? "" : monitorModes[mode] || (!last_sent ? "Czekam na potwierdzenie pierwszego raportu." : "");
      if (count) target += ` · liczba modułów ${count}`;
    } else if (state === "pilot" && !message) {
      hint = "Dotychczasowy monitoring pozostaje bez zmian. Drugi nadawca jest zablokowany.";
    } else if (state === "paused") {
      hint = "Raporty z tej instalacji są wstrzymane. Możesz wznowić je bez wpisywania klucza.";
      if (ready) hint += " Jeśli zmieniły się moduły, zaktualizuj ich listę z tego samego projektu.";
    }
    this.line(".target",target);
    this.line(".hint", [!another && message,hint].filter(Boolean).join(" "));
    const stamp = t => new Date(t*1000).toLocaleString("pl-PL");
    this.line(".time", [last_sent && "Potwierdzony raport · "+stamp(last_sent),
      last_scan && "Pełny skan · "+stamp(last_scan)].filter(Boolean).join("  /  "));
    const main = this.q(".main");
    main.hidden = !(running || state === "paused" || (setup && (!preview || ready)));
    if (setup && !preview) main.textContent = "Wybierz projekt w chmurze";
    else if (running) main.textContent = "Wstrzymaj monitoring";
    else if (state === "paused") main.textContent = "Wznów monitoring";
    else if (state === "pending") main.textContent = another ? "Włącz monitoring" : "Ponów połączenie";
    main.classList.toggle("main-action", !running);
  }
  act(update = false) {
    if (this.busy || !this.state || this.q(".main").hidden) return;
    const {owner, entry, preview, title} = this.context;
    const {state,name} = this.state;
    if (update && (state !== "paused" || this.q(".update").hidden)) return;
    if (state === "off" || state === "pending" || update) {
      if (!preview) {
        if (!owner.shadowRoot.querySelector("gryfsmart-names-editor").openMonitoring(entry))
          this.problem("Nie udało się wybrać tej instalacji. Odśwież listę instalacji i spróbuj ponownie.");
        return;
      }
      if (preview !== owner.preview || entry !== owner.entry || !owner.signedIn || owner.busy ||
          preview.revision !== preview.current_revision) return;
      const payload = {token:preview.token};
      if (!this.q(".manual").hidden) {
        const input = this.q("input");
        payload.key = input.value.trim().toLowerCase();
        input.value = "";
        if (!/^[0-9a-f]{64}$/.test(payload.key)) {
          this.problem("Wklej cały klucz GRYF360. Powinien zawierać 64 cyfry lub litery od a do f.");
          input.focus();
          return;
        }
      }
      const question = update
        ? `Zastąpić listę monitorowanych modułów w instalacji „${title}” listą z projektu „${preview.name}” (wersja ${preview.revision}, liczba modułów ${preview.modules.length}) i wznowić raporty?\n\nHome Assistant sprawdzi projekt i użyje zapisanego klucza.`
        : `Włączyć monitoring GRYF360 dla projektu „${preview.name}”?\n\nInstalacja HA · ${title}\nLiczba modułów · ${preview.modules.length}\n\nHome Assistant zapisze klucz i będzie wysyłać raporty także po wylogowaniu z chmury.`;
      if (confirm(question))
        void this.call("enable",payload);
    } else {
      const pause = state !== "paused";
      const note = pause ? "Historia i klucz pozostaną zapisane. GRYF360 może zgłosić przerwę w raportach."
                         : "Home Assistant znów będzie wysyłać raporty do GRYF360.";
      if (confirm(`${pause ? "Wstrzymać" : "Wznowić"} monitoring GRYF360 projektu „${name}” w instalacji „${title}”?\n\n${note}`))
        void this.call(pause ? "pause" : "resume");
    }
  }
  refresh() {
    if (!this.busy && this.isConnected) void this.call("status");
  }
  async call(action, payload = {}, previousError = "") {
    const {entry,owner} = this.context;
    const change = action !== "status";
    const request = ++this.request;
    clearTimeout(this.timer);
    this.problem(previousError);
    if (change) {
      this.busy = true;
      for (const node of this.shadowRoot.querySelectorAll("input,button")) node.disabled = true;
      this.q(".badge").textContent = "Łączenie…";
    }
    let timeout, retryMessage;
    try {
      const data = await Promise.race([
        owner._hass.callWS({type:"gryfsmart/monitoring",action,entry,...payload}),
        new Promise((_,reject) => {timeout = setTimeout(()=>reject(new Error("Brak potwierdzenia. Odśwież stan przed ponowną próbą.")),45000);}),
      ]);
      if (this.request !== request) return;
      if (!Object.hasOwn(monitorStates,data?.state)) throw new Error("Nie udało się odczytać stanu GRYF360.");
      this.draw(data);
    } catch (error) {
      if (this.request !== request) return;
      const message = error?.message || error?.error?.message;
      const problem = typeof message === "string" && !/[a-f0-9]{64}/i.test(message) ? message : "Nie udało się potwierdzić operacji GRYF360. Odśwież stan.";
      this.problem(problem);
      if (change) retryMessage = problem;
      this.q(".badge").textContent = "Brak potwierdzenia";
      this.q(".badge").dataset.state = "error";
    } finally {
      clearTimeout(timeout);
      if (change) owner.shadowRoot.dispatchEvent(new CustomEvent("monitoring-changed",{detail:{entry},bubbles:true,composed:true}));
      if (this.request === request) {
        this.busy = false;
        for (const node of this.shadowRoot.querySelectorAll("button")) node.disabled = false;
        this.q("input").disabled = this.q(".manual").hidden;
        if (retryMessage) {
          // A lost response can leave the connection pending. Never automatically repeat a write.
          void this.call("status",{},retryMessage);
        } else if (this.state?.name && ["running","error"].includes(this.state.state)) {
          this.timer = setTimeout(()=>this.refresh(),this.state.last_sent || this.state.state==="error" ? 30000 : 5000);
        }
      }
    }
  }
}
if (!customElements.get("gryfsmart-monitoring")) customElements.define("gryfsmart-monitoring",GryfMonitoring);
