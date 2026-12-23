// Aura browser bridge: background (service worker on Chromium, event page on Firefox). One source for every browser:
// aura/browser_build.py makes dist/chromium and dist/firefox from these files.
// Native host <-> commands. No debugger, no eval of model code.
const B = (typeof browser !== "undefined" && browser.runtime) ? browser : chrome;  // browser.* / chrome.* shim
const HOST = "com.aura.browser";
let port = null;

function guess() {  // only a hint: the host reads the real name from the browser's process
  const u = navigator.userAgent;
  if (/Firefox\//.test(u)) return "firefox";
  if (/Edg\//.test(u)) return "edge";
  if (/OPR\//.test(u)) return "opera";
  if (/Vivaldi/.test(u)) return "vivaldi";
  return "chromium";
}

let since = 0;
function connect() {
  if (port) return;
  try {
<<<<<<< windows
    port = (globalThis.__auraConnect || (h => B.runtime.connectNative(h)))(HOST);  // __auraConnect: test builds only (browser_build --relay)
=======
    port = B.runtime.connectNative(HOST);
    since = Date.now();
>>>>>>> linux_1.5.0
  } catch (e) { port = null; return; }
  port.onMessage.addListener(onMsg);
  port.onDisconnect.addListener(() => { void B.runtime.lastError; port = null; st.aura = false; paint(); setTimeout(connect, Date.now() - since > 5000 ? 300 : 3000); });
  port.postMessage({ type: "hello", version: B.runtime.getManifest().version, browser: guess(), ua: navigator.userAgent.slice(0, 160) });
}
B.runtime.onStartup.addListener(connect);
B.runtime.onConnect.addListener(() => connect());  // «hilo» of content.js: the page that wakes this up if its process died
B.runtime.onInstalled.addListener(connect);
B.alarms.create("aura-keepalive", { periodInMinutes: 0.5 });
B.alarms.onAlarm.addListener(connect);
connect();

// state shown by the toolbar icon and its popup (no page access, nothing to click)
const st = { aura: false, browser: guess(), lastCmd: 0, lastName: "" };
const ICONS = off => Object.fromEntries([16, 32, 48, 128].map(n => [n, "icons/" + (off ? "off-" : "") + n + ".png"]));
function paint() {
  try {
    B.action.setIcon({ path: ICONS(!st.aura) });
    B.action.setTitle({ title: st.aura ? "Aura navegador: conectada a Aura" : "Aura navegador: Aura no está abierta" });
  } catch (e) { /* no action API */ }
}
B.runtime.onMessage.addListener((m, sender, send) => {
  if (m && m.auraEspera) { setTimeout(() => send(1), Math.min(m.auraEspera, 5000)); return true; }  // content.js sleep()
  if (m && m.auraStatus) { send({ ...st, now: Date.now() }); }
  else if (m && m.auraProbe) { send({ out: made >= m.t0 || dlAt >= m.t0 || (sender.tab && navAt[sender.tab.id] >= m.t0) }); }
  else if (m && m.auraOpen) {
<<<<<<< windows
    const op = sender && sender.tab ? { openerTabId: sender.tab.id, windowId: sender.tab.windowId, index: sender.tab.index + 1 } : {};
    B.tabs.create({ url: m.url, active: true, ...op }).then(t => send({ id: t.id }), e => send({ error: String(e) }));
=======
    crear({ url: m.url }).then(t => send({ id: t.id }), e => send({ error: String(e) }));
>>>>>>> linux_1.5.0
    return true;
  }
});
paint();

async function onMsg(m) {
  if (m && m.type === "status") { st.aura = !!m.aura; if (m.browser) st.browser = m.browser; paint(); return; }
  if (!m || m.id === undefined) return;
  st.lastCmd = Date.now(); st.lastName = String(m.cmd || "");
  let out;
  try { out = { id: m.id, ok: true, data: await run(m.cmd, m.args || {}) }; }
  catch (e) { out = { id: m.id, ok: false, error: String((e && e.message) || e) }; }
  try { port && port.postMessage(out); } catch (e) { /* disconnected */ }
}

const short = (s, n) => (s || "").length > n ? s.slice(0, n - 1) + "…" : (s || "");

async function targetTab(a) {
  if (a.tab !== undefined && a.tab !== null && a.tab !== "") return B.tabs.get(Number(a.tab));
  let t = await B.tabs.query({ active: true, lastFocusedWindow: true });
  if (!t.length) t = await B.tabs.query({ active: true });
  if (!t.length) throw new Error("no hay pestaña activa");
  return t[0];
}

// a plain phrase ("perros graciosos", "netflix") is a search in the browser's own default engine
const isSearch = u => { u = String(u || "").trim(); return !!u && !/^[a-z][a-z0-9+.-]*:/i.test(u) &&
  (/\s/.test(u) || !(/\./.test(u) || /^localhost(:\d+)?(\/|$)/i.test(u) || /^\d+\.\d+\.\d+\.\d+/.test(u))); };
async function searchTab(text) {
  try {
    if (B.search && B.search.query) {
      await B.search.query({ text, disposition: "NEW_TAB" });
      await sleep(200);
      const [t] = await B.tabs.query({ active: true, lastFocusedWindow: true });
      if (t) return t.id;
    } else if (B.search && B.search.search) {
      const t = await B.tabs.create({ active: true });
      await B.search.search({ query: text, tabId: t.id });
      return t.id;
    }
  } catch (e) { /* fall through */ }
  return (await B.tabs.create({ url: "https://duckduckgo.com/?q=" + encodeURIComponent(text), active: true })).id;
}
function okUrl(u) {
  u = String(u || "").trim();
  if (!u) throw new Error("falta la url");
  if (!/^[a-z][a-z0-9+.-]*:/i.test(u)) u = "https://" + u;
  if (!/^(https?:|about:blank$)/i.test(u)) throw new Error("solo http(s)");
  return u;
}

async function toPage(tab, msg) {
  const send = () => B.tabs.sendMessage(tab.id, msg, { frameId: 0 });
  try { return await send(); }
  catch (e) {
    if (/^(click|type|key|fill|upload)$/.test(msg.aura) && navAt[tab.id] >= (msg._t0 || Infinity)) throw e;  // the page navigated away mid-action: do not repeat it
    try { await B.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] }); }
    catch (e2) { throw new Error("esta página no permite leerla (interna o de la tienda)"); }
    return await send();
  }
}

// ---- vault (boveda.py). Runs inside every frame of the page (a card form often sits in a payment company's iframe),
// isolated world, bundled code only. op "probe": which fields are there (kinds only, never values). op "fill": write
// d.values, only if this frame is still d.host over https. Values are never returned, logged or kept.
function vaultPage(op, d) {
  const secure = location.protocol === "https:" || /^(localhost|127(\.\d+){3})$/.test(location.hostname);
  const vis = el => {
    const r = el.getBoundingClientRect();
    if (r.width < 8 || r.height < 8 || el.disabled || el.readOnly) return false;
    if (r.right + scrollX <= 0 || r.bottom + scrollY <= 0) return false;  // parked off the page: a trap, not a field
    if (el.checkVisibility) return el.checkVisibility({ opacityProperty: true, visibilityProperty: true, checkOpacity: true, checkVisibilityCSS: true });
    const s = getComputedStyle(el); return s.visibility !== "hidden" && s.display !== "none" && s.opacity !== "0";
  };
  const all = [];
  (function walk(root) {
    for (const el of root.querySelectorAll("*")) {
      if ((el.tagName === "INPUT" || el.tagName === "SELECT") && vis(el)) all.push(el);
      if (el.shadowRoot) walk(el.shadowRoot);
    }
  })(document);
  const TXT = /^(text|email|tel|password|number|month|)$/;
  const key = el => [el.name, el.id, el.getAttribute("placeholder"), el.getAttribute("aria-label"),
    ...[...(el.labels || [])].map(l => l.textContent)].join(" ").toLowerCase();
  const AC = { "cc-number": "numero", "cc-exp": "vencimiento", "cc-exp-month": "mes", "cc-exp-year": "anio", "cc-csc": "cvv",
    "cc-name": "titular", "username": "usuario", "current-password": "clave" };
  const out = [];
  for (const el of all) {
    const ty = (el.type || "").toLowerCase(), ac = (el.getAttribute("autocomplete") || "").toLowerCase().split(/\s+/), k = key(el);
    if (el.tagName === "INPUT" && !TXT.test(ty)) continue;
    let kind = ac.map(x => AC[x]).find(Boolean) || "";
    if (!kind && ac.includes("one-time-code")) continue;
    if (!kind && /cvv|cvc|csc\b|security.?code|verification.?value|c[oó]digo.{0,4}seguridad/.test(k)) kind = "cvv";
    if (!kind && /card.?num|cc.?num|n[uú]mero.{0,8}tarjeta/.test(k)) kind = "numero";
    if (!kind && ty === "password") kind = "clave";  // a new-password one too: two of them = a sign-up page
    out.push({ el, kind, k, ty });
  }
  if (out.some(f => f.kind === "numero")) for (const f of out) if (!f.kind) {  // only beside a card number
    if (/(mm|month|mes) ?[\/\-] ?(aa|yy|a[nñ]o|year)/.test(f.k)) f.kind = "vencimiento";  // «MM / AA» in one box
    else if (/(exp|venc|card|cc).{0,12}(month|mes\b|mm\b)/.test(f.k)) f.kind = "mes";
    else if (/(exp|venc|card|cc).{0,12}(year|a[nñ]o|yy|aa)/.test(f.k) && !/mm/.test(f.k)) f.kind = "anio";
    else if (/exp|venc|mm ?\/ ?(aa|yy)/.test(f.k)) f.kind = "vencimiento";
    else if (/(card|tarjeta|cc).{0,12}(name|nombre|holder)|titular|(name|nombre).{0,12}(card|tarjeta)/.test(f.k)) f.kind = "titular";
  }
  if (!out.some(f => f.kind === "usuario")) {
    const pi = out.findIndex(f => f.kind === "clave");
    const cand = f => !f.kind && f.el.tagName === "INPUT" && /^(text|email|tel|)$/.test(f.ty);
    let u = null;
    if (pi >= 0) u = out.slice(0, pi).reverse().find(f => cand(f) && f.el.form === out[pi].el.form);
    else {  // the first step of a two-step login: only the mail/user box
      const c = out.filter(f => cand(f) && (f.ty === "email" || /user|usuario|e-?mail|correo|login|identifier/.test(f.k)));
      if (c.length === 1) u = c[0];
    }
    if (u) u.kind = "usuario";
  }
  const fields = out.filter(f => f.kind);
  if (op === "probe") return { host: location.hostname, secure, kinds: fields.map(f => f.kind) };

  if (location.hostname !== d.host || !secure) return { error: "la página cambió" };
  const dig = s => String(s).replace(/\D/g, "");
  const nativeSet = (el, v) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, v);
    el.dispatchEvent(new InputEvent("input", { bubbles: true, composed: true, data: v, inputType: "insertText" }));
  };
  const done = [], bad = [];
  for (const f of fields) {
    let v = d.values[f.kind];
    if (!v || done.includes(f.kind)) continue;
    const el = f.el, card = /^(numero|vencimiento|mes|anio|cvv)$/.test(f.kind);
    if (el.tagName === "SELECT") {  // month / year lists: the option whose digits say it
      const n = Number(v), yr = f.kind === "anio";
      const o = [...el.options].find(o => [o.value, o.text].some(t => { const x = dig(t); return x && (yr ? Number(x) % 100 === n && (x.length === 2 || x.length === 4) : Number(x) === n); }));
      if (o) { el.value = o.value; el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true })); }
      (o ? done : bad).push(f.kind); continue;
    }
    const four = /yyyy|aaaa/.test(f.k) || el.maxLength === 7;
    if (f.kind === "vencimiento") v = el.type === "month" ? "20" + v.slice(3) + "-" + v.slice(0, 2) : four ? v.slice(0, 3) + "20" + v.slice(3) : v;
    if (f.kind === "anio" && (four || el.maxLength === 4)) v = "20" + v;
    const good = () => el.type === "month" ? el.value === v : card ? dig(el.value) === dig(v) : el.value === v;
    try { el.scrollIntoView({ block: "center", behavior: "instant" }); el.focus(); el.select && el.select(); } catch (e) { /* month... */ }
    try { if (el.type !== "month" && document.activeElement) document.execCommand("insertText", false, v); } catch (e) { /* below */ }
    if (!good()) nativeSet(el, v);
    el.dispatchEvent(new Event("change", { bubbles: true }));
    if (good()) done.push(f.kind);
    else { nativeSet(el, ""); bad.push(f.kind); }  // half a value is worse than none
  }
  return { done, bad };
}
const hostOf = u => { try { return new URL(u).hostname; } catch (e) { return ""; } };
// fill_probe {tab?} -> {tab, host, secure, frames: [{id, host, secure, kinds}]} (frames without fields dropped)
async function fillProbe(a) {
  const t = await targetTab(a);
  if (t.status === "loading") await ready(t.id, Date.now(), true, 5000);
  let rs;
  try { rs = await B.scripting.executeScript({ target: { tabId: t.id, allFrames: true }, func: vaultPage, args: ["probe", null] }); }
  catch (e) { throw new Error("esta página no permite escribir en ella (interna o de la tienda)"); }
  const fr = rs.filter(r => r.result).map(r => ({ id: r.frameId, ...r.result }));
  const top = fr.find(f => f.id === 0) || {};
  return { tab: t.id, host: top.host || "", secure: !!top.secure, frames: fr.filter(f => f.kinds.length) };
}
// fill {tab, top, frames: [{id, host, values: {kind: value}}]} -> {done: [kinds], bad: [kinds]}; never echoes a value
async function vaultFill(a) {
  const t = await B.tabs.get(Number(a.tab));
  if (hostOf(t.url) !== a.top) throw new Error("la pestaña cambió de sitio: no escribí nada");
  const done = [], bad = [];
  for (const f of a.frames || []) {
    let r;
    try { [r] = await B.scripting.executeScript({ target: { tabId: t.id, frameIds: [Number(f.id)] }, func: vaultPage, args: ["fill", { host: f.host, values: f.values || {} }] }); }
    catch (e) { throw new Error("el formulario ya no está en la página"); }
    if (!r || !r.result || r.result.error) throw new Error((r && r.result && r.result.error) || "la página no respondió");
    done.push(...r.result.done); bad.push(...r.result.bad);
  }
  return { done, bad };
}

<<<<<<< windows
=======
// ---- the sound of a tab: every <video>/<audio> of every page inside it (iframes of other sites too), and the tab's own
// mute. Nothing here activates the tab or its window. mediaPage runs inside each frame: "ver" lists what there is (their
// places are kept for the next call), the rest acts on the places asked and tells how they really are a moment later.
async function mediaPage(op, a) {
  const G = globalThis.__auraMedia || (globalThis.__auraMedia = { els: [], paused: [] });
  if (op === "ver") {
    G.els = [];
    const shadow = el => { try { return el.shadowRoot || el.openOrClosedShadowRoot || (el.localName.includes("-") && globalThis.chrome && chrome.dom && chrome.dom.openOrClosedShadowRoot(el)) || null; } catch (e) { return null; } };
    (function walk(root) {
      for (const el of root.querySelectorAll("*")) { if (el instanceof HTMLMediaElement) G.els.push(el); else { const s = shadow(el); if (s) walk(s); } }
    })(document);
  }
  const is = op === "ver" ? G.els.map((_, i) => i) : a.is, err = {};
  for (const i of op === "ver" ? [] : is) {
    const m = G.els[i];
    if (op === "pause") { m.pause(); G.paused.push(m); }
    else if (op === "play") {
      try { await Promise.race([m.play(), new Promise((_, no) => setTimeout(() => no({ name: "espera" }), 1500))]); G.paused = G.paused.filter(x => x !== m); }
      catch (e) { err[i] = e.name || String(e); }
    } else if (op === "seek") m.currentTime = Math.max(0, isFinite(m.duration) ? Math.min(a.t, m.duration) : a.t);
    else if (op === "volumen") { m.volume = Math.min(1, Math.max(0, a.rel ? m.volume + a.v : a.v)); if (m.volume > 0) m.muted = false; }
    else if (op === "consonido") { m.muted = false; if (!m.volume) m.volume = 0.5; }
  }
  return is.map(i => {
    const m = G.els[i], r = m.getBoundingClientRect(), n = m.webkitAudioDecodedByteCount;
    return { i, k: m.tagName === "AUDIO" ? "audio" : "vídeo", play: !m.paused && !m.ended, ended: m.ended, muted: m.muted, vol: m.volume, wait: m.readyState < 3,
      mute0: m.mozHasAudio === false || (n === 0 && m.currentTime > 1),  // a video without a sound track
      t: m.currentTime, d: isFinite(m.duration) ? m.duration : -1, area: r.width * r.height, w: m.videoWidth || 0, h: m.videoHeight || 0,
      ours: G.paused.includes(m), src: m.currentSrc || m.src || "", drm: !!m.mediaKeys, url: location.href, fs: !!document.fullscreenElement, err: err[i] };
  });
}
async function mediaRun(id, op, a, f) {
  const target = f === undefined ? { tabId: id, allFrames: true } : { tabId: id, frameIds: [f] };
  let rs;
  try { rs = await Promise.race([B.scripting.executeScript({ target, func: mediaPage, args: [op, a || {}], injectImmediately: true }), sleep(2400).then(() => null)]); }
  catch (e) { throw new Error("esta página no permite leerla (interna o de la tienda)"); }
  if (!rs) throw new Error("la página no respondió");
  return rs.flatMap(r => (r.result || []).map(x => ({ ...x, f: r.frameId })));
}
const heard = m => m.play && !m.muted && m.vol > 0 && !m.mute0;
const best = rows => rows.slice().sort((x, y) => (heard(y) - heard(x)) || (y.ours - x.ours) || (y.area - x.area) || (y.play - x.play) || (y.t - x.t));
const mclock = s => { if (!(s >= 0)) return "?"; s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(x).padStart(2, "0"); };
const tabMuted = t => !!(t.mutedInfo && t.mutedInfo.muted);
const mline = (m, t) => m.k + ": " + (m.ended ? "terminado" : !m.play ? "en pausa" : m.wait ? "cargando" : heard(m) && !tabMuted(t) ? "sonando" : "reproduciendo sin sonido") +
  " " + mclock(m.t) + "/" + mclock(m.d) + (m.muted ? " · silenciado" : " · volumen " + Math.round(m.vol * 100) + "%") + (m.fs ? " · pantalla completa" : "");
const hushed = new Set();  // tabs silenced because their player could not be paused: «play» gives them their sound back
async function tabMute(id, on) {
  await B.tabs.update(id, { muted: on });
  for (let i = 0; i < 20; i++) { if (tabMuted(await B.tabs.get(id)) === on) { if (!on) hushed.delete(id); return; } await sleep(25); }
  throw new Error("el navegador no " + (on ? "silenció" : "quitó el silencio de") + " la pestaña");
}
async function media(a) {
  const t = await targetTab(a), id = t.id, val = String(a.valor === undefined || a.valor === null ? "" : a.valor).trim();
  let op = String(a.op || "estado").toLowerCase(); op = { pausa: "pause", ir: "seek" }[op] || op;
  if (op === "pantalla_completa" || op === "armar") { const r = await toPage(t, { aura: "media", ...a }); if (r && r.error) throw new Error(r.error); r.tab = id; return r; }
  if (!/^(estado|play|pause|seek|volumen|silencio)$/.test(op)) throw new Error("media op: estado|play|pause|seek|volumen|silencio|pantalla_completa");
  let rows = await mediaRun(id, "ver"), note = "", show = null;
  // a player page builds its <video> after it loads (Netflix: ~2-4 s after /watch): wait, do not say «no hay»
  for (let i = 0; !rows.length && i < 20 && op !== "silencio" && !t.audible; i++) { await sleep(250); rows = await mediaRun(id, "ver"); }
  if (!rows.length && !t.audible && op !== "silencio") throw new Error("no hay video ni audio en esta pagina (esperé 5 s)");
  rows = best(rows);
  const act = async (which, o, args) => {  // each in its own frame; -> how they are now
    return (await Promise.all([...new Set(which.map(m => m.f))].map(async f => {
      const is = which.filter(m => m.f === f).map(m => m.i), r = await mediaRun(id, o, { ...args, is }, f);
      await sleep(150);  // a player may undo it at once: tell what is left. Waited here: a tab in the background has its clocks at one tick per second
      return (await mediaRun(id, "como", { is }, f)).map(x => ({ ...x, err: (r.find(y => y.i === x.i) || {}).err }));
    }))).flat();
  };
  if (op === "pause") {
    const audible = t.audible && Date.now() - (pausedAt.get(id) || 0) > 3000;  // Chromium says «audible» two seconds after the last sound
    const on = rows.filter(heard), go = on.length ? on : audible ? [] : rows.filter(m => m.play).slice(0, 1);
    if (go.length) { show = await act(go, "pause"); note = "en pausa" + (go.length > 1 ? " (" + go.length + ")" : ""); if (!show.some(m => m.play)) pausedAt.set(id, Date.now()); }
    if (show ? show.some(m => m.play) : audible && !tabMuted(t)) {  // sound made by script, or a player that starts again by itself
      await tabMute(id, true); hushed.add(id); show = show || [];
      note = "no se dejó pausar: silencié esa pestaña";
    } else if (!show) note = tabMuted(t) && audible ? "ya estaba silenciada" : "ya estaba en pausa";
  } else if (op === "play") {
    const was = hushed.has(id) && tabMuted(t), ours = rows.filter(m => m.ours && !m.play);
    if (was) { await tabMute(id, false); note = "le devolví el sonido"; }
    if (!rows.length) note = note || "ya estaba sonando";
    else if (rows.some(heard) || (!ours.length && rows[0].play)) note = note || (rows.some(heard) && !tabMuted(t) ? "ya estaba sonando" : "ya estaba en marcha, sin sonido");
    else {
      show = await act(ours.length ? ours : [rows[0]], "play"); note = "reproduciendo";
      if (!show.some(m => m.play)) {
        const why = show[0].err || "", r = show[0].f === 0 && why !== "espera" ? await toPage(t, { aura: "media", op: "play" }).catch(e => ({ error: String(e) })) : { error: why };
        if (r.error) throw new Error(why === "espera" ? "el navegador no lo arranca hasta que se vea esa pestaña" : "el navegador bloqueó la reproducción (" + (why || r.error) + "): pide un clic real en la página");
        note = "reproduciendo (con su boton)"; show = null;
      }
    }
  } else if (op === "seek") {
    const m = rows[0]; if (!m) throw new Error("suena sin reproductor en la página: no se puede saltar");
    const s = /^[+-]/.test(val) ? m.t + Number(val) : val.includes(":") ? val.split(":").reduce((x, y) => x * 60 + Number(y), 0) : val === "" ? NaN : Number(val);
    if (!isFinite(s)) throw new Error("seek necesita valor: segundos, +10, -10 o m:ss");
    show = await act([m], "seek", { t: s }); note = "salté a " + mclock(show[0].t);
  } else if (op === "volumen") {
    const v = Number(val.replace("%", "")), rel = /^[+-]/.test(val);
    if (val === "" || !(Math.abs(v) <= 100)) throw new Error("volumen: 0 a 100, +10 o -10");
    if (!rows.length) throw new Error("sin reproductor en la página");
    const on = rows.filter(heard), pl = rows.filter(m => m.play);
    show = await act(on.length ? on : pl.length ? pl : [rows[0]], "volumen", { v: v / 100, rel }); note = "volumen " + Math.round(show[0].vol * 100) + "%";
    if (!rel && Math.abs(show[0].vol * 100 - v) > 2) note = "la página no aceptó ese volumen: sigue en " + Math.round(show[0].vol * 100) + "%";
  } else if (op === "silencio") {
    if (/^(no|false|0|quitar)$/i.test(val)) {
      if (tabMuted(t)) await tabMute(id, false);
      const off = rows.filter(m => m.muted && (m.play || m === rows[0]));
      if (off.length && !rows.some(heard)) show = await act(off.slice(0, 1), "consonido");
      note = "con sonido";
    } else { if (!tabMuted(t)) await tabMute(id, true); hushed.delete(id); note = "silenciado (esa pestaña)"; }
  }
  const T = await B.tabs.get(id);
  show = show || rows;
  const L = show.slice(0, op === "estado" ? 3 : 2).map(m => mline(m, T));
  if (op === "estado" && T.audible && !tabMuted(T) && !rows.some(heard)) L.push("suena sin reproductor en la página");
  if (show.length > L.length) L.push(L.pop() + " (+" + (show.length - L.length - 1) + " más)");
  return { tab: id, text: [note + (note && L.length ? " → " : "") + L.join(" / "), tabMuted(T) ? "pestaña silenciada" : "", "«" + short(T.title, 40) + "»"].filter(Boolean).join(" · ") };
}

const short = (s, n) => (s || "").length > n ? s.slice(0, n - 1) + "…" : (s || "");

async function targetTab(a) {
  if (a.tab !== undefined && a.tab !== null && a.tab !== "") return B.tabs.get(Number(a.tab));
  let t = await B.tabs.query({ active: true, lastFocusedWindow: true });
  if (!t.length) t = await B.tabs.query({ active: true });
  if (!t.length) throw new Error("no hay pestaña activa");
  return t[0];
}

// a plain phrase ("perros graciosos", "netflix") is a search in the browser's own default engine
const isSearch = u => { u = String(u || "").trim(); return !!u && !/^[a-z][a-z0-9+.-]*:/i.test(u) &&
  (/\s/.test(u) || !(/\./.test(u) || /^localhost(:\d+)?(\/|$)/i.test(u) || /^\d+\.\d+\.\d+\.\d+/.test(u))); };
// A tab created already active brings its whole window to the front (Chromium), over what he is typing in; created
// behind and shown afterwards it does not. Coming to the front is asked for with al_frente.
async function crear(props) {
  const t = await B.tabs.create({ ...props, active: false });
  return (await B.tabs.update(t.id, { active: true })) || t;
}
async function searchTab(text, w) {
  try {
    if (w !== undefined && B.search && (B.search.query || B.search.search)) {  // in that very window
      const t = await crear({ windowId: w });
      await (B.search.search ? B.search.search({ query: text, tabId: t.id }) : B.search.query({ text, tabId: t.id }));
      return t.id;
    }
    if (B.search && B.search.query) {
      const t = await crear({});
      await B.search.query({ text, tabId: t.id });
      return t.id;
    } else if (B.search && B.search.search) {
      const t = await crear({});
      await B.search.search({ query: text, tabId: t.id });
      return t.id;
    }
  } catch (e) { /* fall through */ }
  return (await crear({ url: "https://duckduckgo.com/?q=" + encodeURIComponent(text), ...(w !== undefined ? { windowId: w } : {}) })).id;
}
function okUrl(u) {
  u = String(u || "").trim();
  if (!u) throw new Error("falta la url");
  if (!/^[a-z][a-z0-9+.-]*:/i.test(u)) u = "https://" + u;
  if (!/^(https?:|about:blank$)/i.test(u)) throw new Error("solo http(s)");
  return u;
}

const frames = {};  // tabId -> {ids: [frameId…]}: the pages inside the page that were read, in order
// the big pages inside this page (and the ones of a form or a dialog): their elements are 1000+, 2000+…
async function addFrames(tab, r, msg) {
  if (!r || r.error) return r;
  if (r.full) frames[tab.id] = { ids: [] };
  const want = (r.frames || []).slice(0, 6); delete r.frames;
  let ids = (frames[tab.id] || {}).ids || [];
  if (r.full && want.length) {
    let got = [];
    try { got = await B.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, func: () => ({ w: innerWidth, h: innerHeight, url: location.href }) }); } catch (e) { return r; }
    ids = [];
    for (const f of want) {
      const m = got.find(x => x.frameId && x.result && !ids.includes(x.frameId) && f.url && x.result.url === f.url)
        || got.find(x => x.frameId && x.result && !ids.includes(x.frameId) && Math.abs(x.result.w - f.w) < 5 && Math.abs(x.result.h - f.h) < 5);
      if (m) ids.push(m.frameId);
    }
    ids = ids.slice(0, 3);
    if (ids.length) await B.scripting.executeScript({ target: { tabId: tab.id, frameIds: ids }, files: ["content.js"] }).catch(() => {});
    frames[tab.id] = { ids };
  }
  for (let i = 0; i < ids.length; i++) {
    try {
      const f = await Promise.race([B.tabs.sendMessage(tab.id, { aura: r.full ? "read" : "view", base: 1000 * (i + 1), capC: 1100, capT: 500, cap: 500 }, { frameId: ids[i] }), sleep(900)]);
      const body = f && f.text ? f.text.split("\n").slice(f.full ? 1 : 0).join("\n") : "";
      if (body) r.text += (r.text ? "\n" : "") + "DENTRO (marco " + (i + 1) + "):\n" + body;
    } catch (e) { /* that frame is gone */ }
  }
  return r;
}
// how the page is after an action, in the same answer: she does not need another turn to look
async function mirar(r, id, a, full) {
  if (String(a.vista || "") === "no") return r;
  try {
    const t = { id };
    const v = await addFrames(t, await Promise.race([toPage(t, { aura: "view", full: !!full, cap: a._cap }), sleep(1500)]), a);
    if (v && v.text) { r.view = v.text; r.full = !!v.full; }
  } catch (e) { /* a page that cannot be read */ }
  return r;
}
async function toPage(tab, msg) {
  const n = Number(msg.n), k = n >= 1000 ? Math.floor(n / 1000) : 0;  // 1000, 2000…: an element of a page inside the page
  const fr = k ? ((frames[tab.id] || {}).ids || [])[k - 1] : 0;
  if (k && fr === undefined) throw new Error("gone: el elemento " + n + " ya no existe");
  if (k) try { return await B.tabs.sendMessage(tab.id, msg, { frameId: fr }); } catch (e) { return { error: "gone: el elemento " + n + " ya no existe" }; }
  const send = () => B.tabs.sendMessage(tab.id, msg, { frameId: 0 });
  try { return await send(); }
  catch (e) {
    if (/^(click|type|key)$/.test(msg.aura) && navAt[tab.id] >= (msg._t0 || Infinity)) throw e;  // the page navigated away mid-action: do not repeat it
    try { await B.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] }); }
    catch (e2) { throw new Error("esta página no permite leerla (interna o de la tienda)"); }
    return await send();
  }
}

>>>>>>> linux_1.5.0
// ---- site reuse: one registrable domain = one tab
const SLD = new Set(["co", "com", "org", "net", "gov", "edu", "ac"]);
function site(u) {
  try {
    const x = new URL(u), h = x.hostname.replace(/^www\./, "");
    if (!h || /^\d+(\.\d+){3}$/.test(h) || h === "localhost" || !h.includes(".")) return h + (x.port ? ":" + x.port : "");
    const p = h.split("."), n = (p.length >= 3 && p[p.length - 1].length === 2 && SLD.has(p[p.length - 2])) ? 3 : 2;
    return p.slice(-n).join(".");
  } catch (e) { return ""; }
}
const specific = u => { try { const x = new URL(u); return x.pathname !== "/" || !!x.search || !!x.hash; } catch (e) { return false; } };
const sameUrl = (a, b) => { try { const x = new URL(a), y = new URL(b); return x.href.replace(/#$/, "") === y.href.replace(/#$/, ""); } catch (e) { return a === b; } };
// host:port without www (localhost:3000 and localhost:8080 are two sites, as site() says)
const host = u => { try { return new URL(u).host.replace(/^www\./, ""); } catch (e) { return ""; } };
const alias = new Map();  // host asked -> host it led to (gmail.com -> mail.google.com), learned when it happens

// ---- never answer before the page is ready: status complete + DOM quiet (content.js settle), at most 7 s
const navAt = {};  // tabId -> last time the tab started loading / changed url
const mine = new Set();  // tabs Aura opened (she may reuse those for the same kind of page)
const docOf = {};  // tabId -> the page document whose element numbers Aura holds (content.js DOC of the last reply)
const born = [];   // [{id, t}] tabs created lately (a click that opens one says which)
let made = 0, dlAt = 0;  // last time a tab was created / a download started (by anything)
try { B.tabs.onCreated.addListener(t => { made = Date.now(); born.push({ id: t.id, t: made }); if (born.length > 20) born.shift(); }); } catch (e) { /* ignore */ }
try { B.downloads.onCreated.addListener(() => { dlAt = Date.now(); }); } catch (e) { /* ignore */ }
B.tabs.onUpdated.addListener((id, info) => { if (info.status === "loading" || info.url) navAt[id] = Date.now(); });
const sleep = ms => new Promise(r => setTimeout(r, ms));
// grace: how long a navigation may take to start (a form post: the browser says «loading» only once the server
// answers); a navigation noticed after the settle is still reported, and waited for
async function ready(id, since, force, max = 7000, grace = 50) {
  const end = Date.now() + max;
  if (!force) for (const g = Date.now() + grace; !(navAt[id] >= since) && Date.now() < g;) await sleep(25);
  let navigated = !!force || navAt[id] >= since;
  let tab = null;
<<<<<<< windows
  const loaded = async () => {
    while (Date.now() < end) {
      tab = await B.tabs.get(id).catch(() => null);
      if (!tab || tab.status === "complete") break;
      await sleep(80);
    }
  };
  await loaded();
=======
  const patience = Date.now() + Math.min(max, 2500);  // a page that never ends loading (ads, streams) is usable long before
  while (Date.now() < end) {
    tab = await B.tabs.get(id).catch(() => null);
    if (!tab || tab.status === "complete" || Date.now() > patience) break;
    await sleep(80);
  }
>>>>>>> linux_1.5.0
  let s = {};
  const left = end - Date.now();
  if (tab && left > 0) {
    try { s = await Promise.race([toPage(tab, { aura: "settle", quiet: navigated ? 350 : 200, max: left, fast: !navigated, loose: true }), sleep(left + 400).then(() => ({}))]) || {}; }
    catch (e) { /* page without content script (internal): the status was enough */ }
  }
  if (!navigated && navAt[id] >= since) { navigated = true; s = {}; await loaded(); }
  let media = "";  // the reply of abrir/pulsar already says what the page's video is doing
  if (tab) { try { media = (await Promise.race([toPage(tab, { aura: "mstate" }), sleep(400).then(() => ({}))]) || {}).text || ""; } catch (e) { /* no content script */ } }
  const t2 = await B.tabs.get(id).catch(() => tab);
  const nt = born.filter(x => x.t >= since && x.id !== id).pop();
  return { media, ms: Date.now() - since, navigated, dialog: s.dialog || "", muts: s.muts || 0, added: s.added || "",
    newTab: made >= since, newId: nt ? nt.id : null, dl: dlAt >= since, title: short(t2 && t2.title, 70), url: short(t2 && t2.url, 90) };
}
const yes = v => /^(si|sí|true|1|yes)$/i.test(String(v === undefined || v === null ? "" : v));
const secs = ms => (ms / 1000).toFixed(1) + " s";
// every acting reply says whether the page changed
function done(r, rd, extra, act) {
  r.title = rd.title; r.url = rd.url;
  const ch = [];
  if (rd.navigated) ch.push("navegó");
  if (rd.newTab) { ch.push("se abrió una pestaña nueva"); if (rd.newId) r.nuevo = rd.newId; }
  if (rd.dl) ch.push("empezó una descarga");
  if (rd.dialog) ch.push("hay dialogo abierto" + (rd.dialog !== "si" ? " «" + rd.dialog + "»" : "") + ": lee");
  if (r.changed) ch.push(r.how === "dblclick" ? "se abrió con doble clic" : r.how === "enter" ? "se abrió con Enter" : r.how === "href" ? "navegué a su enlace" : "el contenido cambió");
  else if (rd.muts > 0 && act) ch.push("el contenido cambió");
  r.changed = ch.length > 0;
  const verdict = !act ? (rd.dialog ? " (hay dialogo abierto: lee)" : "")
    : ch.length ? " → cambió: " + ch.join(", ") : " → sin cambios" + (r.hint ? ": " + r.hint : "");
<<<<<<< windows
  const now = act && !rd.navigated && rd.added ? " | ahora: «" + rd.added + "»" : "";
  r.text = (extra || r.text || "") + verdict + now + " · lista en " + secs(rd.ms) + (rd.media ? " | " + rd.media : "");
=======
  delete r.hint;
  r.text = (extra || r.text || "") + verdict + " · lista en " + secs(rd.ms) + (rd.media ? " | " + rd.media : "");
>>>>>>> linux_1.5.0
  return r;
}


// ---- read-only network sniffing: the last ~200 downloadable responses per tab (no blocking, no changes).
// tipo: imagen, video (video/audio/m3u8/mpd/segments), documento (pdf, office, zip, attachments...), json, fuente.
const NET_MAX = 200, net = {};  // tabId -> [{url, tipo, ct, size, name, t}]
const hdr = (h, n) => ((h || []).find(x => x.name.toLowerCase() === n) || {}).value || "";
function classify(d, ct, disp, size) {
  const path = d.url.split("?")[0].toLowerCase();
  if (/(^video\/|^audio\/|mpegurl|dash\+xml)/.test(ct) || /\.(m3u8|mpd|mp4|webm|m4s|ts|m4a|mp3|ogg|mov)$/.test(path)) return "video";
  if (d.type === "image" || ct.startsWith("image/")) return (size && size < 2000) ? "" : "imagen";  // not tracking pixels
  if (/^font\/|font-woff|x-font/.test(ct) || d.type === "font") return "fuente";
  if (/json/.test(ct)) return "json";
  if (/attachment/i.test(disp) || /pdf|msword|officedocument|ms-excel|ms-powerpoint|zip|rar|7z|tar|gzip|octet-stream|epub|csv|rtf|opendocument/.test(ct) ||
      /\.(pdf|docx?|xlsx?|pptx?|zip|rar|7z|tar|gz|csv|epub|odt|ods|txt)$/.test(path)) return "documento";
  return "";
}
try {
  B.webRequest.onCompleted.addListener(d => {
    if (d.tabId < 0 || d.statusCode >= 400) return;
    const ct = hdr(d.responseHeaders, "content-type").split(";")[0].trim().toLowerCase();
    const disp = hdr(d.responseHeaders, "content-disposition");
    const size = Number(hdr(d.responseHeaders, "content-length")) || 0;
    const tipo = classify(d, ct, disp, size);
    if (!tipo) return;
    const nm = (/filename\*?=(?:UTF-8'')?"?([^";]+)/i.exec(disp) || [])[1] || "";
    const a = net[d.tabId] || (net[d.tabId] = []);
    a.push({ url: d.url.slice(0, 600), tipo, ct, size, name: nm, t: Date.now() });
    if (a.length > NET_MAX) a.shift();
  }, { urls: ["<all_urls>"] }, ["responseHeaders"]);
  B.tabs.onRemoved.addListener(id => { delete net[id]; delete navAt[id]; delete docOf[id]; });
} catch (e) { /* no webRequest here */ }
const kb = n => n ? (n >= 1048576 ? (n / 1048576).toFixed(1) + "MB" : Math.max(1, Math.round(n / 1024)) + "KB") : "?";
const netList = (id, tipo) => (net[id] || []).filter(x => !tipo || x.tipo === tipo).slice().reverse();

// ---- download through the browser (cookies included), into the default downloads folder
const EXT = { "image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif", "image/webp": ".webp", "image/avif": ".avif",
  "image/svg+xml": ".svg", "video/mp4": ".mp4", "video/webm": ".webm", "video/quicktime": ".mov", "application/json": ".json",
  "application/pdf": ".pdf", "application/zip": ".zip", "application/vnd.apple.mpegurl": ".m3u8", "application/x-mpegurl": ".m3u8",
  "application/dash+xml": ".mpd", "audio/mpeg": ".mp3", "text/csv": ".csv", "text/plain": ".txt" };
async function extFor(url, ct) {
  const m = /\.(jpe?g|png|gif|webp|avif|svg|mp4|webm|mov|json|pdf|mp3|zip|m3u8|mpd|csv|txt|docx?|xlsx?|pptx?)(?:$|[?#])/i.exec(url.split("?")[0] + (url.includes("?") ? "?" : ""));
  if (m) return "." + m[1].toLowerCase();
  if (ct && EXT[ct]) return EXT[ct];
  if (/^https?:/.test(url)) {
    try { const r = await fetch(url, { method: "HEAD" }); const c = (r.headers.get("content-type") || "").split(";")[0]; if (EXT[c]) return EXT[c]; }
    catch (e) { /* no HEAD */ }
  }
  return ".jpg";
}
function baseName(url) {
  try { const p = decodeURIComponent(new URL(url).pathname.split("/").filter(Boolean).pop() || ""); return p.replace(/\.[a-z0-9]{2,5}$/i, ""); }
  catch (e) { return ""; }
}
const safe = s => String(s).replace(/[\\/:*?"<>|\x00-\x1f]+/g, "_").replace(/^\.+/, "").trim().slice(0, 90);
// Google Drive / Docs: the page's own cookie-bearing download URL (a folder cannot be had this way: its zip comes from the page menu)
function driveUrl(u) {
  let m = /drive\.google\.com\/(?:file\/d\/|open\?id=|uc\?(?:[^#]*&)?id=)([\w-]{15,})/.exec(u) || /[?&]id=([\w-]{15,})/.exec(/drive\.(?:google|usercontent\.google)\.com/.test(u) ? u : "");
  if (m) return "https://drive.usercontent.google.com/download?id=" + m[1] + "&export=download&confirm=t";
  m = /docs\.google\.com\/(document|spreadsheets|presentation)\/d\/([\w-]{15,})/.exec(u);
  if (m) return "https://docs.google.com/" + m[1] + "/d/" + m[2] + "/export?format=" + (m[1] === "spreadsheets" ? "xlsx" : m[1] === "presentation" ? "pptx" : "pdf");
  return u;
}
// downloads we start go to the browser's default downloads folder (a subfolder only if the user asked for one); Chrome asks us for the file name
const wantAura = new Map();  // url -> {name, dir} (explicit name / subfolder, or empty: the server's name in the default folder)
let expectAny = 0;           // a page-menu download (Drive folder zip) is expected until this time
try {
  B.downloads.onDeterminingFilename.addListener((it, suggest) => {
    const w = wantAura.get(it.url) ?? wantAura.get(it.finalUrl);
    if (w === undefined && Date.now() > expectAny) return;
    const base = String(it.filename || "").split(/[\\/]/).pop();
    suggest({ filename: (w && w.dir ? w.dir + "/" : "") + (safe(w && (w.name || /^data:/i.test(it.url) && w.url) || base) || "descarga"), conflictAction: "uniquify" });
  });
} catch (e) { /* Firefox: the name comes from the url below */ }
// what the person asked for without a number: the main video of the page (in any of its frames), or its largest image
async function pickMain(t, tipo) {
  if (!/^v/.test(tipo)) {
    const r = await toPage(t, { aura: "images" }), x = ((r && r.items) || []).find(i => i.k !== "video");
    if (!x) throw new Error("no hay imágenes en esta página");
    return { url: x.u, kind: x.k, otra: x.otra };
  }
  const v = best(await mediaRun(t.id, "ver")).filter(m => m.src || m.drm)[0];
  if (!v) throw new Error("no veo ningún vídeo en la página");
  return { url: v.src, kind: "video", drm: v.drm, frame: v.f ? v.url : "" };
}
const isPage = ct => /^(text\/html|application\/xhtml)/i.test(ct || "");
const toData = async b => { const u = new Uint8Array(await b.arrayBuffer()); let x = ""; for (let i = 0; i < u.length; i += 32768) x += String.fromCharCode.apply(null, u.subarray(i, i + 32768)); return "data:" + (b.type || "application/octet-stream") + ";base64," + btoa(x); };
const pausedAt = new Map();  // tab -> when its players were paused from here
// «photo.jpg» may be the page about the photo (wikis, galleries): asked before downloading it three ways
const leadsToPage = async u => { try { const r = await fetch(u, { method: "HEAD", credentials: "include", signal: AbortSignal.timeout(4000) }); return r.ok && isPage(r.headers.get("content-type")); } catch (e) { return false; } };
async function download(a) {
  const t = await targetTab(a);
  let url = String(a.url || "").trim(), ct = "", kind = "", otra = String(a.otra || "");
  const t0 = Date.now(), tipo = String(a.tipo || "").toLowerCase(), none = a.n === undefined || a.n === null || a.n === "";
  const stream = frame => ({ stream: true, page: t.url, title: short(t.title, 80), frame: frame || "", lists: netList(t.id, "video").filter(x => /\.(m3u8|mpd)(\?|$)/i.test(x.url)).slice(0, 2).map(x => x.url) });
  if (!url) {
    if (none && !tipo) throw new Error("falta n (de imagenes/leer/red) o url");
    if (String(a.via || "").toLowerCase() === "menu") return await viaMenu(t, a, t0);
    const r = none ? await pickMain(t, tipo) : await toPage(t, { aura: "mediaurl", n: a.n });
    if (r && r.menu) return await viaMenu(t, a, t0);  // a Drive folder, or a row without a file id: the page's own «Descargar»
    if (r && r.error) throw new Error(r.error);
    if (r.drm) return { drm: true };
    url = r.url; kind = String(r.kind || ""); otra = String(r.otra || "");
    if (/^blob:/i.test(url) && kind === "video") return stream(r.frame);
  }
  if (otra && await leadsToPage(url)) { url = otra; kind = "img"; }
  url = driveUrl(url);
  if (!/^(https?|blob|data):/i.test(url)) throw new Error("solo http(s), blob o data");
  if (/\.(m3u8|mpd|m4s|ts)(\?|#|$)/i.test(url)) return { ...stream(), lists: [url] };
  const hit = (net[t.id] || []).find(x => x.url === url); if (hit) ct = hit.ct;
  // a picture or a video was asked: a web page in its place (login, «no hotlinking», 404 with status 200) is a refusal
  const media = /^(img|fondo|og|poster|enlace|video|el|imagen)$/.test(kind) || /\.(jpe?g|png|gif|webp|avif|svg|bmp|mp4|webm|mov|mp3|m4a|ogg)$/i.test(url.split(/[?#]/)[0]);
  const viaPage = async () => {  // the page itself fetches it (its cookies, referer, blob: urls) and hands over the bytes
    const r = await toPage(t, { aura: "fetchdata", url });
    if (r && r.error) throw new Error(r.error);
    if (media && isPage(r.type)) throw new Error("dio una página web");
    ct = r.type || ct; return r.data;
  };
  const viaExt = async () => {  // the extension with his session: not stopped by the page's cross-site rules
    const r = await fetch(url, { credentials: "include" }), b = r.ok ? await r.blob() : null;
    if (!b) throw new Error("HTTP " + r.status);
    if (media && isPage(b.type)) throw new Error("dio una página web");
    if (b.size > 30e6) throw new Error("demasiado grande para pasarlo");
    ct = b.type || ct; return await toData(b);
  };
  // default folder; `carpeta` or a path inside `nombre` ("Fotos/cara.png") only when the user asked for one
  const parts = String(a.nombre || "").split(/[\\/]+/).filter(Boolean).map(safe).filter(p => p && p !== "..");
  const given = parts.pop() || "";
  const dir = [...String(a.carpeta || "").split(/[\\/]+/).filter(Boolean).map(safe).filter(p => p && p !== ".."), ...parts].join("/");
  const named = !!given;
  const base = safe(given || (hit && hit.name) || baseName(url) || "aura-" + Date.now());
  const start = async (u) => {
    let nm = base;
    if (!/\.[a-z0-9]{2,5}$/i.test(nm) && (named || !B.downloads.onDeterminingFilename || u.startsWith("data:") || !wantServerName(u))) {
      nm += await extFor(u.startsWith("data:") ? "" : u, ct || (u.startsWith("data:") ? u.slice(5, u.indexOf(";")) : ""));
    }
    const explicit = named || !B.downloads.onDeterminingFilename || u.startsWith("data:");
    let real = u;
    if (u.startsWith("data:") && typeof URL.createObjectURL === "function") {  // Firefox refuses data: here, takes our own blob:
      real = URL.createObjectURL(await (await fetch(u)).blob());
    }
    wantAura.set(real, { name: named ? nm : "", dir, url: nm });  // url: for data: the browser proposes its own «descarga.png»
    try {
      const it = await waitDownload(await B.downloads.download({ url: real, conflictAction: "uniquify", saveAs: false,
        ...(explicit ? { filename: (dir ? dir + "/" : "") + nm } : {}) }), 22000, true);
      if (media && isPage(it.mime)) { await B.downloads.removeFile(it.id).catch(() => {}); await B.downloads.erase({ id: it.id }).catch(() => {}); throw new Error("dio una página web"); }
      return it;
    } finally { wantAura.delete(real); if (real !== u) setTimeout(() => URL.revokeObjectURL(real), 60000); }
  };
  const why = [];
  for (const way of /^blob:/i.test(url) ? [viaPage] : /^data:/i.test(url) ? [() => url] : [() => url, viaPage, viaExt]) {
    try {
      const it = await start(await way()), size = it.fileSize || it.totalBytes || 0;
      if (it.state !== "complete") return { going: it.id, path: it.filename, size: it.bytesReceived || 0, total: it.totalBytes || 0 };
      return { text: "descargado: " + it.filename + " (" + kb(size) + ")", path: it.filename, size, media };
    } catch (e) { why.push(String((e && e.message) || e)); }
  }
  if (otra && url !== otra) return await download({ ...a, n: undefined, url: otra, otra: "" });
  return { fail: [...new Set(why)].join("; "), url, page: t.url, name: named ? base : "", dir, media };
}
const wantServerName = u => /[?&](id|download|export|file)=|\/download\b|usercontent/.test(u);  // urls without a file name of their own

// the page's own flow: right-click -> «Descargar» (Drive files and folders; a folder arrives as a zip, which can take a while)
async function viaMenu(t, a, t0) {
  expectAny = Date.now() + 60000;
  try {
    const r = await toPage(t, { aura: "menudl", n: a.n });
    if (r && r.error) throw new Error(r.error);
    const end = Date.now() + 40000;
    while (Date.now() < end && dlAt < t0) await sleep(250);
    if (dlAt < t0) throw new Error("el menu «Descargar» no inicio ninguna descarga (si es una carpeta, Drive prepara un zip: reintenta)");
    const items = await B.downloads.search({ orderBy: ["-startTime"], limit: 1 });
    const it = await waitDownload(items[0].id, 40000);
    return { text: "descargado: " + it.filename + " (" + kb(it.fileSize || it.totalBytes) + ")", path: it.filename, size: it.fileSize || 0 };
  } finally { expectAny = 0; }
}
async function waitDownload(id, ms, leave) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    const [it] = await B.downloads.search({ id });
    if (it && it.state === "complete") return it;
    if (it && it.state === "interrupted") { B.downloads.erase({ id }).catch(() => {}); throw new Error("la descarga se interrumpió: " + (it.error || "")); }
    await sleep(100);
  }
  if (leave) { const [it] = await B.downloads.search({ id }); if (it && it.state === "in_progress" && it.bytesReceived > 0) return it; }  // a big file: it goes on
  try { B.downloads.cancel(id); } catch (e) { /* ignore */ }
  throw new Error("la descarga tardó demasiado");
}

// The page's own alert/confirm/prompt and window.open, only while Aura acts on it (6 s): an alert is accepted and
// reported, a confirm/prompt gets the answer she was told (dialogo=) or Cancel, a pop-up the browser would block (a
// synthetic click is no user gesture) is reported so the browser opens it as a tab. Runs in the page's world; outside
// that window the page's functions behave as always (he never loses his own dialogs).
function hookPage(answer, ms) {
  const K = Symbol.for("aura.hook");
  let h = window[K];
  if (!h) {
    const o = { alert: window.alert, confirm: window.confirm, prompt: window.prompt, open: window.open };
    h = { until: 0, answer: "" };
    Object.defineProperty(window, K, { value: h });
    const tell = d => document.dispatchEvent(new CustomEvent("__aura_hook", { detail: JSON.stringify(d) }));
    const live = () => Date.now() <= h.until;
    const wrap = (k, f) => { Object.defineProperty(f, "toString", { value: () => o[k].toString() }); window[k] = f; };
    wrap("alert", function (msg) { if (!live()) return o.alert.apply(this, arguments); tell({ k: "alert", msg: String(msg === undefined ? "" : msg) }); });
    wrap("confirm", function (msg) {
      if (!live()) return o.confirm.apply(this, arguments);
      const r = /^(aceptar|acepto|si|sí|ok|yes|true|1)$/i.test(h.answer.trim());
      tell({ k: "confirm", msg: String(msg === undefined ? "" : msg), r }); return r;
    });
    wrap("prompt", function (msg, def) {
      if (!live()) return o.prompt.apply(this, arguments);
      const ans = h.answer.trim(), r = !ans || /^(cancelar|no)$/i.test(ans) ? null : /^(aceptar|ok|si|sí)$/i.test(ans) ? String(def === undefined ? "" : def) : ans;
      tell({ k: "prompt", msg: String(msg === undefined ? "" : msg), r }); return r;
    });
    wrap("open", function (url) {
      const w = o.open.apply(this, arguments);
      if (live() && !w && url) { try { tell({ k: "open", url: new URL(String(url), location.href).href }); } catch (e) { /* bad url */ } }
      return w;
    });
  }
  h.until = Date.now() + ms; h.answer = String(answer || "");
}
async function arm(t, a) {
  try { await B.scripting.executeScript({ target: { tabId: t.id }, world: "MAIN", func: hookPage, args: [String(a.dialogo || ""), 6000] }); }
  catch (e) { /* internal page, or no MAIN world here: nothing to hook */ }
}
// a download that a click started: wait for it to finish (or say how far it got), the file is checked by Aura
async function lastDownload(since, ms) {
  const [it] = await B.downloads.search({ orderBy: ["-startTime"], limit: 1 });
  if (!it || new Date(it.startTime).getTime() < since - 1000) return null;
  try { return await waitDownload(it.id, ms); }
  catch (e) { const [x] = await B.downloads.search({ id: it.id }); return { ...(x || it), _err: String(e.message || e) }; }
}
// subir: the file arrives from Aura in pieces (a native message from the host is at most 1 MB)
const uploads = {};

async function run(cmd, a) {
  // fill with frames = the vault's fill (boveda.py); fill with campos = rellenar (content.js), below
  if (cmd === "fill" && Array.isArray(a.frames)) return await vaultFill(a);
  switch (cmd) {
    case "ping": return { v: B.runtime.getManifest().version };
    case "fill_probe": return await fillProbe(a);
    case "front": {  // does any window we can see have the focus? (a private one is invisible to us)
      const ws = await B.windows.getAll();
      return { focused: ws.some(w => w.focused), n: ws.length };
    }
    case "reload": {  // re-read the extension from disk (a new version): the host reconnects by itself
      setTimeout(() => B.runtime.reload(), 300);
      return { text: "Recargando la extensión (versión cargada " + B.runtime.getManifest().version + ")." };
    }
    case "tabs": {
<<<<<<< windows
      const ts = await B.tabs.query({});
      return ts.map(t => ({ id: t.id, w: t.windowId, title: short(t.title, 70), url: short(t.url, 90),
                            active: !!t.active, audible: !!t.audible }));
=======
      const ts = await B.tabs.query({}), lw = await B.windows.getLastFocused().catch(() => null);
      return ts.map(t => ({ id: t.id, w: t.windowId, title: short(t.title, 70), url: short(t.url, 90), full: t.url,
                            active: !!t.active, audible: !!t.audible, muted: tabMuted(t), front: !!(t.active && lw && lw.id === t.windowId), inc: !!t.incognito }));
    }
    case "mostrar": {
      const t = await B.tabs.get(Number(a.tab));
      if (!(await B.windows.get(t.windowId)).focused) await B.windows.update(t.windowId, { focused: true });
      return { id: t.id, title: t.title };
>>>>>>> linux_1.5.0
    }
    case "activate": {
      const t0 = Date.now();
      const t = await B.tabs.update((await targetTab(a)).id, { active: true });
      if (yes(a.al_frente)) await B.windows.update(t.windowId, { focused: true });  // only when he wants to see it
      const rd = await ready(t.id, t0, false);
      return mirar(done({ id: t.id }, rd, "pestaña activa"), t.id, a, true);
    }
    case "open": {
<<<<<<< windows
      if (isSearch(a.url)) {
        const t0s = Date.now(), id = await searchTab(String(a.url).trim());
        return done({ id, reused: false }, await ready(id, t0s, true), "Busqué «" + short(String(a.url).trim(), 50) + "» en el buscador del navegador");
=======
      const ver = r => mirar(r, r.id, a, true);
      const w = a.w === undefined || a.w === null ? undefined : Number(a.w), inW = w !== undefined ? { windowId: w } : {};
      if (yes(a.ventana)) {  // a new window, not a tab
        const t0w = Date.now(), nw = await B.windows.create({ focused: true, ...(a.url && !isSearch(a.url) ? { url: okUrl(a.url) } : {}) });
        const [tw] = await B.tabs.query({ active: true, windowId: nw.id });
        if (a.url && isSearch(a.url)) await (B.search.search ? B.search.search({ query: a.url, tabId: tw.id }) : B.search.query({ text: a.url, tabId: tw.id }));
        return ver(done({ id: tw.id }, await ready(tw.id, t0w, !!a.url), "Abrí una ventana nueva"));
      }
      if (!a.url && yes(a.nueva)) {
        const t0n = Date.now(), tn = await crear(inW);
        return ver(done({ id: tn.id }, await ready(tn.id, t0n, false), "Abrí una pestaña nueva"));
      }
      if (isSearch(a.url)) {
        const t0s = Date.now(), id = await searchTab(String(a.url).trim(), w);
        return ver(done({ id, reused: false }, await ready(id, t0s, true), "Busqué «" + short(String(a.url).trim(), 50) + "» en el buscador del navegador"));
>>>>>>> linux_1.5.0
      }
      const url = okUrl(a.url), t0 = Date.now();
      const nueva = String(a.nueva === undefined ? "" : a.nueva).toLowerCase();
      if (nueva === "no" || nueva === "false" || a.nueva === false) {  // navigate the current tab in place
<<<<<<< windows
        const t = await targetTab(a); const u = await B.tabs.update(t.id, { url });
        return done({ id: u.id }, await ready(u.id, t0, true), "navegué esta pestaña", false);
      }
      if (!(nueva === "si" || nueva === "true" || a.nueva === true) && (a.tab === undefined || a.tab === "")) {
=======
        const t = w !== undefined && !a.tab ? (await B.tabs.query({ active: true, windowId: w }))[0] : await targetTab(a);
        const u = await B.tabs.update(t.id, { url });
        return ver(done({ id: u.id }, await ready(u.id, t0, true), "navegué esta pestaña", false));
      }
      const again = nueva === "otra" ? null : (await B.tabs.query(inW)).find(t => t.id === lately.id && lately.url === url && Date.now() - lately.t < 20000 && (sameUrl(t.url, lately.led) || sameUrl(t.url, url)));
      if (again) {
        await B.tabs.update(again.id, { active: true });
        if (yes(a.al_frente)) await B.windows.update(again.windowId, { focused: true });
        return ver(done({ id: again.id, reused: true }, await ready(again.id, t0, false), "La abrí hace un momento: es la pestaña «" + short(again.title, 40) + "» (para otra igual, nueva=otra)"));
      }
      if (!(nueva === "otra" || nueva === "si" || nueva === "true" || a.nueva === true) && (a.tab === undefined || a.tab === "")) {
>>>>>>> linux_1.5.0
        const key = site(url);
        // the same HOST, not just the same company: mail.google.com is not «open» because a Google search is (20/12
        // 23:02). A bare domain (netflix.com) still matches the host it leads to.
        const want = host(url), goes = alias.get(want);
        const same = key ? (await B.tabs.query({})).filter(t => {
          const h = t.url ? host(t.url) : "";
          return h && (h === want || h === goes || (want === key && !goes && site(t.url) === key && !specific(url)));
        }) : [];
        if (same.length > 1 && want === key) same.sort((x, y) => (host(y.url) === want) - (host(x.url) === want));
        if (same.length) {
          // never take over a tab that shows something else (a search replaced the video he was
          // watching): its exact page, or a quiet tab on the site's home, or a quiet one Aura opened on that kind of
          // page; otherwise a new tab
          const path = u => { try { return new URL(u).pathname; } catch (e) { return ""; } };
          const free = x => !x.audible && (!specific(x.url) || (mine.has(x.id) && path(x.url) === path(url)));
          const t = same.find(x => sameUrl(x.url, url))
            || (specific(url) ? (same.find(x => x.active && free(x)) || same.find(free))
                              : (same.find(x => x.active) || same[0]));
          if (t) {
            const go = specific(url) && !sameUrl(t.url, url);
            await B.tabs.update(t.id, go ? { url, active: true } : { active: true });
            if (yes(a.al_frente)) await B.windows.update(t.windowId, { focused: true });
            const rd = await ready(t.id, t0, go);
            return ver(done({ id: t.id, reused: true }, rd,
              "Ya estaba abierta: fui a la pestaña «" + short(t.title, 40) + "»" + (go ? " y la llevé a la dirección pedida" : "")));
          }
        }
      }
<<<<<<< windows
      const t = await B.tabs.create({ url, active: true });
=======
      const t = await crear({ url, ...inW });
>>>>>>> linux_1.5.0
      mine.add(t.id);
      const rdn = await ready(t.id, t0, true), end = await B.tabs.get(t.id).catch(() => null);
      if (end && end.url && /^http/.test(end.url) && host(end.url) !== host(url)) {
        alias.set(host(url), host(end.url));
        // it led to a site that was already open at that very address: that tab, not a second one
        const twin = (await B.tabs.query({})).find(x => x.id !== t.id && x.url && sameUrl(x.url, end.url));
        if (twin && !specific(url) && !(nueva === "si" || nueva === "true" || a.nueva === true)) {
          await B.tabs.update(twin.id, { active: true }); await B.tabs.remove(t.id); mine.delete(t.id);
<<<<<<< windows
          if (yes(a.al_frente)) await B.windows.update(twin.windowId, { focused: true });
          return done({ id: twin.id, reused: true }, rdn, "Ya estaba abierta: fui a la pestaña «" + short(twin.title, 40) + "»");
=======
          return ver(done({ id: twin.id, reused: true }, rdn, "Ya estaba abierta: fui a la pestaña «" + short(twin.title, 40) + "»"));
>>>>>>> linux_1.5.0
        }
      }
      return ver(done({ id: t.id, reused: false }, rdn, "Abrí una pestaña nueva"));
    }
    case "images": {
      const t = await targetTab(a);
<<<<<<< windows
      const r = await toPage(t, { aura: "images", net: netList(t.id).filter(x => x.tipo === "imagen" || x.tipo === "video").slice(0, 40) });
      if (r && r.doc) docOf[t.id] = r.doc;
      return r;
=======
      return await toPage(t, { aura: "images", max: a.max, net: netList(t.id).filter(x => x.tipo === "imagen" || x.tipo === "video").slice(0, 40) });
>>>>>>> linux_1.5.0
    }
    case "red": {
      const t = await targetTab(a);
      const tipo = { imagen: "imagen", imagenes: "imagen", video: "video", videos: "video", audio: "video", json: "json", api: "json",
        documento: "documento", documentos: "documento", pdf: "documento", archivo: "documento", fuente: "fuente", fuentes: "fuente" }[String(a.tipo || "").toLowerCase()] || "";
      const rows = netList(t.id, tipo).filter(x => tipo || x.tipo !== "fuente").slice(0, 25);  // fonts only when asked
      if (!rows.length) return { text: "Sin trafico " + (tipo || "descargable") + " visto en esta pestaña (recarga o reproduce y vuelve a mirar)." };
      const r = await toPage(t, { aura: "reg", items: rows.map(x => ({ url: x.url, k: x.tipo })) });
      if (r && r.doc) docOf[t.id] = r.doc;
      return { text: rows.map((x, i) => (r && r.ns ? r.ns[i] : "-") + " " + x.tipo + " " + kb(x.size) + " " + (x.ct || "?") + (x.name ? " «" + x.name + "»" : "") + " " +
        (x.url.length > 110 ? x.url.slice(0, 109) + "…" : x.url)).join("\n") };
    }
    case "download": return await download(a);
<<<<<<< windows
    case "upchunk": {
      const u = uploads[a.id] || (uploads[a.id] = { parts: [], t: Date.now() });
      u.parts[Number(a.i)] = String(a.data || "");
      for (const k of Object.keys(uploads)) if (Date.now() - uploads[k].t > 120000) delete uploads[k];
      return { n: u.parts.length };
    }
    case "upload": {
      const u = uploads[a.id]; delete uploads[a.id];
      if (!u || u.parts.length !== Number(a.parts) || u.parts.some(x => x === undefined)) throw new Error("el archivo no llegó entero");
      const t = await targetTab(a), t0 = Date.now();
      const r = await toPage(t, { aura: "upload", n: a.n, en: a.en, _doc: a.n ? docOf[t.id] : undefined, name: a.name, mime: a.mime, b64: u.parts.join("") });
      if (r && r.error) throw new Error(r.error);
      return { ...done(r, await ready(t.id, t0, false, 4000), r.text, true), tab: t.id };
=======
    case "dlstate": { const [it] = await B.downloads.search({ id: Number(a.id) }); return it ? { state: it.state, path: it.filename, size: it.bytesReceived || 0, total: it.totalBytes || 0, error: it.error || "" } : { state: "interrupted" }; }
    case "media": return await media(a);
    case "closed": return closedTabs.slice();
    case "reopen": {  // exactly these pages: a new window, or tabs where they were
      const urls = (a.urls || []).map(okUrl), inc = yes(a.inc), t0 = Date.now(), ws = await B.windows.getAll();
      const home = ws.find(w => w.id === Number(a.w) && !!w.incognito === inc) || ws.find(w => w.focused && !!w.incognito === inc) || ws.find(w => w.type === "normal" && !!w.incognito === inc);
      let id;
      if (yes(a.ventana) || !home) { const w = await B.windows.create({ url: urls, focused: true, ...(inc ? { incognito: true } : {}) }); id = (await B.tabs.query({ active: true, windowId: w.id }))[0].id; }
      else {
        for (const url of urls) id = (await B.tabs.create({ url, active: true, windowId: home.id, ...(a.pos >= 0 && home.id === Number(a.w) ? { index: Number(a.pos) } : {}) })).id;
        await B.windows.update(home.id, { focused: true });
      }
      return done({ id }, await ready(id, t0, true), "reabierta");
>>>>>>> linux_1.5.0
    }
    case "media": { const t = await targetTab(a); const r = await toPage(t, { aura: "media", ...a }); if (r && r.error) throw new Error(r.error); r.tab = t.id; return r; }
    case "close": {
      const c = await B.tabs.get(Number(a.tab));
      await B.tabs.remove(c.id);
      await new Promise(r => setTimeout(r, 150));
      const [now] = await B.tabs.query({ active: true, windowId: c.windowId });
      return { text: "Cerrada «" + short(c.title, 40) + "»." + (now && c.active
        ? " El navegador trajo al frente «" + short(now.title, 50) + "» por su cuenta: no es la que te pidieron; búscala en pestanas." : "") };
    }
<<<<<<< windows
    case "read": case "avisos": case "click": case "type": case "key": case "scroll": case "fill": {
=======
    case "aim": case "under": {
>>>>>>> linux_1.5.0
      const t = await targetTab(a);
      const r = await toPage(t, { aura: cmd, ...a });
      if (r && r.error) throw new Error(r.error);
      return r;
    }
    case "find": case "seen": {  // waits a moment for it: the page may still be drawing it
      const t = await targetTab(a), end = Date.now() + Math.min(Number(a.espera) || 0, 20000);
      let r;
      for (;;) {
        try { r = await toPage(t, { aura: cmd, ...a }); } catch (e) { if (Date.now() >= end) throw e; }
        if ((r && (r.n || r.yes || (r.cands || []).length)) || Date.now() >= end) break;
        await sleep(200);
      }
      if (r && r.error) throw new Error(r.error);
      r = { tab: t.id, ...r };
      return a.mirar ? await mirar(r, t.id, a, false) : r;
    }
    case "hist": {  // back, forward, reload
      const t = await targetTab(a), t0 = Date.now(), was = t.url;
      if (a.op === "recargar") await B.tabs.reload(t.id);
      else {
        try { await (a.op === "adelante" ? B.tabs.goForward(t.id) : B.tabs.goBack(t.id)); }
        catch (e) {  // Chrome's own back skips the pages where nobody clicked; the page's history does not
          await B.scripting.executeScript({ target: { tabId: t.id }, func: d => { history.go(d); }, args: [a.op === "adelante" ? 1 : -1] }).catch(() => {});
        }
      }
      for (let i = 0; i < 16 && !(navAt[t.id] >= t0); i++) { await sleep(50); if (((await B.tabs.get(t.id)).url || "") !== was) break; }
      const rd = await ready(t.id, t0, a.op === "recargar");
      if (a.op !== "recargar" && !rd.navigated && rd.url === short(was, 90)) throw new Error(a.op === "adelante" ? "no hay página siguiente en esta pestaña" : "no hay página anterior en esta pestaña");
      return mirar({ ...done({}, rd, { atras: "volví a la página anterior", adelante: "fui a la página siguiente", recargar: "recargué la página" }[a.op], false), tab: t.id }, t.id, a, true);
    }
    case "read": case "avisos": case "click": case "landed": case "type": case "key": case "scroll": {
      const t = await targetTab(a);
      // a real mouse click happened just before «landed»: a navigation it caused counts from that moment
      const t0 = cmd === "landed" && Number(a.since) > 0 ? Math.min(Number(a.since), Date.now()) : Date.now();
      if ((cmd === "read" || cmd === "avisos") && t.status === "loading") await ready(t.id, t0, true, 6000);
      if (a.n !== undefined && a.n !== null && a.n !== "" && cmd !== "read") a = { ...a, _doc: docOf[t.id] };
      let r;
<<<<<<< windows
      const acts = /^(click|type|key|fill)$/.test(cmd);
      if (cmd === "click" || cmd === "key" || (a.enter && (cmd === "type" || cmd === "fill"))) await arm(t, a);
      const fall = { click: "clic en ", type: "escrito en ", key: "tecla ", fill: "rellené y envié " }[cmd] + (a.n || a.en || a.key || "");
=======
      const acts = /^(click|landed|type|key)$/.test(cmd);
      const fall = { click: "clic en ", landed: "clic en ", type: "escrito en ", key: "tecla " }[cmd] + (a.n || a.key || "");
>>>>>>> linux_1.5.0
      let stop = false;
      // an action that navigates kills the content script: the reply may never come (Firefox), so also watch the tab
      const nav = acts ? new Promise(res => { const iv = setInterval(() => { if (stop) { clearInterval(iv); } else if (navAt[t.id] >= t0) { clearInterval(iv); res({ _nav: true }); } }, 40); }) : null;
      try {
        r = await (acts ? Promise.race([toPage(t, { aura: cmd, ...a, _t0: t0 }), nav]) : toPage(t, { aura: cmd, ...a, _t0: t0 }));
        if (r && r._nav) r = { text: fall };
      } catch (e) {
        if (acts && navAt[t.id] >= t0) r = { text: fall };  // it navigated away
        else throw e;
      } finally { stop = true; }
<<<<<<< windows
      // a refusal / an ambiguity lists elements of THIS page by number: those numbers are now hers
      if (r && r.error) { if (r.doc && /^\d+ [a-z]/m.test(r.error)) docOf[t.id] = r.doc; throw new Error(r.error); }
      if (r && r.doc) docOf[t.id] = r.doc;
      const wait = cmd === "click" || (a.enter && (cmd === "type" || cmd === "fill")) || (cmd === "key" && /(^|\+)Enter$/.test(String(a.key)));
      if (wait) {
        const rd = await ready(t.id, t0, false, 7000, cmd === "click" ? 50 : 350);
        const out = { ...done(r, rd, r.text, true), tab: t.id };
        if (rd.dl) {  // the click started a download: its file, finished (Aura checks it on disk)
          const it = await lastDownload(t0, 15000);
          if (it && it.state === "complete") { out.text += " | descargado: " + it.filename + " (" + kb(it.fileSize || it.totalBytes) + ")"; out.path = it.filename; }
          else if (it) out.text += " | descarga sin terminar: " + (it.filename || it.url || "") + (it._err ? " (" + it._err + ")" : "");
        }
        return out;
      }
=======
      if (r && r.error && acts && navAt[t.id] >= t0) r = { text: fall };  // the page it was asked on is gone: it navigated
      if (r && r.error) {
        const e = String(r.error), gone = e.startsWith("gone: ");
        const v = gone ? await mirar({}, t.id, {}, true) : {};  // the number is old: here is the page with the new ones
        throw new Error(e.replace(/^gone: /, "") + (gone ? (v.view ? ". No hice nada. La página ahora:\n" + v.view : ": vuelve a leer") : ""));
      }
      const wait = cmd === "click" || cmd === "landed" || (cmd === "type" && a.enter) || (cmd === "key" && /(^|\+)Enter$/.test(String(a.key)));
      if (wait) {
        const rd = await ready(t.id, t0, false);
        const out = { ...done(r, rd, r.text, true), tab: t.id };
        if (rd.newTab) {  // it opened another tab: that is where he is now
          const [now] = await B.tabs.query({ active: true, windowId: t.windowId });
          if (now && now.id !== t.id) { await ready(now.id, t0, true, 5000); out.tab = now.id; return mirar(out, now.id, a, true); }
        }
        return mirar(out, t.id, a, rd.navigated);
      }
      if (acts) await ready(t.id, t0, false, 1200);  // suggestions and menus that appear while typing
>>>>>>> linux_1.5.0
      const t2 = await B.tabs.get(t.id).catch(() => t);
      r.tab = t.id; r.title = short(t2.title, 70);
      if (cmd !== "read") r.url = short(t2.url, 90);
      if (cmd === "read") return addFrames(t, r, a);
      return cmd === "avisos" ? r : mirar(r, t.id, cmd === "scroll" ? { ...a, _cap: 2200 } : a, false);
    }
    default: throw new Error("comando desconocido: " + cmd);
  }
}
