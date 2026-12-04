class GryfFirmwarePanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode: "open"});
    this.modules = new Map();
    this.status = {};
    this.working = false;
  }

  set hass(value) {
    this._hass = value;
    if (this.isConnected && !this.started) this.start();
  }

  connectedCallback() {
    if (this._hass && !this.started) this.start();
  }

  disconnectedCallback() {
    clearInterval(this.timer);
    this.started = false;
  }

  el(id) { return this.shadowRoot.getElementById(id); }
  selected() { return this.modules.get(this.el("module").value); }

  async api(action, extra = {}) {
    return this._hass.callWS({type: "gryfsmart/firmware", action, entry: this.selected().entry, ...extra});
  }

  async start() {
    this.started = true;
    this.token = null;
    this.modules.clear();
    this.shadowRoot.innerHTML = `
      <style>
        :host{display:block;color:var(--primary-text-color,#202027);font:15px system-ui}
        *{box-sizing:border-box}section{background:var(--card-background-color,white);border:1px solid var(--divider-color,#ddd);border-radius:14px;padding:22px;margin-bottom:18px}
        h2{font-size:19px;margin-top:0}p{line-height:1.6}a{color:var(--primary-color,#73439b)}
        label{display:flex;flex-direction:column;gap:6px}select,button{font:inherit;min-height:42px;border:1px solid var(--divider-color,#ccc);border-radius:7px;padding:8px;background:var(--card-background-color,white);color:inherit}
        .row{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}button{cursor:pointer}button.primary{background:#73439b;color:white;border-color:#73439b}button:disabled,select:disabled{opacity:.5;cursor:default}
        .hint{color:var(--secondary-text-color,#60616c)}.notice{background:#ebe5f4;border-radius:10px;padding:14px;white-space:pre-wrap;overflow-wrap:anywhere}.error{background:#ffe4e6;color:#8a2030}
        progress{width:100%;height:22px;accent-color:#73439b}#preview{white-space:pre-wrap;overflow-wrap:anywhere}[hidden]{display:none!important}
        @media(max-width:500px){section{padding:16px}.row button{width:100%}}
      </style>
      <section aria-label="Aktualizacja Flash">
        <h2>Aktualizacja Flash modułów</h2>
        <p class="hint">Pobieranie z <a href="https://github.com/GRYF-SMART/gryfsmart-firmware/releases/latest" target="_blank" rel="noopener">publicznego wydania firmware GRYFSMART</a>. HA sprawdza model, MCU, zegar, SHA-256 i obszar aplikacji w HEX.</p>
        <label>Moduł do aktualizacji<select id="module" aria-label="Moduł do aktualizacji Flash"></select></label>
        <div class="row"><button id="check">Sprawdź i pobierz firmware</button><button id="flash" class="primary" disabled>Aktualizuj Flash</button></div>
        <p id="preview" class="hint"></p>
        <p class="hint">Obsługiwane są R0806T, R0808, S0804 i modele OLD z właściwym bootloaderem CHAIN1. Zapis wyłącza wyjścia modułu. Zapewnij ciągłe zasilanie i połączenie. Pierwsza instalacja bootloadera AVR wymaga ISP/USBasp.</p>
        <p id="recovery" class="notice" hidden></p>
        <progress id="progress" max="100" value="0" aria-label="Postęp aktualizacji Flash" hidden></progress>
        <p id="status" class="notice" role="status" aria-live="polite">Ładowanie modułów…</p>
      </section>`;
    this.el("module").onchange = () => { this.token = null; this.el("preview").textContent = ""; this.poll(); };
    this.el("check").onclick = () => this.check();
    this.el("flash").onclick = () => this.flash();
    try {
      const networks = await this._hass.callWS({type: "gryfsmart/config", action: "modules"});
      for (const network of networks) {
        for (const module of network.modules) {
          const key = `${network.entry}:${module.id}`;
          this.modules.set(key, {...module, entry: network.entry});
          const option = document.createElement("option");
          option.value = key;
          option.textContent = `${network.title} · ${module.model} ID ${module.id} · FW ${module.firmware}`;
          this.el("module").append(option);
        }
      }
      await this.poll();
      this.timer = setInterval(() => this.poll(), 2000);
    } catch (error) { this.notice(error.message || String(error), true); }
  }

  notice(message, error = false) {
    this.el("status").textContent = message;
    this.el("status").className = "notice" + (error ? " error" : "");
  }

  render() {
    const supported = ["R0806T", "R0808", "S0804", "R0806T-OLD", "S0804-OLD"].includes(this.selected()?.model);
    const busy = this.working || this.status.busy;
    this.el("module").disabled = !!busy;
    this.el("check").disabled = !supported || !!busy;
    this.el("flash").disabled = !supported || !!busy || !this.token;
    this.el("progress").hidden = !["running", "done"].includes(this.status.state);
    this.el("progress").value = this.status.progress || 0;
    if (this.status.module && ["running", "done", "error"].includes(this.status.state)) {
      this.el("preview").textContent = `${this.status.model} ID ${this.status.module} · FW ${this.status.current} → ${this.status.latest}`;
    }
    const pending = this.status.pending;
    this.el("recovery").hidden = !pending;
    if (pending) {
      const [, model, id] = pending.split(",");
      this.el("recovery").textContent = `Aktualizacja ${model} ID ${id} wymaga dokończenia. Po przerwaniu lub restarcie HA wybierz ten sam moduł, sprawdź firmware i ponów zapis. Sterowanie pozostaje zablokowane do weryfikacji Flash i startu aplikacji.`;
    }
    if (!supported && !this.status.busy) this.notice("Firmware tego modelu aktualizuj dotychczasową metodą w GRYFEXPERT lub programatorze.");
    else this.notice(this.status.message || "Wybierz moduł i sprawdź firmware", this.status.state === "error");
  }

  async poll() {
    if (!this.selected() || this.polling || this.working) return;
    this.polling = true;
    try {
      this.status = await this.api("status");
      if (!this.status.prepared) this.token = null;
      this.render();
    } catch (error) { this.notice(error.message || String(error), true); }
    finally { this.polling = false; }
  }

  async check() {
    if (this.working || !this.selected()) return;
    this.working = true;
    this.token = null;
    this.render();
    this.el("preview").textContent = "";
    this.notice("Pobieranie i sprawdzanie firmware…");
    try {
      this.status = await this.api("check", {module: this.selected().id});
      this.token = this.status.token;
      this.el("preview").textContent = this.token
        ? `${this.status.model} ID ${this.status.module} · FW ${this.status.current} → ${this.status.latest}\nSHA-256 ${this.status.sha256}` : "";
    } catch (error) { this.status = {state: "error", message: error.message || String(error)}; }
    finally { this.working = false; this.render(); }
  }

  async flash() {
    if (this.working || !this.token) return;
    if (!confirm(`Wgrać firmware ${this.status.latest} do ${this.status.model} ID ${this.status.module}? Wyjścia modułu zostaną wyłączone. Zapewnij ciągłe zasilanie. Przerwany zapis wymaga ponowienia aktualizacji.`)) return;
    this.working = true;
    this.render();
    try {
      this.status = await this.api("start", {token: this.token, confirmed: true});
      this.token = null;
    } catch (error) { this.status = {state: "error", message: error.message || String(error)}; }
    finally { this.working = false; this.render(); }
  }
}

if (!customElements.get("gryfsmart-firmware")) customElements.define("gryfsmart-firmware", GryfFirmwarePanel);
