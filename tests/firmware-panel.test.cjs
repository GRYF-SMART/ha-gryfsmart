const {test} = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const {chromium} = require(process.env.GRYFSMART_PLAYWRIGHT || "playwright");

test("HA Flash panel verifies, confirms once and follows background progress", async () => {
  const browser = await chromium.launch({headless: true, executablePath: process.env.GRYFSMART_CHROME || undefined});
  try {
    const page = await browser.newPage({viewport: {width: 560, height: 1000}});
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.setContent('<style>body{margin:12px}</style><main></main>');
    await page.addScriptTag({path: path.join(__dirname, "../custom_components/gryfsmart/frontend/firmware-panel.js")});
    await page.evaluate(() => {
      window.calls = [];
      window.allowFlash = false;
      window.confirm = () => window.allowFlash;
      window.firmwareStatus = {state: "idle", progress: 0, message: "Wybierz moduł", busy: false, pending: "", prepared: false};
      window.panel = document.createElement("gryfsmart-firmware");
      document.querySelector("main").append(panel);
      panel.hass = {callWS: async message => {
        calls.push(message);
        if (message.type === "gryfsmart/config") return [{entry: "hub", title: "Dom", modules: [
          {id: 2, model: "R0806T", firmware: "37"}, {id: 1, model: "ETH0606T", firmware: "38"}
        ]}];
        if (message.action === "check") firmwareStatus = {state: "ready", progress: 0, model: "R0806T", module: 2,
          current: "37", latest: "38", sha256: "a".repeat(64), token: "verified-token", prepared: true, busy: false, message: "HEX zweryfikowany"};
        if (message.action === "start") firmwareStatus = {...firmwareStatus, state: "running", progress: 5,
          busy: true, prepared: false, pending: "0,R0806T,2", message: "Zapis i kontrola Flash"};
        return {...firmwareStatus};
      }};
    });
    const panel = page.locator("gryfsmart-firmware");
    await panel.locator("#module option").nth(1).waitFor({state: "attached"});
    assert.equal(await panel.locator("#flash").isDisabled(), true);
    await panel.locator("#check").click();
    await panel.locator("#preview").filter({hasText: "37 → 38"}).waitFor();
    await panel.locator("#flash").click();
    assert.equal(await page.evaluate(() => calls.filter(call => call.action === "start").length), 0);
    await page.evaluate(() => window.allowFlash = true);
    await panel.locator("#flash").click();
    await panel.locator("#status").filter({hasText: "Zapis i kontrola Flash"}).waitFor();
    assert.equal(await panel.locator("#module").isDisabled(), true);
    assert.equal(await panel.locator("#check").isDisabled(), true);
    const writes = await page.evaluate(() => calls.filter(call => call.action === "start"));
    assert.equal(writes.length, 1);
    assert.equal(writes[0].token, "verified-token");
    assert.equal(writes[0].confirmed, true);
    await page.evaluate(async () => {
      firmwareStatus = {...firmwareStatus, state: "done", progress: 100, busy: false, pending: "", prepared: false,
        message: "Flash zweryfikowany. Aplikacja uruchomiona"};
      await panel.poll();
    });
    assert.equal(await panel.locator("#progress").evaluate(element => element.value), 100);
    assert.equal(await panel.locator("#flash").isDisabled(), true);
    assert(await panel.evaluate(element => element.scrollWidth <= document.documentElement.clientWidth));
    await panel.locator("#module").selectOption("hub:1");
    await panel.locator("#status").filter({hasText: "Firmware tego modelu"}).waitFor();
    assert.equal(await panel.locator("#check").isDisabled(), true);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
});
