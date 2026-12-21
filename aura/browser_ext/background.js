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

function connect() {
  if (port) return;
  try {
    port = (globalThis.__auraConnect || (h => B.runtime.connectNative(h)))(HOST);  // __auraConnect: test builds only (browser_build --relay)
  } catch (e) { port = null; return; }
  port.onMessage.addListener(onMsg);
  port.onDisconnect.addListener(() => { void B.runtime.lastError; port = null; st.aura = false; paint(); setTimeout(connect, 3000); });
  port.postMessage({ type: "hello", version: B.runtime.getManifest().version, browser: guess(), ua: navigator.userAgent.slice(0, 160) });
}
B.runtime.onStartup.addListener(connect);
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
  if (m && m.auraStatus) { send({ ...st, now: Date.now() }); }
  else if (m && m.auraProbe) { send({ out: made >= m.t0 || dlAt >= m.t0 || (sender.tab && navAt[sender.tab.id] >= m.t0) }); }
  else if (m && m.auraOpen) {
    const op = sender && sender.tab ? { openerTabId: sender.tab.id, windowId: sender.tab.windowId, index: sender.tab.index + 1 } : {};
    B.tabs.create({ url: m.url, active: true, ...op }).then(t => send({ id: t.id }), e => send({ error: String(e) }));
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
  const loaded = async () => {
    while (Date.now() < end) {
      tab = await B.tabs.get(id).catch(() => null);
      if (!tab || tab.status === "complete") break;
      await sleep(80);
    }
  };
  await loaded();
  let s = {};
  const left = end - Date.now();
  if (tab && left > 0) {
    try { s = await Promise.race([toPage(tab, { aura: "settle", quiet: navigated ? 350 : 200, max: left, fast: !navigated }), sleep(left + 400).then(() => ({}))]) || {}; }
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
  const now = act && !rd.navigated && rd.added ? " | ahora: «" + rd.added + "»" : "";
  r.text = (extra || r.text || "") + verdict + now + " · lista en " + secs(rd.ms) + (rd.media ? " | " + rd.media : "");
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
    suggest({ filename: (w && w.dir ? w.dir + "/" : "") + (safe(w && w.name || base) || "descarga"), conflictAction: "uniquify" });
  });
} catch (e) { /* Firefox: the name comes from the url below */ }
async function kindOf(t, n) {
  try { const r = await toPage(t, { aura: "mediaurl", n }); return String(r && r.kind || ""); } catch (e) { return ""; }
}
async function download(a) {
  const t = await targetTab(a);
  let url = String(a.url || "").trim(), ct = "";
  const t0 = Date.now();
  if (!url) {
    if (a.n === undefined || a.n === null || a.n === "") throw new Error("falta n (de imagenes/leer/red) o url");
    if (String(a.via || "").toLowerCase() === "menu") return await viaMenu(t, a, t0);
    const r = await toPage(t, { aura: "mediaurl", n: a.n });
    if (r && r.menu) return await viaMenu(t, a, t0);  // a Drive folder, or a row without a file id: the page's own «Descargar»
    if (r && r.error) throw new Error(r.error);
    url = r.url;
  }
  url = driveUrl(url);
  if (!/^(https?|blob|data):/i.test(url)) throw new Error("solo http(s), blob o data");
  if (/\.(m3u8|mpd|m4s|ts)(\?|#|$)/i.test(url) || (/^blob:/i.test(url) && a.n !== undefined && /video|audio/i.test(await kindOf(t, a.n)))) {
    throw new Error("es un flujo de video en streaming (no un archivo): usa la herramienta medios con esta url de la pagina: " + (t.url || ""));
  }
  const hit = (net[t.id] || []).find(x => x.url === url); if (hit) ct = hit.ct;
  const viaPage = async () => {  // the page itself fetches it (its cookies, referer, blob: urls) and hands over the bytes
    const r = await toPage(t, { aura: "fetchdata", url });
    if (r && r.error) throw new Error(r.error);
    ct = r.type || ct; return r.data;
  };
  let src = url;
  if (/^blob:/i.test(url)) src = await viaPage();
  // default folder; `carpeta` or a path inside `nombre` ("Fotos/cara.png") only when the user asked for one
  const parts = String(a.nombre || "").split(/[\\/]+/).filter(Boolean).map(safe).filter(p => p && p !== "..");
  const given = parts.pop() || "";
  const dir = [...String(a.carpeta || "").split(/[\\/]+/).filter(Boolean).map(safe).filter(p => p && p !== ".."), ...parts].join("/");
  const named = !!given;
  let nm = safe(given || (hit && hit.name) || baseName(url) || "aura-" + Date.now());
  if (!/\.[a-z0-9]{2,5}$/i.test(nm) && (named || !B.downloads.onDeterminingFilename || src.startsWith("data:") || !wantServerName(src))) {
    nm += await extFor(src.startsWith("data:") ? "" : src, ct || (src.startsWith("data:") ? src.slice(5, src.indexOf(";")) : ""));
  }
  const start = async (u) => {
    const explicit = named || !B.downloads.onDeterminingFilename || u.startsWith("data:");
    let real = u;
    if (u.startsWith("data:") && typeof URL.createObjectURL === "function") {  // Firefox refuses data: here, takes our own blob:
      real = URL.createObjectURL(await (await fetch(u)).blob());
    }
    wantAura.set(real, { name: named ? nm : "", dir });
    try {
      return await waitDownload(await B.downloads.download({ url: real, conflictAction: "uniquify", saveAs: false,
        ...(explicit ? { filename: (dir ? dir + "/" : "") + nm } : {}) }), 25000);
    } finally { wantAura.delete(real); if (real !== u) setTimeout(() => URL.revokeObjectURL(real), 60000); }
  };
  let it;
  try { it = await start(src); }
  catch (e) {
    if (src.startsWith("data:")) throw e;
    it = await start(await viaPage());  // hotlink/cookie fallback: bytes fetched by the page
  }
  const size = it.fileSize || it.totalBytes || 0;
  return { text: "descargado: " + it.filename + " (" + kb(size) + ")", path: it.filename, size };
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
async function waitDownload(id, ms) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    const [it] = await B.downloads.search({ id });
    if (it && it.state === "complete") return it;
    if (it && it.state === "interrupted") throw new Error("la descarga se interrumpió: " + (it.error || ""));
    await sleep(150);
  }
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
      const ts = await B.tabs.query({});
      return ts.map(t => ({ id: t.id, w: t.windowId, title: short(t.title, 70), url: short(t.url, 90),
                            active: !!t.active, audible: !!t.audible }));
    }
    case "activate": {
      const t0 = Date.now();
      const t = await B.tabs.update((await targetTab(a)).id, { active: true });
      if (yes(a.al_frente)) await B.windows.update(t.windowId, { focused: true });  // only when he wants to see it
      const rd = await ready(t.id, t0, false);
      return done({ id: t.id }, rd, "pestaña activa");
    }
    case "open": {
      if (isSearch(a.url)) {
        const t0s = Date.now(), id = await searchTab(String(a.url).trim());
        return done({ id, reused: false }, await ready(id, t0s, true), "Busqué «" + short(String(a.url).trim(), 50) + "» en el buscador del navegador");
      }
      const url = okUrl(a.url), t0 = Date.now();
      const nueva = String(a.nueva === undefined ? "" : a.nueva).toLowerCase();
      if (nueva === "no" || nueva === "false" || a.nueva === false) {  // navigate the current tab in place
        const t = await targetTab(a); const u = await B.tabs.update(t.id, { url });
        return done({ id: u.id }, await ready(u.id, t0, true), "navegué esta pestaña", false);
      }
      if (!(nueva === "si" || nueva === "true" || a.nueva === true) && (a.tab === undefined || a.tab === "")) {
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
          // never take over a tab that shows something else (20/12 11:31: a search replaced the video he was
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
            return done({ id: t.id, reused: true }, rd,
              "Ya estaba abierta: fui a la pestaña «" + short(t.title, 40) + "»" + (go ? " y la llevé a la dirección pedida" : ""));
          }
        }
      }
      const t = await B.tabs.create({ url, active: true });
      mine.add(t.id);
      const rdn = await ready(t.id, t0, true), end = await B.tabs.get(t.id).catch(() => null);
      if (end && end.url && /^http/.test(end.url) && host(end.url) !== host(url)) {
        alias.set(host(url), host(end.url));
        // it led to a site that was already open at that very address: that tab, not a second one
        const twin = (await B.tabs.query({})).find(x => x.id !== t.id && x.url && sameUrl(x.url, end.url));
        if (twin && !specific(url) && !(nueva === "si" || nueva === "true" || a.nueva === true)) {
          await B.tabs.update(twin.id, { active: true }); await B.tabs.remove(t.id); mine.delete(t.id);
          if (yes(a.al_frente)) await B.windows.update(twin.windowId, { focused: true });
          return done({ id: twin.id, reused: true }, rdn, "Ya estaba abierta: fui a la pestaña «" + short(twin.title, 40) + "»");
        }
      }
      return done({ id: t.id, reused: false }, rdn, "Abrí una pestaña nueva");
    }
    case "images": {
      const t = await targetTab(a);
      const r = await toPage(t, { aura: "images", net: netList(t.id).filter(x => x.tipo === "imagen" || x.tipo === "video").slice(0, 40) });
      if (r && r.doc) docOf[t.id] = r.doc;
      return r;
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
    case "read": case "avisos": case "click": case "type": case "key": case "scroll": case "fill": {
      const t = await targetTab(a);
      const t0 = Date.now();
      if ((cmd === "read" || cmd === "avisos") && t.status === "loading") await ready(t.id, t0, true, 6000);
      if (a.n !== undefined && a.n !== null && a.n !== "" && cmd !== "read") a = { ...a, _doc: docOf[t.id] };
      let r;
      const acts = /^(click|type|key|fill)$/.test(cmd);
      if (cmd === "click" || cmd === "key" || (a.enter && (cmd === "type" || cmd === "fill"))) await arm(t, a);
      const fall = { click: "clic en ", type: "escrito en ", key: "tecla ", fill: "rellené y envié " }[cmd] + (a.n || a.en || a.key || "");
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
      const t2 = await B.tabs.get(t.id).catch(() => t);
      r.tab = t.id; r.title = short(t2.title, 70);
      if (cmd !== "read") r.url = short(t2.url, 90);
      return r;
    }
    default: throw new Error("comando desconocido: " + cmd);
  }
}
