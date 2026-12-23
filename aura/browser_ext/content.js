// Aura browser bridge: content script (isolated world). Numbered elements live in a WeakRef map.
// Numbers are stable for the life of the page (a later read gives the same element the same number); every reply
// carries the page's DOC id so the background can tell a number from another page (it navigated) apart.
(() => {
  if (window.__auraBridge) return;
  window.__auraBridge = true;
  const B = (typeof browser !== "undefined" && browser.runtime) ? browser : chrome;  // browser.* / chrome.* shim
<<<<<<< windows
  const DOC = Math.random().toString(36).slice(2, 10);
  const map = new Map();      // number -> WeakRef(element) | {url, k, ref?}
  const ids = new WeakMap();  // element -> number
  let next = 1;
=======
  // Brave's extension process dies now and then (downloading) and only its alarm, up to 30 s later, brings it back:
  // an open page notices at once and wakes it. More and more slowly if it does not hold; never again if it was updated.
  let espera = 100;
  const hilo = () => {
    const t0 = Date.now();
    try {
      B.runtime.connect({ name: "hilo" }).onDisconnect.addListener(() => {
        void B.runtime.lastError;
        espera = Date.now() - t0 > 5000 ? 100 : Math.min(espera * 2, 30000);
        setTimeout(hilo, espera);
      });
    } catch (e) { /* the extension was updated: this page keeps the old script */ }
  };
  if (window.top === window) hilo();
  let map = new Map();      // number -> WeakRef(element)
  let ids = new WeakMap();  // element -> number
  let next = 1, base = 0;   // base: 1000, 2000… in a frame inside the page (background.js says which)
  const desc = new Map();   // number -> {ro, nm}: what it was when it was told (a list recycles its rows)
  const shown = new Map();  // number -> its line, as last told
  let said = new Set(), lastDlg = "";
>>>>>>> linux_1.5.0
  const MAXEL = 55;

  const norm = s => (s || "").replace(/\s+/g, " ").trim();
  const cut = (s, n) => s.length > n ? s.slice(0, n - 1) + "…" : s;
  const fold = s => norm(s).toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const yes = v => /^(si|sí|true|1|yes|x|marcar|marcado|activar|on)$/i.test(String(v === undefined || v === null ? "" : v).trim());
  const no = v => /^(no|false|0|desmarcar|desmarcado|desactivar|off|quitar)$/i.test(String(v === undefined || v === null ? "" : v).trim());
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const winOf = el => (el && el.ownerDocument && el.ownerDocument.defaultView) || window;
  const cssOf = el => winOf(el).getComputedStyle(el);
  const isVisible = el => {
    if (!el.isConnected) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const cs = cssOf(el);
    return cs.visibility !== "hidden" && cs.display !== "none" && cs.opacity !== "0";
  };
  // the element's rect in the top page's viewport (same-origin iframes add their offset)
  function absRect(el) {
    const r = el.getBoundingClientRect();
    let left = r.left, top = r.top, w = winOf(el);
    for (let i = 0; i < 4 && w !== window && w.frameElement; i++) {
      const f = w.frameElement.getBoundingClientRect(); left += f.left; top += f.top; w = w.parent;
    }
    return { left, top, right: left + r.width, bottom: top + r.height, width: r.width, height: r.height };
  }
  const inView = r => r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth;
  // the parent across shadow roots and same-origin frames
  const up = x => x.parentNode || x.host || (x.nodeType === 9 && x.defaultView && x.defaultView.frameElement) || null;
  const within = (anc, el) => { for (let x = el, i = 0; x && i < 400; x = up(x), i++) if (x === anc) return true; return false; };

  // every root to search: the document, open (and closed: extension API) shadow roots, same-origin iframes
  let rootsCache = null;
  function closedRoot(el) {
    try {
      if (B.dom && B.dom.openOrClosedShadowRoot) return B.dom.openOrClosedShadowRoot(el);
      if (el.openOrClosedShadowRoot) return el.openOrClosedShadowRoot();
    } catch (e) { /* not a host */ }
    return null;
  }
  function roots() {
    if (rootsCache && Date.now() - rootsCache.t < 300) return rootsCache.list;
    const list = [document];
    const scan = (root, depth) => {
      const all = root.querySelectorAll("*");
      if (all.length > 25000) return;
      for (const el of all) {
        const sr = el.shadowRoot || (el.tagName.includes("-") ? closedRoot(el) : null);
        if (sr && depth < 8) { list.push(sr); scan(sr, depth + 1); }
        else if ((el.tagName === "IFRAME" || el.tagName === "FRAME") && depth < 3) {
          let d = null;
          try { d = el.contentDocument; } catch (e) { /* cross-origin */ }
          if (d && d.documentElement && isVisible(el)) { list.push(d); scan(d, depth + 1); }
        }
      }
    };
    try { scan(document, 0); } catch (e) { /* odd page: the document alone */ }
    rootsCache = { t: Date.now(), list };
    return list;
  }
  function deepAll(sel) {
    const out = [];
    for (const r of roots()) { try { for (const el of r.querySelectorAll(sel)) out.push(el); } catch (e) { /* ignore */ } }
    return out;
  }
  const byId = (el, id) => { const r = el.getRootNode && el.getRootNode(); return (r && r.getElementById ? r.getElementById(id) : null) || document.getElementById(id); };

  const SEL = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[contenteditable=""],[contenteditable=true],' +
    '[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[role=radio],[role=switch],[role=option],' +
    '[role=combobox],[role=textbox],[role=searchbox],[role=slider],[role=spinbutton],[onclick],[tabindex]:not([tabindex="-1"]),' +
    '[role=row][tabindex],[role=row][aria-selected],[role=treeitem],[role=gridcell][tabindex],[role=listitem][tabindex],tr[tabindex],[ondblclick]';
<<<<<<< windows
  const FIELD = 'input:not([type=hidden]):not([type=submit]):not([type=button]):not([type=reset]):not([type=image]),select,textarea,' +
    '[contenteditable=""],[contenteditable=true],[role=textbox],[role=searchbox],[role=combobox],[role=checkbox],[role=radio],' +
    '[role=switch],[role=spinbutton],[role=slider],[role=listbox],[role=radiogroup]';
  const DLG = 'dialog[open],[role=dialog],[role=alertdialog],[aria-modal=true]';

  // text right before a field that has no label of its own («Email» in a div, then the input)
  function nearText(el) {
    let x = el;
    for (let i = 0; i < 3 && x; i++, x = x.parentElement) {
      let s = x.previousElementSibling;
      for (let j = 0; j < 2 && s; j++, s = s.previousElementSibling) {
        if (s.querySelector && s.querySelector("input,select,textarea,button")) break;
        const t = norm(s.innerText || s.textContent || "");
        if (t && t.length <= 60) return t;
      }
      if (x.parentElement && x.parentElement.querySelectorAll("input,select,textarea").length > 1) break;
    }
    return "";
  }
  // own = only the element's own name (no row text): what matching by text compares
  function name(el, own) {
=======
  // ---- web components: their inside is a shadow tree that querySelectorAll, contains and closest do not cross
  const shadow = el => {
    if (el.shadowRoot) return el.shadowRoot;
    if (!el.tagName || !el.tagName.includes("-")) return null;
    try { return (typeof chrome !== "undefined" && chrome.dom && chrome.dom.openOrClosedShadowRoot ? chrome.dom.openOrClosedShadowRoot(el) : el.openOrClosedShadowRoot) || null; }
    catch (e) { return null; }
  };
  let rootsAt = 0, rootsL = [document];
  function roots() {
    if (performance.now() - rootsAt < 150) return rootsL;
    const out = [document];
    for (let i = 0; i < out.length && out.length < 500; i++)
      for (const el of out[i].querySelectorAll("*")) { const s = shadow(el); if (s) out.push(s); }
    rootsAt = performance.now();
    return rootsL = out;
  }
  const up = n => n.parentNode || n.host || null;
  const holds = (a, b) => { for (let n = b; n; n = up(n)) if (n === a) return true; return false; };
  const near = (el, sel) => { for (let n = el; n; n = up(n)) if (n.matches && n.matches(sel)) return n; return null; };
  function qall(sel, within) {
    const rs = roots(), out = [...(within || document).querySelectorAll(sel)];
    for (let i = 1; i < rs.length; i++) if (!within || holds(within, rs[i])) out.push(...rs[i].querySelectorAll(sel));
    return out;
  }
  function pointAt(x, y) {
    let e = document.elementFromPoint(x, y), s;
    while (e && (s = shadow(e))) { const i = s.elementFromPoint(x, y); if (!i || i === e) break; e = i; }
    return e;
  }
  function focused() {
    let e = document.activeElement, s;
    while (e && (s = shadow(e)) && s.activeElement) e = s.activeElement;
    return e || document.body;
  }
  // things made clickable only by a script (a div with a listener): the hand pointer is what tells a person
  function hands(within) {
    const out = []; let seen = 0;
    for (const el of qall("div,span,li,td,p,i,img,svg,label,h2,h3,h4", within)) {
      if (seen++ > 5000) break;
      const b = el.getBoundingClientRect();
      if (b.width < 8 || b.height < 8 || !inView(b) || b.width * b.height > 0.5 * innerWidth * innerHeight) continue;
      if (getComputedStyle(el).cursor !== "pointer") continue;
      const pa = el.parentElement;
      if (pa && getComputedStyle(pa).cursor === "pointer") continue;
      if (near(el, SEL) || el.querySelector(SEL)) continue;
      out.push(el);
    }
    return out;
  }
  const DLG = 'dialog[open],[role=dialog],[role=alertdialog],[aria-modal=true]';

  // the card of a control that its neighbour cards have too («Add to cart» under each product, «Delete» on each project):
  // the ancestor next to another one of its kind that holds a control saying the same. By structure: any layout or language
  function card(el) {
    const says = e => norm(e.getAttribute("aria-label") || e.textContent), me = says(el);
    for (let c = el, i = 0; i < 6 && c.parentElement && c.parentElement !== document.documentElement; i++, c = c.parentElement) {
      if (c === document.body) return null;
      for (const s of [c.nextElementSibling, c.previousElementSibling])
        if (s && s.tagName === c.tagName && (s.tagName !== el.tagName || s.childElementCount) && [...s.querySelectorAll(el.tagName)].slice(0, 12).some(e => says(e) === me)) return c;
    }
    return null;
  }
  function name(el) {
>>>>>>> linux_1.5.0
    let n = el.getAttribute("aria-label");
    if (!n) {
      const lb = el.getAttribute("aria-labelledby");
      if (lb) n = lb.split(/\s+/).map(i => byId(el, i)?.textContent || "").join(" ");
    }
    if (!n && el.labels && el.labels.length) {  // label text without the controls nested in it (select options...)
      const c = el.labels[0].cloneNode(true);
      c.querySelectorAll("select,input,textarea,button").forEach(x => x.remove());
      n = c.textContent;
    }
    if (!n && /^(FIELDSET)$/.test(el.tagName)) n = el.querySelector("legend")?.textContent || "";
    if (!n) n = el.tagName === "INPUT" && /^(button|submit|reset)$/i.test(el.type) ? el.value : "";
<<<<<<< windows
    const field = /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) || /^(textbox|searchbox|combobox|listbox|spinbutton|slider|radiogroup)$/.test(el.getAttribute("role") || "");
    if (!n && !field) n = el.innerText || el.textContent || "";
    if (!norm(n)) n = el.getAttribute("title") || el.getAttribute("alt") || el.querySelector?.("img[alt]")?.alt ||
      el.querySelector?.("svg title")?.textContent || el.getAttribute("placeholder") || el.getAttribute("aria-placeholder") ||
      (field ? nearText(el) : "") || el.getAttribute("name") || "";
=======
    if (!n) n = el.innerText || el.textContent || "";
    else if (/^(BUTTON|A|DIV|SPAN)$/.test(el.tagName) && /^(button|link)$/.test(role(el))) {
      // its label for screen readers may hide what he sees written on it: «Contact info» is the header with the NAME of the
      // open chat, and not seeing it she wrote to another person (WhatsApp)
      const v = norm(el.innerText || "");
      if (v.length > 1 && v.length <= 60 && /[\p{L}\p{N}]{2}/u.test(v) && !/^[a-z]+(_[a-z]+)*$/.test(v) && !fold(n).includes(fold(v)) && !fold(v).includes(fold(n))) n = cut(norm(n), 30) + " · " + v;
    }
    if (!norm(n)) n = el.getAttribute("title") || el.getAttribute("alt") || el.querySelector("img[alt]")?.alt ||
      el.querySelector("svg title")?.textContent || el.getAttribute("placeholder") || el.getAttribute("name") || "";
>>>>>>> linux_1.5.0
    n = norm(n);
    const ro = role(el), listy = /^(row|listitem|option|treeitem|gridcell)$/.test(ro);
    // a row of a list (a mail, a file): its end usually holds the time, which tells the newest one apart
<<<<<<< windows
    if (listy && n.length > 90) n = n.slice(0, 72) + " … " + n.slice(-14);
    else n = cut(n, listy ? 90 : 48);
    // a control repeated on every row of a table («Seleccionar fila», «Ver», «Más acciones») says nothing alone: its
    // row goes in its name, so each one is told apart and all are listed (Linux 20/12 20:16: she ticked the wrong row)
    if (!own && /^(checkbox|radio|switch|button|menuitem)$/.test(ro) && !/^(TD|TH)$/.test(el.tagName)) {  // a cell is the row itself
      const rt = rowText(el, n);
      if (rt) n = (n ? n + " · " : "") + rt;
=======
    if (n.length > 90 && /^(row|listitem|option|treeitem|gridcell)$/.test(role(el))) n = n.slice(0, 72) + " … " + n.slice(-14);
    else n = cut(n, /^(row|listitem|option|treeitem|gridcell)$/.test(role(el)) ? 90 : 48);
    // a control repeated on every row of a table («Seleccionar fila», «Más acciones») says nothing alone: add its
    // row, so each one is told apart (she ticked BidStimate for «My First Project», and repeated
    // names beyond two were not even listed)
    const ro = role(el);
    if (/^(checkbox|radio|switch|button|menuitem)$/.test(ro)) {
      const row = el.closest('tr,[role=row],li,[role=listitem]') || card(el);
      if (row && row !== el) {
        let rt = norm(row.innerText || "");
        if (n && rt.startsWith(n)) rt = norm(rt.slice(n.length));
        else if (n && rt.endsWith(n)) rt = norm(rt.slice(0, -n.length));
        if (rt && rt !== n) n = (n ? n + " · " : "") + cut(rt, 40);
      }
>>>>>>> linux_1.5.0
    }
    return n;
  }
  // the text of the table row / list item an element sits in, minus the element's own name (cached briefly: innerText
  // costs a layout and a read asks for many names)
  const rowCache = new WeakMap();
  function rowText(el, own) {
    const row = el.closest("tr,[role=row],li,[role=listitem]");
    if (!row || row === el) return "";
    let c = rowCache.get(row);
    if (!c || Date.now() - c.t > 400) { c = { t: Date.now(), s: norm(row.innerText || "") }; rowCache.set(row, c); }
    let rt = c.s;
    if (own) rt = norm(rt.split(own).join(" "));
    return rt && rt !== own ? cut(rt, 40) : "";
  }
  function role(el) {
    const r = el.getAttribute("role"), t = el.tagName;
    if (r) return r.split(/\s+/)[0];
    if (t === "A") return "link";
    if (t === "BUTTON" || t === "SUMMARY") return "button";
    if (t === "SELECT") return "select";
    if (t === "TR") return "row";
    if (t === "TEXTAREA") return "input";
    if (t === "INPUT") {
      const ty = (el.type || "text").toLowerCase();
      if (["checkbox", "radio"].includes(ty)) return ty;
      if (/^(button|submit|reset|image)$/.test(ty)) return "button";
      if (ty === "file") return "file";
      return "input";
    }
    if (el.isContentEditable) return "input";
    return "button";
  }
  function reg(el) {
    let n = ids.get(el);
    if (!n) { n = base + next++; ids.set(el, n); map.set(n, new WeakRef(el)); }
    return n;
  }
  // DOM facts that decide the approval risk (never the label words): pw/otp = secret field, pago = card field,
  // login/pago on a submit = it sends a form that has a password / card field
  const PW = 'input[type=password],input[autocomplete~=current-password],input[autocomplete~=new-password],input[autocomplete~=one-time-code]';
  const CC = '[autocomplete*="cc-"]';
  const SENS = /^(pw|otp|pago|login)$/;
  function facts(el) {
    const f = [], ac = (el.getAttribute("autocomplete") || "").toLowerCase();
    if (el.tagName === "INPUT" || el.tagName === "TEXTAREA") {
      const ty = (el.type || "").toLowerCase();
      if (ty === "password" || /(current|new)-password/.test(ac)) f.push("pw");
      if (/one-time-code/.test(ac)) f.push("otp");
      if (/(^|\s)cc-/.test(ac)) f.push("pago");
    }
    const sub = (el.tagName === "BUTTON" && (el.type === "submit" || !el.getAttribute("type"))) ||
                (el.tagName === "INPUT" && /^(submit|image)$/i.test(el.type));
    if (sub && el.form) {
      if (el.form.querySelector(PW)) f.push("login");
      if (el.form.querySelector(CC)) f.push("pago");
    }
    return f;
  }
  // a field whose value is never read back: password, one-time code, card data (also a plain text box named like one)
  const secret = el => el.type === "password" || facts(el).some(f => /^(pw|otp|pago)$/.test(f)) ||
    /cvv|cvc|csc\b|card.?num|cc.?num|security.?code/i.test((el.name || "") + " " + (el.id || ""));
  const formFacts = form => [...(form.querySelector(PW) ? ["login"] : []), ...(form.querySelector(CC) ? ["pago"] : [])];
  // rows/cells/items that are selected by one click and opened by a double click (file lists, tables, mail rows)
  const opensOnDbl = el => /^(row|gridcell|cell|option|treeitem|listitem|item)$/.test(role(el)) || el.hasAttribute("ondblclick") ||
    (el.tagName === "LI" && el.hasAttribute("tabindex")) || (el.hasAttribute("aria-selected") && !/^(tab|button|link)$/.test(role(el)));
<<<<<<< windows
  const TYPED = /^(email|number|date|datetime-local|time|month|week|tel|url|search|password|range|color)$/;
  function shownValue(el) {
    if (el.tagName === "SELECT") return [...el.selectedOptions].map(o => norm(o.text)).join(", ");
    if (el.value !== undefined && el.tagName !== "BUTTON") return el.value;
    if (el.isContentEditable) return el.textContent;
    return el.getAttribute("aria-valuetext") || el.getAttribute("aria-valuenow") || "";
=======
  const options = (el, cap) => {  // a list he would have to open to see: what can be chosen in it
    const o = [...el.options].map(x => cut(norm(x.text), 24)).filter(Boolean); let s = "", i = 0;
    for (; i < o.length && s.length + o[i].length < cap; i++) s += (s ? "|" : "") + o[i];
    return "{" + s + (i < o.length ? "|+" + (o.length - i) : "") + "}";
  };
  // what a control says of itself: a tick, a toggle or an unfolded section changes the page although nothing is drawn anew
  const stateOf = el => [el.checked, el.open, ...["aria-checked", "aria-pressed", "aria-expanded", "aria-selected"].map(k => el.getAttribute(k))].join();
  const ticked = el => /^(checkbox|radio)$/.test(el.type || "") ? el.checked : /^(checkbox|radio|switch|menuitemcheckbox|menuitemradio)$/.test(role(el)) && el.hasAttribute("aria-checked") ? el.getAttribute("aria-checked") === "true" : null;
  // whose panel a writing box is in: the heading above it («Marta» over the box of her chat). Without it «this chat» was a
  // guess, and ten messages went to the first one of the list
  function panel(el) {
    if (!(el.isContentEditable || el.tagName === "TEXTAREA" || role(el) === "textbox")) return "";
    for (let c = up(el), i = 0; c && i < 14 && c !== document.body && c !== document.documentElement; c = up(c), i++) {
      if (!c.querySelectorAll) continue;
      const hs = [...c.querySelectorAll("header,h1,h2,h3,h4,[role=heading],[role=banner]")].filter(h => !holds(h, el) && isVisible(h) && (h.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING));
      for (const h of hs) { const t = norm((h.innerText || "").split("\n").find(x => norm(x).length > 1)); if (t) return cut(t, 40); }
    }
    return "";
>>>>>>> linux_1.5.0
  }
  function line(el, tag) {
    const n = reg(el), ro = role(el);
    let s = n + " " + ro;
    if (el.tagName === "INPUT" && TYPED.test((el.type || "").toLowerCase()) && ro === "input") s += ":" + el.type.toLowerCase();
    const nm = name(el);
    desc.set(n, { ro, nm });
    if (nm) s += ' "' + nm + '"';
<<<<<<< windows
    let hid = "";
    if (/^(input|select|textbox|combobox|searchbox|spinbutton|slider)$/.test(ro)) {
      const v = shownValue(el);
      // a password, a code or a card value never leaves the page, not even when the field is of plain text; the mark
      // goes after the facts ([pw]...), which Aura reads from the part before « =»
      if (v && secret(el)) hid = " =(oculto)";
      else if (v) s += " =" + JSON.stringify(cut(norm(v), 30));
      if (el.tagName === "SELECT") s += " (" + el.options.length + " opciones)";
    }
    if (el.checked || el.getAttribute("aria-checked") === "true") s += " [x]";
=======
    if (ro === "input" || ro === "select" || ro === "textbox" || ro === "combobox") {
      const v = el.tagName === "SELECT" ? [...el.selectedOptions].map(o => o.text).join(", ") : el.value !== undefined ? el.value : (el.isContentEditable ? el.textContent : "");
      // a password, a code or a card value never leaves the page, not even when the field is of plain text
      if (v) s += facts(el).length || /cvv|cvc|card.?num/i.test((el.name || "") + " " + el.id) ? " =(oculto)" : " =" + JSON.stringify(cut(norm(v), 30));
      if (el.tagName === "SELECT") s += " " + options(el, 90);
    }
    const pn = panel(el); if (pn) s += " en «" + pn + "»";
    if (el.checked) s += " [x]";
>>>>>>> linux_1.5.0
    if (el.disabled || el.getAttribute("aria-disabled") === "true") s += " (off)";
    if (el.getAttribute("aria-selected") === "true" || el.getAttribute("aria-pressed") === "true" || el.getAttribute("aria-expanded") === "true") s += " [on]";
    if (el.required || el.getAttribute("aria-required") === "true") s += " [req]";
    for (const f of facts(el)) s += " [" + f + "]";
    if (opensOnDbl(el)) s += " [dbl]";
    return s + hid + (tag || "");
  }
<<<<<<< windows
  const openDialogs = () => deepAll(DLG).filter(isVisible);
=======
  const openDialogs = () => qall(DLG).filter(isVisible);
>>>>>>> linux_1.5.0
  // modal = the page behind it must not be touched: aria-modal / :modal, or a dialog that covers a good part of the view
  function isModal(d) {
    if (d.getAttribute("aria-modal") === "true") return true;
    try { if (d.matches(":modal")) return true; } catch (e) { /* old engines */ }
    const r = d.getBoundingClientRect();
    return r.width * r.height >= 0.2 * innerWidth * innerHeight && /^(fixed|absolute)$/.test(cssOf(d).position);
  }
  const dlgTitle = d => cut(norm(d.getAttribute("aria-label") || d.querySelector("h1,h2,h3,[role=heading]")?.textContent || ""), 60);
  const topDialog = () => { const dl = openDialogs(); return dl.length ? dl[dl.length - 1] : null; };

<<<<<<< windows
  // visible text in reading order: headings «## x», table rows «a | b | c», the rest joined
  const HEAD = "h1,h2,h3,h4,h5,h6,[role=heading]", ROW = "tr,[role=row]", CELL = "td,th,[role=cell],[role=gridcell],[role=columnheader],[role=rowheader]";
  const level = h => Number((/^H(\d)$/.exec(h.tagName) || [])[1] || h.getAttribute("aria-level") || 2);
  function textIn(root, cap, all) {
    const out = []; let len = 0, seen = 0, cur = "", head = null, row = null, cell = null;
    const flush = () => { const t = norm(cur); if (t && t !== "#") { out.push(t); len += t.length + 1; } cur = ""; };
    const okp = new Map();
    const docs = [root, ...roots().filter(r => r !== document && within(root, r.host || (r.defaultView && r.defaultView.frameElement) || r))];
    for (const r0 of docs) {
      const w = (r0.ownerDocument || r0).createTreeWalker(r0.body || r0, NodeFilter.SHOW_TEXT, {
        acceptNode: n => /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(n.parentElement?.tagName || "SCRIPT") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
      let n;
      while ((n = w.nextNode()) && len + cur.length < cap && seen++ < 8000) {
        const t = norm(n.nodeValue);
        if (t.length < 1 || (t.length < 2 && !/[\d$€%]/.test(t))) continue;
        const p = n.parentElement;
        let ok = okp.get(p);
        if (ok === undefined) { const rr = absRect(p); ok = rr.width > 0 && rr.height > 0 && (all || inView(rr)) && isVisible(p); okp.set(p, ok); }
        if (!ok) continue;
        const h = p.closest(HEAD), rw = h ? null : p.closest(ROW), c = rw ? p.closest(CELL) : null;
        if (h) {
          if (h !== head) { flush(); head = h; row = null; cur = "#".repeat(Math.min(level(h), 4)) + " "; }
        } else if (rw) {
          if (rw !== row) { flush(); row = rw; head = null; cell = c; }
          else if (c !== cell) { cur += " | "; cell = c; }
        } else if (head || row) { flush(); head = row = null; }
        cur += t + " ";
      }
      flush();
    }
    return cut(out.join("\n"), cap);
=======
  function segs(root, cap) {
    const out = []; let len = 0, seen = 0;
    const okp = new Map();
    for (const rt of [root, ...roots().slice(1).filter(x => holds(root, x))]) {
      const w = document.createTreeWalker(rt, NodeFilter.SHOW_TEXT, {
        acceptNode: n => /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(n.parentElement?.tagName || (rt === root ? "SCRIPT" : "")) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
      let n;
      while ((n = w.nextNode()) && len < cap && seen++ < 6000) {
        const t = norm(n.nodeValue);
        if (t.length < 2) continue;
        const p = n.parentElement || rt.host;
        let ok = okp.get(p);
        if (ok === undefined) { const r = p.getBoundingClientRect(); ok = r.width > 0 && r.height > 0 && inView(r) && isVisible(p); okp.set(p, ok); }
        if (!ok) continue;
        out.push(t); len += t.length + 1;
      }
    }
    return out;
>>>>>>> linux_1.5.0
  }

  const NAMED = /^(input|select|textbox|combobox|checkbox|radio|switch|slider|searchbox|file|spinbutton)$/;
  // viewport order: row by row (10 px rows), left to right
  const byView = (a, b) => (Math.round(a.r.top / 10) - Math.round(b.r.top / 10)) || (a.r.left - b.r.left);

  // numbered lines for a list of elements; icons without a name and repeated lines are dropped
<<<<<<< windows
  function lines(els, tag, budget, max) {
    const seen = new Map(), out = [], cnt = new Map(); let used = 0;
    for (const el of els.slice(0, 200)) { const k = name(el); if (k) cnt.set(k, (cnt.get(k) || 0) + 1); }
=======
  function lines(els, tag, budget) {
    const seen = new Map(), out = [], inc = new Set(); let used = 0;
>>>>>>> linux_1.5.0
    for (const el of els) {
      if (out.length >= (max || MAXEL)) break;
      const ro = role(el), nm = name(el);
      if (!nm && !NAMED.test(ro)) continue;
      const cx = nm && cnt.get(nm) > 1 ? ctx(el) : "";  // two «Ver»: say which row each is in
      const k = ro + "|" + nm + cx;  // told apart by their row: every row's one is listed
      if (nm && (seen.get(k) || 0) >= 2) continue;
      seen.set(k, (seen.get(k) || 0) + 1);
      const ln = line(el, tag) + cx;
      if (used + ln.length + 1 > budget) break;
      out.push(ln); used += ln.length + 1; inc.add(el);
    }
    // a field to write in is never left out by the cap: at the bottom of a long page (a chat's message box under
    // dozens of messages and chats) it is the one most needed (WhatsApp: no message box in the reading,
    // so she clicked messages and chats looking for it, replied in threads and wrote in other people's chats)
    let extra = 0;
    for (const el of els) {
      if (extra >= 4) break;
      if (inc.has(el) || !isField(el) || el.disabled) continue;
      const ln = line(el, tag);
      out.push(ln); used += ln.length + 1; extra++;
    }
    return { out, used };
  }

<<<<<<< windows
  const controlsOf = d => deepAll(SEL).filter(el => within(d, el) && isVisible(el)).map(el => ({ el, r: absRect(el) })).sort(byView).map(x => x.el);

  function read(a) {
    if (a.en) return find(a);
    const top = topDialog();
=======
  function controlsOf(d) {
    return [...qall(SEL, d), ...hands(d)].filter(isVisible).map(el => ({ el, r: el.getBoundingClientRect() })).sort(byView).map(x => x.el);
  }

  const num = ln => Number(/^\d+/.exec(ln)[0]);
  const forget = () => { map = new Map(); ids = new WeakMap(); next = 1; desc.clear(); shown.clear(); said = new Set(); };
  // the page as it is now. cap: characters for controls and for text
  function compose(capC, capT) {
    rootsAt = 0;
    const dl = openDialogs();
    const top = dl.length ? dl[dl.length - 1] : null;
>>>>>>> linux_1.5.0
    const modal = !!top && isModal(top);
    const sy = scrollY, mh = document.documentElement.scrollHeight;
    const c = { top, dlg: top ? "DIALOGO abierto: " + dlgTitle(top) : "", ctl: [], notes: [], segs: [] };
    c.head = (document.title ? cut(norm(document.title), 80) : "") + " | " + location.host + location.pathname.slice(0, 50) +
      " | scroll " + Math.round(100 * (sy + innerHeight) / Math.max(mh, 1)) + "%";
    let used = c.head.length;
    if (top) {
      const d = lines(controlsOf(top), " @dialogo", Math.min(1800, capC));
      c.ctl.push(...d.out); used += d.used + 30;
    }
<<<<<<< windows
    let bg = [], offscreen = 0;
    for (const el of deepAll(SEL)) {
      if (!isVisible(el) || el.closest("[inert]") || (top && within(top, el))) continue;
      const r = absRect(el);
=======
    const bg = []; let offscreen = 0;
    c.frames = [];
    for (const el of qall(SEL)) {
      if (!isVisible(el) || near(el, "[inert]") || (top && holds(top, el))) continue;
      const r = el.getBoundingClientRect();
>>>>>>> linux_1.5.0
      if (inView(r)) bg.push({ el, r }); else offscreen++;
    }
    if (modal) {
      c.notes.push("FONDO inerte: " + bg.length + " controles tapados por el dialogo; no los pulses. Usa los del dialogo (Escape lo cierra).");
      used += 110;
    } else {
      for (const el of hands()) if (!top || !holds(top, el)) bg.push({ el, r: el.getBoundingClientRect() });
      bg.sort(byView);
<<<<<<< windows
      const b = lines(bg.map(x => x.el), "", 2700 - used);
      L.push(...b.out); used += b.used;
      if (offscreen) L.push("(+" + offscreen + " fuera de pantalla: desplaza o leer en=texto)");
=======
      const b = lines(bg.map(x => x.el), "", capC - used);
      c.ctl.push(...b.out); used += b.used;
      if (offscreen) c.notes.push("(+" + offscreen + " fuera de pantalla: desplaza)");
>>>>>>> linux_1.5.0
    }
    // pages inside the page: background.js reads the big ones and the ones in a dialog or a form
    for (const f of qall("iframe")) {
      const r = f.getBoundingClientRect();
      if (!isVisible(f) || !inView(r) || (modal && !holds(top, f))) continue;
      if (r.width * r.height >= 0.08 * innerWidth * innerHeight || (r.width > 120 && r.height > 24 && (near(f, "form") || near(f, DLG))))
        c.frames.push({ w: Math.round(f.clientWidth), h: Math.round(f.clientHeight), url: f.src || "" });
    }
    const room = Math.min(capC + 1100 - used - 40, capT);
    if (room > 150) c.segs = segs(top || document.querySelector("main,[role=main]") || document.body, room);
    c.room = room;
    return c;
  }
  function read(a) {
    if (a && a.base) base = a.base;
    if (next > 850) forget(); else shown.clear();  // a number stays with its element from one reading to the next
    const c = compose(a && a.capC || 2700, a && a.capT || 1300);
    const L = [c.head];
    if (c.dlg) L.push(c.dlg);
    L.push(...c.ctl, ...c.notes);
    if (c.segs.length) L.push("TEXTO: " + cut(c.segs.join(" "), c.room));
    for (const ln of c.ctl) shown.set(num(ln), ln);
    said = new Set(c.segs); lastDlg = c.dlg;
    return { text: L.join("\n"), full: true, frames: c.frames };
  }
  // after an action: only what is new or changed; the whole page when it is another one or a dialog opened or closed
  function view(a) {
    if (a.base) base = a.base;
    if (a.full || !shown.size || next > 900) return read({ capC: 2100, capT: 800, ...a });
    const c = compose(2700, 1300);
    const news = c.ctl.filter(ln => shown.get(num(ln)) !== ln);
    if (c.dlg !== lastDlg || (c.ctl.length > 6 && news.length > 0.6 * c.ctl.length)) return read({ capC: 2100, capT: 800, ...a });
    const L = []; let used = 0, left = 0;
    for (const ln of news) {
      if (used + ln.length > (a.cap || 900)) { left++; continue; }
      L.push(ln); used += ln.length + 1; shown.set(num(ln), ln);
    }
    if (left) L.push("(+" + left + " cambios más: leer)");
    const fresh = c.segs.filter(x => !said.has(x));
    said = new Set(c.segs);
    if (fresh.length) L.push("TEXTO nuevo: " + cut(fresh.join(" "), 450));
    return { text: L.join("\n"), full: false, frames: [] };
  }

<<<<<<< windows
  // ---- finding by visible text or label (anywhere on the page, not only on screen)
  // q as a whole word (a boundary is only asked where q itself starts/ends with a letter or digit: «rx:» matches «rx:bogota»)
  const wordRx = q => new RegExp((/^[a-z0-9]/.test(q) ? "(^|[^a-z0-9])" : "") + q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") +
    (/[a-z0-9]$/.test(q) ? "($|[^a-z0-9])" : ""));
  function score(el, q, rx) {
    const own = name(el, true), full = name(el);
    if (full !== own) {  // «Ver · Plan Pro» copied from leer: that one; the row's text alone does not pick its buttons
      const f = fold(full);
      if (f === q) return 100;
      if (f.startsWith(q) && q.length > fold(own).length) return 85;
    }
    const alts = [own];
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) alts.push(el.getAttribute("placeholder") || "", el.getAttribute("name") || "", el.id || "", nearText(el));
    else if (el.tagName === "BUTTON" || el.tagName === "A") alts.push(el.getAttribute("title") || "");
    let best = 0;
    alts.forEach((s, i) => {
      const f = fold(s); if (!f) return;
      const pen = i ? 5 : 0;
      const v = f === q ? 100 : f.startsWith(q) && rx.test(f) ? 85 : rx.test(f) ? 70 : f.includes(q) ? 45 : 0;
      if (v) best = Math.max(best, v - pen);
    });
    return best;
  }
  // where an element sits, for telling apart two with the same name: its row / item / section, minus its own text
  const ctx = el => {
    if (name(el) !== name(el, true)) return "";  // its name already says its row
    const c = el.closest("tr,[role=row],li,article,fieldset,form,section"), nm = name(el);
    const t = c ? cut(norm(norm(c.innerText || "").split(nm).join(" ")), 36) : "";
    return t ? " (en: " + t + ")" : "";
  };
  // kind: click | campo | archivo | any. -> the best element, or an error that lists the candidates (with numbers)
  function best(text, kind) {
    const q = fold(text), rx = wordRx(q);
    if (!q) throw new Error("en vacío");
    const top = topDialog(), modal = top && isModal(top);
    let pool = kind === "campo" ? deepAll(FIELD) : kind === "archivo" ? deepAll("input[type=file]") : deepAll(SEL);
    if (kind === "campo") pool = pool.concat(deepAll("fieldset"));
    let hits = [];
    for (const el of pool) {
      const vis = isVisible(el);
      if (!vis && kind !== "archivo") continue;
      if (modal && !within(top, el)) continue;
      if (el.closest("[inert]")) continue;
      const s = score(el, q, rx);
      if (s) hits.push({ el, s: s + (inView(absRect(el)) ? 3 : 0) + (el.disabled ? -10 : 0) });
    }
    if (!hits.length && kind !== "archivo") {  // plain text that reacts to clicks without being a control
      for (const r of roots()) {
        const w = (r.ownerDocument || r).createTreeWalker(r.body || r, NodeFilter.SHOW_TEXT);
        let n, k = 0;
        while ((n = w.nextNode()) && k++ < 20000) {
          const f = fold(n.nodeValue);
          if (!f || !(f === q || rx.test(f)) || f.length > q.length + 40) continue;
          let el = n.parentElement;
          if (!el || !isVisible(el) || (modal && !within(top, el))) continue;
          const c = el.closest(kind === "campo" ? "label" : SEL);
          if (kind === "campo") { const ctl = c && (c.control || c.querySelector(FIELD)); if (ctl) hits.push({ el: ctl, s: 50 }); continue; }
          hits.push({ el: c || el, s: f === q ? 40 : 30 });
        }
      }
    }
    if (!hits.length) throw new Error("no encuentro «" + text + "» en la página" + (kind === "campo" ? " (ningún campo con esa etiqueta)" : "") + ": lee para ver qué hay");
    hits.sort((a, b) => b.s - a.s);
    const uniq = []; for (const h of hits) if (!uniq.some(u => u.el === h.el || within(u.el, h.el))) uniq.push(h);
    const top1 = uniq[0], same = uniq.filter(h => h.s >= top1.s - 5);  // the in-view bonus never breaks a tie
    if (same.length > 1 && !(top1.s >= 100 && same.filter(h => h.s >= 100).length === 1)) {
      throw new Error("«" + text + "» coincide con " + same.length + ": usa n.\n" + same.slice(0, 6).map(h => line(h.el) + ctx(h.el)).join("\n"));
    }
    return top1.el;
  }
  // leer en=: matching controls and text anywhere on the page; waits up to 8 s for it to appear
  async function find(a) {
    const until = Date.now() + Math.min(Number(a.espera) || 8000, 15000);
    let r;
    for (;;) { r = search(a.en); if (r.hits || Date.now() > until) break; await sleep(150); }
    if (!r.hits) r.text = (document.title ? cut(norm(document.title), 60) + " | " : "") + "«" + a.en + "» no aparece en la página (esperé " + Math.round((Date.now() - (until - Math.min(Number(a.espera) || 8000, 15000))) / 1000) + " s)";
    return r;
  }
  function search(text) {
    const q = fold(text), rx = wordRx(q);
    if (!q) return { text: "en vacío", hits: 0 };
    const top = topDialog(), modal = top && isModal(top);
    const ctl = deepAll(SEL).filter(el => isVisible(el) && !(modal && !within(top, el)))
      .map(el => ({ el, s: score(el, q, rx), r: absRect(el) })).filter(x => x.s >= 45)
      .sort((a, b) => (b.s - a.s) || byView(a, b)).map(x => x.el);
    const L = [(document.title ? cut(norm(document.title), 60) : "") + " | busca «" + cut(text, 40) + "»"];
    const ls = lines(ctl, "", 1200, 12).out;
    L.push(...ls);
    const snips = [], rows = new Set();
    for (const r of roots()) {
      const w = (r.ownerDocument || r).createTreeWalker(r.body || r, NodeFilter.SHOW_TEXT, {
        acceptNode: n => /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(n.parentElement?.tagName || "SCRIPT") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
      let n, k = 0;
      while ((n = w.nextNode()) && snips.length < 6 && k++ < 30000) {
        const f = fold(n.nodeValue);
        if (!f.includes(q) || !rx.test(f)) continue;
        const p = n.parentElement;
        if (!p || !isVisible(p) || (modal && !within(top, p)) || p.closest("a,button,[role=button],[role=link]") && ls.length) continue;
        const rw = p.closest(ROW);
        if (rw) {
          if (rows.has(rw)) continue;
          rows.add(rw);
          const t = rw.closest("table,[role=table],[role=grid]");
          const hd = t && t.querySelector("thead tr,tr:has(th),[role=row]:has([role=columnheader])");
          const cells = r2 => [...r2.querySelectorAll(CELL)].map(c => cut(norm(c.innerText || c.textContent), 40)).join(" | ");
          snips.push((hd && hd !== rw && !snips.some(s => s.startsWith("tabla: " + cells(hd))) ? "tabla: " + cells(hd) + "\n" : "") + cells(rw));
          continue;
        }
        const blk = p.closest("p,li,dd,dt,td,h1,h2,h3,h4,h5,h6,label,div,section") || p;
        const hd = blk.closest("section,article")?.querySelector(HEAD);
        let t = norm(blk.innerText || blk.textContent || "");
        const i = fold(t).indexOf(q);
        if (t.length > 160) t = (i > 60 ? "…" : "") + t.slice(Math.max(0, i - 60), i + 100) + "…";
        const s = (hd && !within(hd, p) ? "[" + cut(norm(hd.innerText), 30) + "] " : "") + t;
        if (!snips.includes(s)) snips.push(s);
      }
    }
    if (snips.length) L.push("TEXTO:\n" + snips.join("\n"));
    return { text: cut(L.join("\n"), 2600), hits: ls.length + snips.length };
  }

  // ---- which element an action is for: n (from a read) or en (visible text / label)
  function byNum(a) {
    if (a._doc && a._doc !== DOC) throw new Error("la página es otra desde tu lectura (navegó o se recargó): lee de nuevo o usa en=texto");
    const n = Number(a.n);
    const v = map.get(n), el = v ? (v.deref ? v.deref() : v.ref && v.ref.deref()) : null;
    if (!el || !el.isConnected) throw new Error("elemento " + n + " ya no existe: vuelve a leer");
    return el;
  }
  // sensitive elements (password, card, login/payment submit) are only touched when Aura already knew it (its approval
  // depends on it): otherwise the reply carries the element's line and she repeats the call with n
  function target(a, kind) {
    let el, note = "";
    if (a.n !== undefined && a.n !== null && a.n !== "") {
      el = byNum(a);
      if (a._lab !== undefined && a._lab !== null && a._lab !== name(el)) {
        if (a._role && a._role !== role(el)) throw new Error("el elemento " + a.n + " ya no es «" + a._lab + "», ahora es:\n" + line(el) + "\nlee de nuevo");
        note = " (ahora se llama «" + name(el) + "»)";
      }
    } else if (a.en) el = best(a.en, kind);
    else throw new Error("falta n (de leer) o en (texto visible o etiqueta)");
    const known = String(a._known || "").split(",");
    const sens = facts(el).filter(f => SENS.test(f) && !known.includes(f));
    if (sens.length) throw new Error("es un dato sensible (" + sens.join(", ") + "): repite con su n para pedir permiso.\n" + line(el));
    return { el, note };
  }

=======
  const fold = s => norm(String(s || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[“”"'«»‹›.,:;!¡¿?()\[\]…]/g, " "));
  // «Delete · Project A» and «Delete · Project B» are two things although they begin alike
  const same = (x, y) => {
    if (fold(x).slice(0, 24) !== fold(y).slice(0, 24)) return false;
    const [p, q] = [x, y].map(s => String(s || "").split(" · ").slice(1).join(" "));
    return !p || !q || fold(p).slice(0, 16) === fold(q).slice(0, 16);
  };
  const ROWISH = /^(row|listitem|option|treeitem|gridcell|link|menuitem|tab)$/;
  // the element of a number. A page draws itself again (new nodes, recycled rows): the number follows the thing it
  // named when it was told (`esp`: the name the caller knows), and never lands on something else
  function byNum(a) {
    const n = Number(a.n), v = map.get(n), d0 = desc.get(n);
    const el = v ? (v.deref ? v.deref() : v.ref && v.ref.deref()) : null;
    const live = !!el && el.isConnected;
    const d = a.esp !== undefined && a.esp !== null && (!d0 || !same(d0.nm, a.esp)) ? { nm: a.esp, ro: d0 && !live ? d0.ro : "", other: true } : d0;
    if (live && !(d && d.other) && (!d || !d.nm || same(name(el), d.nm))) return el;
    if (d && d.nm) {
      const alike = qall(SEL).filter(e => e !== el && isVisible(e) && (!d.ro || role(e) === d.ro) && same(name(e), d.nm));
      if (alike.length === 1 && !(d.other && facts(alike[0]).length)) {
        if (el) ids.delete(el);
        map.set(n, new WeakRef(alike[0])); ids.set(alike[0], n); desc.set(n, { ro: role(alike[0]), nm: name(alike[0]) });
        return alike[0];
      }
      if (live && (d.other || ROWISH.test(d.ro))) throw new Error("gone: el " + n + " ya no es «" + cut(d.nm, 40) + "», ahora es «" + cut(name(el), 40) + "»");
    }
    if (live) return el;
    throw new Error("gone: el elemento " + n + (d && d.nm ? " («" + cut(d.nm, 40) + "»)" : "") + " ya no existe");
  }
  // an element by what it says on screen: {n, line} when only one fits, else the ones that could be
  function find(a) {
    const q = fold(a.q), field = a.para === "escribir", toks = q.split(" ").filter(Boolean);
    if (!q) return { cands: [] };
    const dl = openDialogs(), top = dl.length ? dl[dl.length - 1] : null, only = top && isModal(top) ? top : undefined;
    const score = t => { const f = fold(t); return !f ? 0 : f === q ? 100 : (" " + f + " ").includes(" " + q + " ") ? (f.startsWith(q) ? 80 : 60)
      : toks.length > 1 && toks.every(k => f.includes(k)) ? 40 : f.startsWith(q) ? 30 : 0; };
    let c = [];
    for (const el of [...qall(SEL, only), ...hands(only)]) {
      if (near(el, "[inert]") || !isVisible(el) || (field && !isField(el))) continue;
      const k = Math.max(score(name(el)), ...["placeholder", "title", "aria-label", "name", "value"].map(x => score(el.getAttribute(x))));
      if (k) c.push({ el, k: k + (inView(el.getBoundingClientRect()) ? 5 : 0) + (el.disabled ? -8 : 0) });
    }
    if (field && !c.length) {  // the words next to a field that has no name of its own
      for (const el of qall(SEL, only)) if (isField(el) && isVisible(el)) {
        const box = el.closest("label,fieldset,li,tr,div"), k = box ? score(cut(norm(box.innerText || ""), 80)) : 0;
        if (k) c.push({ el, k: k - 20 });
      }
    }
    if (!field && !c.some(x => x.k >= 60)) {  // plain text that is not marked as a control
      const all = roots().flatMap(r => [...r.querySelectorAll("div,span,li,p,td,h1,h2,h3,h4,a,label")]);
      for (const el of all.slice(0, 12000)) if (el.childElementCount === 0 && fold(el.textContent) === q && isVisible(el) && (!only || holds(only, el))) c.push({ el, k: 50 });
    }
    if (!field && !c.some(x => x.k >= 60)) {  // the option of a closed list: chosen in it
      const o = qall("select", only).filter(isVisible).flatMap(el => [...el.options].filter(x => fold(x.text) === q).map(x => ({ el, t: norm(x.text) })));
      if (o.length === 1) { const ln = line(o[0].el, ""); shown.set(num(ln), ln); return { n: num(ln), line: ln, opcion: o[0].t }; }
    }
    c.sort((x, y) => y.k - x.k);
    c = c.filter((x, i) => !c.some((y, j) => j !== i && y.k >= x.k && y.el !== x.el && holds(x.el, y.el) && score(name(y.el)) === score(name(x.el))));
    const best = c.filter(x => x.k === (c[0] || {}).k);
    if (best.length === 1) { const ln = line(best[0].el, ""); shown.set(num(ln), ln); return { n: num(ln), line: ln }; }
    return { cands: c.slice(0, 6).map(x => line(x.el, "")) };
  }
  // is this text (or element) on screen now?
  function seen(a) {
    const q = fold(a.q);
    return { yes: qall(SEL).some(e => isVisible(e) && fold(name(e)).includes(q)) || fold(segs(document.body, 40000).join(" ")).includes(q) };
  }
  // the clocks of a page nobody sees tick once a second (every wait of 40 ms became 1 s): there the extension counts the time
  const sleep = ms => new Promise(r => {
    setTimeout(r, ms);
    if (document.hidden) try { B.runtime.sendMessage({ auraEspera: Math.max(ms, 1) }).then(r, () => {}); } catch (e) { /* the page's own clock */ }
  });
>>>>>>> linux_1.5.0
  function fire(el, type, init, C, bubbles) {
    el.dispatchEvent(new (C || MouseEvent)(type, { bubbles: bubbles !== false, cancelable: true, composed: true, view: winOf(el), ...init }));
  }
  function center(el) {
    const r = el.getBoundingClientRect(), w = winOf(el);
    return [Math.round(Math.min(Math.max(r.left + r.width / 2, 1), w.innerWidth - 1)),
            Math.round(Math.min(Math.max(r.top + r.height / 2, 1), w.innerHeight - 1))];
  }
  const pointAt = (el, x, y) => { const r = el.getRootNode && el.getRootNode(); try { return (r && r.elementFromPoint ? r : el.ownerDocument).elementFromPoint(x, y); } catch (e) { return null; } };
  // the modal (if any) that keeps this element from receiving the click
  function blockedBy(el) {
<<<<<<< windows
    const top = topDialog();
    if (top && !within(top, el) && isModal(top)) return top;
    const [x, y] = center(el), h = pointAt(el, x, y);
    if (h && !(within(el, h) || within(h, el))) {
      const d = h.closest(DLG);
      if (d && !within(d, el)) return d;
=======
    const dl = openDialogs();
    const top = dl.length ? dl[dl.length - 1] : null;
    if (top && !holds(top, el) && isModal(top)) return top;
    const [x, y] = center(el), h = pointAt(x, y);
    if (h && !(holds(el, h) || holds(h, el))) {
      const d = near(h, DLG);
      if (d && !holds(d, el)) return d;
>>>>>>> linux_1.5.0
    }
    return null;
  }
  async function realClick(el, double, mode) {
    el.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
    const blk = blockedBy(el);
    if (blk) {
      const ctl = lines(controlsOf(blk), " @dialogo", 700).out;
      throw new Error('"' + name(el) + '" esta tapado por el dialogo "' + dlgTitle(blk) + '" (el fondo esta inerte). ' +
        "Pulsa uno de sus botones: " + (ctl.join("; ") || "ninguno (prueba Escape)"));
    }
    const [x, y] = center(el);
<<<<<<< windows
    let t = pointAt(el, x, y);
    if (!t || !(within(el, t) || within(t, el))) t = el;
=======
    let t = pointAt(x, y);
    if (!t || !(holds(el, t) || holds(t, el))) t = el;
>>>>>>> linux_1.5.0
    const base = { clientX: x, clientY: y, screenX: x, screenY: y, button: 0, pointerId: 1, pointerType: "mouse", isPrimary: true };
    // hover first: menus and players that only react to the pointer arriving
    fire(t, "pointerover", base, PointerEvent); fire(t, "pointerenter", base, PointerEvent, false);
    fire(t, "mouseover", base); fire(t, "mouseenter", base, MouseEvent, false);
    fire(t, "pointermove", base, PointerEvent); fire(t, "mousemove", base);
    if (mode === "encima") return;  // only the pointer over it: menus that open by themselves
    await sleep(30);
    if (mode === "derecho") {
      const b2 = { ...base, button: 2, buttons: 2 };
      fire(t, "pointerdown", b2, PointerEvent); fire(t, "mousedown", b2);
      fire(t, "pointerup", { ...b2, buttons: 0 }, PointerEvent); fire(t, "mouseup", { ...b2, buttons: 0 }); fire(t, "contextmenu", { ...b2, buttons: 0 });
      return;
    }
    fire(t, "pointerdown", { ...base, buttons: 1 }, PointerEvent);
    fire(t, "mousedown", { ...base, buttons: 1 });
    try { el.focus({ preventScroll: true }); } catch (e) { /* not focusable */ }
    if (!document.hasFocus() && el.ownerDocument.activeElement === el) {  // the window is not in front (we never raise it): focus events do not fire by themselves
      el.dispatchEvent(new FocusEvent("focus", { bubbles: false, composed: true })); el.dispatchEvent(new FocusEvent("focusin", { bubbles: true, composed: true }));
    }
    fire(t, "pointerup", base, PointerEvent); fire(t, "mouseup", base);
    fire(t, "click", { ...base, detail: 1 });
    if (double) {  // the second press of a double click: down/up/click(detail 2) then dblclick
      await sleep(40);
      fire(t, "pointerdown", { ...base, buttons: 1 }, PointerEvent); fire(t, "mousedown", { ...base, buttons: 1, detail: 2 });
      fire(t, "pointerup", base, PointerEvent); fire(t, "mouseup", { ...base, detail: 2 });
      fire(t, "click", { ...base, detail: 2 }); fire(t, "dblclick", { ...base, detail: 2 });
    }
  }
  const outside = t0 => new Promise(ok => {  // a new tab / download / navigation started by the browser since t0?
    try { B.runtime.sendMessage({ auraProbe: true, t0 }).then(r => ok(!!(r && r.out)), () => ok(false)); } catch (e) { ok(false); }
  });
  function pressOn(el, key) {  // Enter on the focused element: opens the selected row
    try { el.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
<<<<<<< windows
    pressKey(el.ownerDocument.activeElement || el, key);
  }

  // ---- what the page's own alert/confirm/prompt/window.open did during an action (the background hooks them in the
  // page's world only while Aura acts: see hookPage in background.js)
  const hookLog = [];
  document.addEventListener("__aura_hook", e => { try { hookLog.push(JSON.parse(e.detail)); } catch (x) { /* ignore */ } });
  async function hookNotes(from, a) {
    const out = [];
    for (const h of hookLog.splice(from)) {
      const m = "«" + cut(norm(h.msg || ""), 80) + "»";
      if (h.k === "alert") out.push("la página avisó " + m + " (aceptado)");
      else if (h.k === "confirm") out.push("la página preguntó " + m + ": respondí " + (h.r ? "Aceptar" : "Cancelar") + (h.r || a.dialogo ? "" : " (para aceptar: dialogo=aceptar)"));
      else if (h.k === "prompt") out.push("la página pidió " + m + ": " + (h.r === null ? "cancelé (respuesta: dialogo=texto)" : "respondí «" + cut(h.r, 40) + "»"));
      else if (h.k === "open" && h.url) {  // a pop-up the browser blocked (no real gesture): the browser opens it as a tab
        let r = null;
        try { r = await B.runtime.sendMessage({ auraOpen: true, url: h.url }); } catch (e) { /* ignore */ }
        out.push(r && r.id ? "abrió una ventana emergente: la abrí en una pestaña nueva" : "intentó abrir " + cut(h.url, 60) + " y no se pudo");
      }
    }
    return out.join("; ");
=======
    pressKey(focused() || el, key);
>>>>>>> linux_1.5.0
  }

  // DOM activity since the action: settle() (asked by the background) waits until it is quiet; added = new visible text
  let cur = null;
  // the page says it is still fetching: a busy region, a spinner with a role, or a short text of its own that ends in «…»
  // («Loading...», «Cargando…», «読み込み中…»), whatever the language
  function loading() {
    const seen = new Set([...document.querySelectorAll("[aria-busy=true],[role=progressbar],progress")].filter(isVisible));
    const tw = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
    for (let i = 0, t; i < 4000 && (t = tw.nextNode()); i++) {
      const s = t.data.length < 60 ? norm(t.data) : "", p = t.parentElement;
      if (s.length > 3 && s.length < 32 && /(…|\.\.\.)$/.test(s) && p && !near(p, "a,button,input,label,[role=button],[role=link],[contenteditable]") && norm(p.textContent) === s && isVisible(p)) seen.add(p);
    }
    return seen;
  }
  function watch() {
    if (cur) cur.obs.disconnect();
<<<<<<< windows
    const w = cur = { last: Date.now(), muts: 0, t0: Date.now(), added: [] };
=======
    const w = cur = { last: Date.now(), muts: 0, t0: Date.now(), busy: loading() };
>>>>>>> linux_1.5.0
    w.obs = new MutationObserver(ml => {
      let hit = false;
      for (const m of ml) {
        if (m.type === "attributes" && !(m.target.matches?.(DLG) || m.attributeName === "open")) continue;
        hit = true;
        if (w.added.length < 30) {
          if (m.type === "childList") for (const x of m.addedNodes) { if (w.added.length < 30) w.added.push(x.nodeType === 3 ? x.parentElement : x); }
          else if (m.type === "characterData") w.added.push(m.target.parentElement);
          else if (m.type === "attributes") w.added.push(m.target);
        }
      }
      if (hit) { w.last = Date.now(); w.muts++; }
    });
<<<<<<< windows
    w.obs.observe(document, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["open", "aria-modal", "hidden", "style", "class"] });
=======
    for (const rt of roots().slice(0, 80)) w.obs.observe(rt, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["open", "aria-modal", "hidden"] });
>>>>>>> linux_1.5.0
    return w;
  }
  function addedText(w) {
    const seen = new Set(), parts = []; let len = 0;
    for (const el of w.added) {
      if (!el || el.nodeType !== 1 || !el.isConnected || seen.has(el) || /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|svg)$/i.test(el.tagName)) continue;
      if ([...seen].some(s => s.contains(el))) continue;
      seen.add(el);
      if (!isVisible(el)) continue;
      const t = norm(el.innerText || "");
      if (!t || parts.includes(t)) continue;
      parts.push(cut(t, 120)); len += t.length;
      if (len > 200) break;
    }
    return cut(parts.join(" · "), 200);
  }
  function settle(a) {
    const w = cur || watch();
    let asked = 0, fin = false;
    return new Promise(res => {
      const mira = () => {
        const now = Date.now(), quiet = now - w.last;
        // it went quiet with «Loading…» on it, and that was not there before the action: what he wants is still to come
        if (w.muts && quiet >= a.quiet && now - w.t0 < Math.min(a.max, 4000)) {
          if (now - asked < 120) return;
          asked = now;
          if ([...loading()].some(e => !w.busy.has(e))) return;
        }
        const fastOk = a.fast && w.muts === 0 && now - w.t0 >= 120;
<<<<<<< windows
        if (fastOk || (quiet >= a.quiet && document.readyState === "complete") || now - w.t0 >= a.max) {
          clearInterval(iv); w.obs.disconnect(); if (cur === w) cur = null;
          const top = topDialog();
          res({ dialog: top ? dlgTitle(top) || "si" : "", muts: w.muts, added: a.fast === false ? "" : addedText(w), doc: DOC });
=======
        if (fastOk || (quiet >= a.quiet && document.readyState === "complete") ||
          (a.loose && quiet >= 500 && now - w.t0 >= 600 && document.readyState !== "loading") || now - w.t0 >= a.max) {
          fin = true; w.obs.disconnect(); if (cur === w) cur = null;
          const dl = openDialogs();
          res({ dialog: dl.length ? dlgTitle(dl[dl.length - 1]) || "si" : "", muts: w.muts });
>>>>>>> linux_1.5.0
        }
      };
      (async () => { while (!fin) { await sleep(30); mira(); } })();
    });
  }

  const linkOf = el => {  // a URL the element points at: href, or data-href / data-url / data-target that looks like one
    const a = el.closest && el.closest("a[href]");
    if (a && /^https?:/i.test(a.href)) return { url: a.href, blank: /^_(blank|new)$/i.test(a.target || "") };
    for (const k of ["data-href", "data-url", "data-target", "data-link"]) {
      const v = el.getAttribute(k) || el.closest(`[${k}]`)?.getAttribute(k);
      if (v && /^(https?:\/\/|\/)/i.test(v)) return { url: abs(v), blank: false };
    }
    return null;
  };
  const snap = () => location.href + "|" + document.title;
<<<<<<< windows
  async function click(a) {
    const { el, note } = target(a, "click");
    const nm = name(el), t0 = Date.now(), s0 = snap(), h0 = hookLog.length;
    const tag = el.tagName, rl = role(el), n = reg(el);
    if (tag === "SELECT") throw new Error('"' + nm + '" es un desplegable: usa escribir n=' + n + " texto=<opción> (opciones: " + [...el.options].slice(0, 12).map(o => norm(o.text)).join(", ") + ")");
    if (tag === "INPUT" && el.type === "file") throw new Error('"' + nm + '" es para adjuntar un archivo: usa subir n=' + n + " archivo=<ruta>");
    const w = watch();
=======
  // A click with the REAL mouse when the browser is in front («ya no clickea literalmente»): Aura asks where the
  // element is (aim), moves the pointer there, asks what is under it (under: only a trusted pointer event counts) and
  // clicks only when it is that element; then «landed» reports like a click. Anything else: the event click as before.
  let aimed = null;
  function aim(a) {
    const el = byNum(a);
    if (el.tagName === "SELECT") throw new Error("lista del navegador");  // its pop-up is outside the page and would stay open
    el.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
    const blk = blockedBy(el);
    if (blk) throw new Error('"' + name(el) + '" esta tapado por el dialogo "' + dlgTitle(blk) + '"');
    if (aimed) aimed.off();
    const st = aimed = { el, over: null, e0: stateOf(el) };
    const mv = e => { if (e.isTrusted) st.over = (e.composedPath && e.composedPath()[0]) || e.target; };
    document.addEventListener("pointermove", mv, true); document.addEventListener("mousemove", mv, true);
    st.off = () => { document.removeEventListener("pointermove", mv, true); document.removeEventListener("mousemove", mv, true); };
    const [x, y] = center(el);
    const r = { x, y, iw: innerWidth, ih: innerHeight, dpr: devicePixelRatio, visible: document.visibilityState === "visible" };
    if (typeof window.mozInnerScreenX === "number") { r.mx = window.mozInnerScreenX; r.my = window.mozInnerScreenY; }  // Firefox: the page's own screen place
    return r;
  }
  function under(a) {
    const st = aimed;
    const on = !!st && st.el === byNum(a) && !!st.over && (holds(st.el, st.over) || holds(st.el, pointAt(...center(st.el))) && holds(st.over, st.el));
    if (on) { st.t0 = Date.now(); st.s0 = snap(); st.w = watch(); }
    else if (st) { st.off(); aimed = null; }
    return { on };
  }
  async function landed(a) {
    const st = aimed; aimed = null;
    if (!st || !st.w) throw new Error("no hay clic real en curso");
    st.off();
    return click(a, st);
  }

  async function click(a, pre) {
    const el = pre ? pre.el : byNum(a), nm = name(el), t0 = pre ? pre.t0 : Date.now(), s0 = pre ? pre.s0 : snap();
    const w = pre ? pre.w : watch(), e0 = pre ? pre.e0 : stateOf(el);
    if (el.tagName === "SELECT" && !pre) return { text: "«" + nm + "» es una lista " + options(el, 300) + ": elige con escribir n=" + a.n + " texto=la opción", label: nm, changed: false, hint: "aún no elegiste" };
    const modo = /^(derecho|encima)$/.test(String(a.modo || "")) ? a.modo : "";
    if (modo) {
      if (!pre) await realClick(el, false, modo);
      await sleep(250);
      return { text: (modo === "derecho" ? "clic derecho en " : "puntero encima de ") + a.n + (nm ? ' "' + nm + '"' : ""), label: nm, changed: w.muts > 0, how: modo };
    }
>>>>>>> linux_1.5.0
    const lk = linkOf(el);
    const plain = /^(BUTTON|INPUT|SELECT|TEXTAREA|A|SUMMARY)$/.test(tag) || /^(button|link|checkbox|radio|switch|tab|menuitem|combobox|textbox|searchbox|slider)$/.test(rl);
    const changed = async () => {
<<<<<<< windows
      await sleep(190);
      return w.muts > 0 || snap() !== s0 || await outside(t0) || hookLog.length > h0;
    };
    const out = async (how, ch, hint) => {
      const notes = await hookNotes(h0, a);
      const st = /^(checkbox|radio|switch)$/.test(rl) ? ((el.checked || el.getAttribute("aria-checked") === "true") ? " → [x]" : " → [ ]") : "";
      return { text: "clic en " + n + (nm ? ' "' + nm + '"' : "") + note + (how === "dblclick" && a.doble ? " (doble)" : "") + st + (notes ? "; " + notes : ""),
        label: nm, changed: ch, how, hint, doc: DOC };
    };
    if (lk && lk.blank) {  // untrusted clicks cannot open pop-ups: the browser opens the tab
=======
      await sleep(20);
      if (plain && stateOf(el) !== e0) return true;  // a row that got selected did not open: the next tries are for that
      if (el.type === "radio" && el.checked) return false;  // it already was
      await sleep(170);
      if (w.muts > 0 || snap() !== s0 || await outside(t0)) return true;
      if (!plain) return false;  // rows: the next try (their link, double click, Enter) is the wait
      // a button or link that asks its server first changes the page later («Página 3»): it is looked at up to 1.4 s
      for (let i = 0; i < 8; i++) {
        await sleep(150);
        if (w.muts > 0 || snap() !== s0 || stateOf(el) !== e0) return true;
      }
      return outside(t0);
    };
    const out = (how, ch, hint) => ({ text: "clic en " + a.n + (nm ? ' "' + nm + '"' : "") + (how === "dblclick" && a.doble ? " (doble)" : "") + (ticked(el) === null ? "" : ticked(el) ? " (marcado)" : " (sin marcar)"),
      label: nm, changed: ch, how, hint });
    if (lk && lk.blank && !pre) {  // untrusted clicks cannot open pop-ups: the browser opens the tab
>>>>>>> linux_1.5.0
      const r = await B.runtime.sendMessage({ auraOpen: true, url: lk.url });
      return { ...(await out("href", true)), text: "enlace a pestaña nueva «" + cut(nm, 30) + "»" + (r && r.id ? "" : " (no se pudo)") };
    }
<<<<<<< windows
    const wantDouble = yes(a.doble), on0 = isOn(el);
    await realClick(el, wantDouble);
    if (await changed()) return await out(wantDouble ? "dblclick" : "click", true);
    if (plain && !wantDouble) {  // buttons and links: never retried (a second press could toggle it back)
      // one that asks its server first changes the page later («Página 3»): looked at up to 1.4 s more (not a box that
      // just got ticked: its own state is the answer)
      if (!(/^(checkbox|radio|switch)$/.test(rl) && isOn(el) !== on0)) {
        for (let i = 0; i < 8; i++) {
          await sleep(150);
          if (w.muts > 0 || snap() !== s0 || hookLog.length > h0) return await out("click", true);
        }
        if (await outside(t0)) return await out("click", true);
      }
      return await out("click", false, rl === "link" || tag === "A" ? "el enlace no hizo nada" : "el boton no cambio la pagina");
=======
    const wantDouble = /^(si|sí|true|1|yes)$/i.test(String(a.doble || ""));
    if (!pre) await realClick(el, wantDouble);
    if (await changed()) return out(wantDouble ? "dblclick" : "click", true);
    if (plain && !wantDouble) {  // buttons and links: never retried (a second press could toggle it back)
      return out("click", false, el.type === "radio" && el.checked ? "ya estaba marcado" : rl === "link" || tag === "A" ? "el enlace no hizo nada" : "el boton no cambio la pagina");
>>>>>>> linux_1.5.0
    }
    if (!wantDouble) {  // rows/items: one click only selected them. 1) their link, 2) double click, 3) Enter
      if (lk && !lk.blank && lk.url !== location.href) { location.assign(lk.url); return await out("href", true); }
      await realClick(el, true);
      if (await changed()) return await out("dblclick", true);
      pressOn(el, "Enter");
      if (await changed()) return await out("enter", true);
    }
    const sel = el.getAttribute("aria-selected") === "true" || el.matches(".selected,[data-selected=true]");
    return await out("click", false, sel ? "solo quedo seleccionado (probe clic, doble clic y Enter)" : "ni clic, doble clic ni Enter cambiaron nada");
  }

  // the page's own «Descargar»: context menu on the row, then the menu item
  async function menuDl(a) {
    const el = byNum(a);
    el.scrollIntoView({ block: "center", behavior: "instant" });
    const [x, y] = center(el), base = { clientX: x, clientY: y, screenX: x, screenY: y, button: 2, buttons: 2, pointerId: 1, pointerType: "mouse" };
    await realClick(el);  // select it first
    el.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true, composed: true, view: window, ...base }));
    for (let i = 0; i < 12; i++) {
      await sleep(150);
      const it = [...document.querySelectorAll("[role=menuitem],[role=menu] *,li")].find(e => isVisible(e) && /^(descargar|download)$/i.test(norm(e.innerText || "")));
      if (it) { await realClick(it); return { ok: true }; }
    }
    throw new Error("no aparecio «Descargar» en el menu contextual de " + a.n);
  }

  function setValue(el, v) {
    const w = winOf(el);
    const proto = el.tagName === "TEXTAREA" ? w.HTMLTextAreaElement.prototype : el.tagName === "SELECT" ? w.HTMLSelectElement.prototype : w.HTMLInputElement.prototype;
    const set = Object.getOwnPropertyDescriptor(proto, "value")?.set;  // the native setter: React/Vue trackers see a real change
    if (set) set.call(el, v); else el.value = v;
  }
  function keyInit(key) {
    const M = { Enter: 13, Escape: 27, Tab: 9, Backspace: 8, Delete: 46, " ": 32, Space: 32, ArrowLeft: 37, ArrowUp: 38, ArrowRight: 39, ArrowDown: 40,
      PageUp: 33, PageDown: 34, End: 35, Home: 36 };
    const k = key === "Space" ? " " : key;
    const code = k.length === 1 ? (/[a-z]/i.test(k) ? "Key" + k.toUpperCase() : /\d/.test(k) ? "Digit" + k : k === " " ? "Space" : "") : k;
    const kc = M[key] || (k.length === 1 ? k.toUpperCase().charCodeAt(0) : 0);
    return { key: k, code, keyCode: kc, which: kc };
  }
  function pressKey(target, spec) {
    const parts = spec.split("+"), key = parts.pop() || "+";
    const mods = { ctrlKey: parts.includes("ctrl"), shiftKey: parts.includes("shift"), altKey: parts.includes("alt"), metaKey: parts.includes("meta") };
    const init = { ...keyInit(key), ...mods };
    const down = new KeyboardEvent("keydown", { bubbles: true, cancelable: true, composed: true, ...init });
    target.dispatchEvent(down);
    if (key.length === 1 || key === "Enter") target.dispatchEvent(new KeyboardEvent("keypress", { bubbles: true, cancelable: true, composed: true, ...init }));
    target.dispatchEvent(new KeyboardEvent("keyup", { bubbles: true, cancelable: true, composed: true, ...init }));
    return down.defaultPrevented;
  }
  const inputEv = (type, data, inputType, cancelable) =>
    new InputEvent(type, { bubbles: true, cancelable: !!cancelable, composed: true, data, inputType });
  const caret = el => { try { el.setSelectionRange(el.value.length, el.value.length); } catch (e) { /* number/email... */ } };

  // text field typed like a person: per character keydown, keypress, beforeinput, native value set, input, keyup
  function typeChars(el, txt) {
    if (el.value) {
      try { el.select(); } catch (e) { /* ignore */ }
      el.dispatchEvent(inputEv("beforeinput", null, "deleteContentBackward", true));
      setValue(el, "");
      el.dispatchEvent(inputEv("input", null, "deleteContentBackward"));
    }
    const plain = /^(text|search|email|url|tel|password|number|)$/.test((el.type || "").toLowerCase()) || el.tagName === "TEXTAREA";
    if (!plain || txt.length > 150) {  // long text or special types (date, time, range, color...): one insertion
      el.dispatchEvent(inputEv("beforeinput", txt, "insertText", true));
      setValue(el, txt);
      el.dispatchEvent(inputEv("input", txt, "insertText"));
      return;
    }
    for (const ch of txt) {
      const init = keyInit(ch);
      const kd = new KeyboardEvent("keydown", { bubbles: true, cancelable: true, composed: true, ...init });
      el.dispatchEvent(kd);
      if (!kd.defaultPrevented) {
        el.dispatchEvent(new KeyboardEvent("keypress", { bubbles: true, cancelable: true, composed: true, ...init }));
        const bi = inputEv("beforeinput", ch, "insertText", true);
        el.dispatchEvent(bi);
        if (!bi.defaultPrevented) {
          setValue(el, el.value + ch); caret(el);
          el.dispatchEvent(inputEv("input", ch, "insertText"));
        }
      }
      el.dispatchEvent(new KeyboardEvent("keyup", { bubbles: true, cancelable: true, composed: true, ...init }));
    }
  }
  function pickOption(el, txt) {
    const opts = [...el.options], q = fold(txt);
    const o = opts.find(o => fold(o.text) === q || o.value === String(txt)) || opts.find(o => fold(o.text).startsWith(q)) ||
              opts.find(o => fold(o.text).includes(q));
    if (!o) throw new Error('"' + name(el) + '" no tiene la opción «' + txt + "» (opciones: " + opts.slice(0, 15).map(o => norm(o.text)).join(", ") + ")");
    setValue(el, o.value);
    el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true }));
    return norm(o.text);
  }
  const isOn = el => !!(el.checked || el.getAttribute("aria-checked") === "true");
  // one field set to one value, the way a person would, then read back: -> what it holds now
  async function setField(el, v) {
    const ro = role(el), txt = String(v === undefined || v === null ? "" : v);
    el.scrollIntoView({ block: "center", behavior: "instant" });
    const blk = blockedBy(el);
    if (blk) throw new Error('"' + name(el) + '" esta tapado por el dialogo "' + dlgTitle(blk) + '": usa un campo del dialogo o cierralo');
    if (el.disabled || el.getAttribute("aria-disabled") === "true") throw new Error('"' + name(el) + '" está desactivado');
    if (el.tagName === "FIELDSET" || ro === "radiogroup") {  // a group: the option whose label matches
      const q = fold(txt);
      const opts = [...el.querySelectorAll('input[type=radio],input[type=checkbox],[role=radio],[role=checkbox]')];
      const o = opts.find(x => fold(name(x, true)) === q) || opts.find(x => fold(name(x, true)).includes(q));
      if (!o) throw new Error('"' + name(el) + '" no tiene «' + txt + "» (opciones: " + opts.map(x => name(x, true)).join(", ") + ")");
      if (!isOn(o)) await realClick(o);
      if (!isOn(o)) throw new Error("«" + name(o) + "» no quedó marcado");
      return name(o, true);
    }
    if (ro === "file") throw new Error('"' + name(el) + '" es para adjuntar: usa subir');
    if (el.tagName === "SELECT") return pickOption(el, txt);
    if (/^(checkbox|switch)$/.test(ro)) {
      const want = !no(txt);
      if (isOn(el) !== want) await realClick(el);
      if (isOn(el) !== want && el.tagName === "INPUT") { el.checked = want; el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true })); }
      if (isOn(el) !== want) throw new Error("«" + name(el) + "» no cambió");
      return want ? "[x]" : "[ ]";
    }
    if (ro === "radio") {
      if (!isOn(el)) await realClick(el);
      if (!isOn(el)) throw new Error("«" + name(el) + "» no quedó marcado");
      return "[x]";
    }
    try { el.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
    if (el.isContentEditable || (!("value" in el) && /^(textbox|searchbox)$/.test(ro))) {
      el.ownerDocument.execCommand("selectAll", false);
      if (!el.ownerDocument.execCommand("insertText", false, txt)) { el.textContent = txt; el.dispatchEvent(inputEv("input", txt, "insertText")); }
      return cut(norm(el.textContent), 40);
    }
    if (!("value" in el)) throw new Error('"' + name(el) + '" no es un campo de texto: usa pulsar');
    typeChars(el, txt);
    el.dispatchEvent(new Event("change", { bubbles: true }));
    if (ro === "combobox" || el.getAttribute("aria-autocomplete") || el.getAttribute("list")) {  // a suggestion list: take the matching option
      for (let i = 0; i < 8; i++) {
        await sleep(100);
        const q = fold(txt), op = deepAll('[role=option],[role=listbox] li').filter(isVisible).find(o => fold(o.innerText) === q) ||
          deepAll('[role=option]').filter(isVisible).find(o => fold(o.innerText).startsWith(q));
        if (op) { await realClick(op); await sleep(80); break; }
      }
    }
    return secret(el) ? "(oculto)" : cut(String(el.value), 40);
  }

  // a code split over one-character boxes side by side: the boxes of that row, left to right
  function codeBoxes(el) {
    if (el.tagName !== "INPUT" || el.maxLength !== 1) return [];
    const r = el.getBoundingClientRect(), root = el.form || el.getRootNode();
    return [...root.querySelectorAll("input")].filter(x => {
      const b = x.getBoundingClientRect();
      return x.maxLength === 1 && isVisible(x) && !x.disabled && Math.abs(b.top - r.top) < r.height / 2;
    }).sort((x, y) => x.getBoundingClientRect().left - y.getBoundingClientRect().left);
  }

  // where text can really go: a text input, a textarea, an editable box or a list. A number that points at something
  // else (a message bubble, a button: 21/12 in WhatsApp the native input setter threw «Illegal invocation»)
  // goes to the field inside it or around it; if there is none, the model is told which thing it pointed at.
  const TEXT_INPUT = /^(text|search|email|url|tel|password|number|date|datetime-local|time|month|week|)$/;
  const isField = e => !!e && (e.isContentEditable || e.tagName === "TEXTAREA" || e.tagName === "SELECT" ||
    (e.tagName === "INPUT" && TEXT_INPUT.test((e.type || "").toLowerCase())));
  function fieldOf(el) {
    if (isField(el)) return el;
    const inner = qall("input, textarea, select, [contenteditable]", el).find(e => isField(e) && isVisible(e));
    if (inner) return inner;
    const outer = el.parentElement && el.parentElement.closest("[contenteditable]");
    if (outer && outer.isContentEditable) return outer;
    throw new Error('"' + name(el) + '" (' + (el.getAttribute("role") || el.tagName.toLowerCase()) +
      ") no es un campo de texto: lee la página y usa el número del campo donde se escribe.");
  }

  async function type(a) {
<<<<<<< windows
    const { el, note } = target(a, "campo");
    const txt = String(a.text ?? "");
    // a whole one-time code into one of its boxes: one character per box, from the first box (never echoed)
=======
    const el = fieldOf(byNum(a)), txt = String(a.text ?? "");
>>>>>>> linux_1.5.0
    const code = txt.replace(/[\s-]/g, ""), row = code.length > 1 ? codeBoxes(el) : [];
    if (row.length >= 4) {
      const i0 = code.length === row.length ? 0 : row.indexOf(el);
      if (i0 + code.length > row.length) throw new Error("el código tiene " + code.length + " caracteres y hay " + (row.length - i0) + " casillas");
      watch();
      for (let k = 0; k < code.length; k++) {
        const b = row[i0 + k];
        if (!b.isConnected) break;  // the page took the code and moved on
        try { b.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
        typeChars(b, code[k]);
        b.dispatchEvent(new Event("change", { bubbles: true }));
        await sleep(15);
      }
      const last = row[i0 + code.length - 1];
      if (a.enter && last.isConnected) pressKey(last, "Enter");
      const ok = row.slice(i0, i0 + code.length).filter(b => b.value).length;
      return { text: "escrito el código en sus casillas (" + ok + " de " + code.length + " llenas" + (ok < code.length ? ": lee, quizá la página ya lo envió" : "") + ")",
        label: name(el), doc: DOC };
    }
<<<<<<< windows
    if (a.enter) watch();
    const h0 = hookLog.length;
    const got = await setField(el, txt);
    let extra = "";
    if (a.enter) {
      const prevented = pressKey(el, "Enter");
      if (!prevented && el.form) {
        if (!el.form.checkValidity()) throw new Error("no se envió: " + invalids(el.form));
        el.form.requestSubmit();
      }
      extra = " + Enter";
    }
    const same = secret(el) || el.tagName === "SELECT" || /^\[/.test(got) || fold(got) === fold(txt) || fold(got).includes(fold(txt));
    const notes = await hookNotes(h0, a);
    return { text: "escrito en " + reg(el) + (name(el) ? ' "' + name(el) + '"' : "") + note + extra + (same ? "" : " → quedó «" + got + "»") + (notes ? "; " + notes : ""),
      label: name(el), doc: DOC };
  }
  const invalids = form => [...form.elements].filter(x => x.willValidate && !x.validity.valid).slice(0, 6)
    .map(x => '"' + (name(x) || x.name) + '": ' + (x.validationMessage || "no válido")).join("; ");

  // rellenar: several fields by label in one go; enter = send the form afterwards (verified)
  async function fill(a) {
    let pairs = a.campos;
    if (!pairs || typeof pairs !== "object") throw new Error("campos debe ser {etiqueta: valor}");
    pairs = Array.isArray(pairs) ? pairs : Object.entries(pairs);
    const out = [], forms = new Map(); let bad = 0, last = null;
    for (const [k, v] of pairs) {
      try {
        const el = best(String(k), "campo");
        const f = facts(el).filter(x => /^(pw|otp|pago)$/.test(x));
        if (f.length) throw new Error("dato sensible (" + f.join(", ") + "): escríbelo con escribir n=" + reg(el) + "\n" + line(el));
        const got = await setField(el, v);
        const fm = el.form || el.closest("form");
        if (fm) forms.set(fm, (forms.get(fm) || 0) + 1);
        last = el;
        out.push("✓ " + reg(el) + ' "' + (name(el) || k) + '" = ' + got);
      } catch (e) { bad++; out.push("✗ «" + k + "»: " + String(e.message || e)); }
    }
    let sent = "";
    if (a.enter) {
      if (bad) throw new Error("no lo envié: " + bad + " campo(s) fallaron\n" + out.join("\n"));
      const form = [...forms.entries()].sort((x, y) => y[1] - x[1])[0]?.[0];
      if (!form) {
        if (!last) throw new Error("no hay formulario que enviar");
        watch(); pressKey(last, "Enter"); sent = "Enter en el último campo";
      } else {
        const ff = formFacts(form);
        const btn = [...form.querySelectorAll('button[type=submit],button:not([type]),input[type=submit],input[type=image]')].find(isVisible) ||
          (form.id ? deepAll('[form="' + form.id + '"][type=submit]').find(isVisible) : null);
        if (ff.length) throw new Error("es un formulario de " + (ff.includes("pago") ? "pago" : "inicio de sesión") + ": envíalo con pulsar n (pide permiso)\n" + (btn ? line(btn) : ""));
        if (!form.checkValidity()) throw new Error("no se envió: " + invalids(form) + "\n" + out.join("\n"));
        watch();
        if (btn) { await realClick(btn); sent = 'pulsé "' + name(btn) + '"'; }
        else { form.requestSubmit(); sent = "envié el formulario"; }
      }
    }
    return { text: out.join("\n") + (sent ? "\n" + sent : ""), bad, doc: DOC };
  }

  // subir: a file (bytes from Aura, base64) into a file field, or dropped on a drop zone; verified on the field
  async function upload(a) {
    let el;
    if ((a.n === undefined || a.n === null || a.n === "") && !a.en) {
      const all = deepAll("input[type=file]");
      if (all.length !== 1) throw new Error(all.length ? "hay " + all.length + " campos para adjuntar: di cuál con n o en" : "esta página no tiene ningún campo para adjuntar archivos");
      el = all[0];
    } else el = (a.n !== undefined && a.n !== null && a.n !== "") ? byNum(a) : best(a.en, "click");
    let input = el.tagName === "INPUT" && el.type === "file" ? el : null;
    if (!input && el.tagName === "LABEL" && el.control && el.control.type === "file") input = el.control;
    if (!input) input = el.querySelector?.("input[type=file]") || el.closest("form,label,section,div")?.querySelector("input[type=file]") || null;
    if (!input) { const all = deepAll("input[type=file]"); if (all.length === 1) input = all[0]; }
    const bin = Uint8Array.from(atob(a.b64 || ""), c => c.charCodeAt(0));
    const file = new File([bin], String(a.name || "archivo"), { type: String(a.mime || "application/octet-stream") });
    const dt = new DataTransfer(); dt.items.add(file);
    const t0 = Date.now(), w = watch();
    if (input) {
      if (input.disabled) throw new Error("el campo para adjuntar está desactivado");
      input.files = dt.files;
      input.dispatchEvent(new Event("input", { bubbles: true })); input.dispatchEvent(new Event("change", { bubbles: true }));
      await sleep(150);
      const f = input.files && input.files[0];
      if (!f || f.name !== file.name || f.size !== file.size) throw new Error("el campo no aceptó el archivo");
      return { text: "adjunté «" + file.name + "» (" + Math.max(1, Math.round(file.size / 1024)) + " KB) en " + reg(input) + ' "' + name(input) + '"' + (w.muts ? "; la página reaccionó" : ""), doc: DOC };
    }
    // no file field: a drop zone (drag and drop) like a person dragging the file onto it
    const [x, y] = center(el), base = { clientX: x, clientY: y, dataTransfer: dt, bubbles: true, cancelable: true, composed: true };
    for (const tname of ["dragenter", "dragover", "drop"]) el.dispatchEvent(new DragEvent(tname, base));
    await sleep(250);
    if (!w.muts && !(await outside(t0))) throw new Error("solté «" + file.name + "» sobre «" + name(el) + "» pero la página no reaccionó (no parece una zona para soltar archivos)");
    return { text: "solté «" + file.name + "» sobre «" + name(el) + "»; la página reaccionó", doc: DOC };
=======
    el.scrollIntoView({ block: "center", behavior: "instant" });
    watch();
    const pn = panel(el);
    const had = el.isContentEditable ? norm(el.innerText || "") : "";
    // a long text he already wrote (a document, a draft) is never replaced because of one sentence
    const add = /^(si|sí|true|1|yes)$/i.test(String(a.agregar || "")) || (had.length > 300 && !/^(no|false|0)$/i.test(String(a.agregar || "")));
    const blk = blockedBy(el);
    if (blk) throw new Error('"' + name(el) + '" esta tapado por el dialogo "' + dlgTitle(blk) + '": escribe en un campo del dialogo o cierralo.');
    el.focus();
    if (el.isContentEditable) {
      if (add) { const s = getSelection(); s.selectAllChildren(el); s.collapseToEnd(); } else document.execCommand("selectAll", false);
      if (!document.execCommand("insertText", false, txt)) { el.textContent = txt; el.dispatchEvent(inputEv("input", txt, "insertText")); }
    } else if (el.tagName === "SELECT") {
      const o = [...el.options].find(o => norm(o.text).toLowerCase() === norm(txt).toLowerCase() || o.value === txt) ||
                [...el.options].find(o => norm(o.text).toLowerCase().includes(norm(txt).toLowerCase()));
      if (!o) throw new Error("no hay opcion " + txt);
      el.value = o.value; el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true }));
    } else {
      typeChars(el, add ? el.value + txt : txt);
      el.dispatchEvent(new Event("change", { bubbles: true }));
    }
    let extra = add ? " (añadido al final de lo que había)" : "";
    if (!facts(el).length && el.tagName !== "SELECT") {  // what the field really holds now, when it is not what was asked
      await sleep(40);
      const now = norm(el.isContentEditable ? el.innerText || el.textContent : el.value), want = norm(txt);
      if (el.isConnected && want && !fold(now).replace(/ /g, "").includes(fold(want).replace(/ /g, "").slice(0, 60))) extra += " OJO: el campo quedó con " + JSON.stringify(cut(now, 60));
    }
    if (a.enter) {
      const rich = (el.isContentEditable || el.tagName === "TEXTAREA") && !!norm(txt), val = () => el.isContentEditable ? el.innerText || el.textContent : el.value;
      const end = fold(txt).slice(-60), prevented = pressKey(el, "Enter");
      if (!prevented && el.form) { el.form.requestSubmit(); }
      extra += " + Enter";
      // a chat empties its field when the message leaves, sometimes a while later. Told here: with the text still in view
      // she pressed «Send» as well and every message went out twice (WhatsApp)
      if (rich && prevented) {
        const lim = Date.now() + 2500, still = () => el.isConnected && fold(val()).includes(end);
        while (still() && Date.now() < lim) await sleep(40);
        extra += still() ? ", pero el texto sigue en el campo: Enter aquí no envía, pulsa su botón de enviar" : ": enviado, el campo quedó vacío";
      }
    }
    return { text: "escrito en " + a.n + (pn ? " de «" + pn + "»" : "") + extra, label: name(el) };
>>>>>>> linux_1.5.0
  }


  // ---- images / videos of the page, largest first, with real URLs (numbers continue the leer numbering)
  const abs = u => { try { return new URL(u, document.baseURI).href; } catch (e) { return ""; } };
  function bestSrcset(ss) {
    let best = null;
    for (const part of String(ss || "").split(/,\s+/)) {
      const m = /^\s*(\S+)(?:\s+(\d+(?:\.\d+)?)([wx]))?\s*$/.exec(part);
      if (!m) continue;
      const score = m[2] ? (m[3] === "w" ? +m[2] : +m[2] * 1000) : 1, w = m[3] === "w" ? +m[2] : 0;
      if (!best || score > best.score) best = { u: abs(m[1]), score, w };
    }
    return best;
  }
  function mediaItems() {
    const out = new Map();
    const add = (u, w, h, alt, k, el) => {
      if (!u || /^(javascript|about):/.test(u)) return;
      if (u.startsWith("data:") && u.length < 1500) return;  // inline icons
      const old = out.get(u);
      if (old && old.w * old.h >= w * h) return;
      out.set(u, { u, w: w || 0, h: h || 0, alt: cut(norm(alt || ""), 28), k, el });
    };
    for (const im of deepAll("img")) {
      const r = im.getBoundingClientRect(), nw = im.naturalWidth || 0, nh = im.naturalHeight || 0;
      if (Math.max(r.width, nw) < 48 && Math.max(r.height, nh) < 48) continue;
      let u = abs(im.currentSrc || im.src), w = nw || Math.round(r.width), h = nh || Math.round(r.height);
      const b = bestSrcset(im.srcset);
      if (b && b.w) {  // w descriptors: naturalWidth is scaled by `sizes`, the descriptor is the real width
        h = nw ? Math.round(b.w * nh / nw) : h; w = b.w; u = b.u;
      } else if (b && b.score > 1) {  // x descriptors: the densest one is the original, whatever this screen shows
        u = b.u; w = Math.round(w * Math.max(b.score / 1000, 1)); h = Math.round(h * Math.max(b.score / 1000, 1));
      }
      add(u, w, h, im.alt || im.title, "img", im);
      const link = im.closest("a[href]");  // a thumbnail that links to the full picture
      if (link && /\.(jpe?g|png|gif|webp|avif)$/i.test(link.pathname || "") && link.href !== u) { add(link.href, w + 1, h + 1, im.alt || im.title, "enlace", link); if (out.get(u)) out.get(u).mini = true; if (out.get(link.href)) out.get(link.href).otra = u; }  // otra: the picture itself, if the link leads to a page about it
      if (im.parentElement && im.parentElement.tagName === "PICTURE") {
        for (const so of im.parentElement.querySelectorAll("source")) {
          const bs = bestSrcset(so.srcset); if (bs) add(bs.u, bs.w, bs.w ? Math.round(bs.w * (nh || 1) / (nw || 1)) : 0, im.alt, "img", im);
        }
      }
    }
    let seen = 0;
    for (const el of document.querySelectorAll("div,section,a,span,li,figure,header,main,article")) {
      if (seen++ > 4000) break;
      const bg = getComputedStyle(el).backgroundImage;
      if (!bg || bg === "none" || !bg.includes("url(")) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 48 || r.height < 48) continue;
      for (const m of bg.matchAll(/url\((['"]?)(.*?)\1\)/g)) add(abs(m[2]), Math.round(r.width), Math.round(r.height), el.getAttribute("aria-label"), "fondo", el);
    }
    for (const v of deepAll("video")) {
      const r = v.getBoundingClientRect();
      const src = v.currentSrc || v.src || v.querySelector("source")?.src;
      if (src) add(abs(src), v.videoWidth || Math.round(r.width), v.videoHeight || Math.round(r.height), v.getAttribute("aria-label"), "video", v);
      if (v.poster) add(abs(v.poster), v.videoWidth || Math.round(r.width), v.videoHeight || Math.round(r.height), "poster", "poster", v);
    }
    for (const m of document.querySelectorAll('meta[property="og:image"],meta[name="twitter:image"],meta[property="og:video"],link[rel=image_src]')) {
      add(abs(m.content || m.href), 0, 0, "", "og", null);
    }
    return [...out.values()];
  }
  function regUrl(url, k) {  // a number for a URL that has no element (meta, network)
    const n = base + next++; map.set(n, { url, k }); return n;
  }
  function images(a) {
    const all = mediaItems();
    let items = all.filter(x => !x.mini);  // a thumbnail whose full picture is listed is the same picture
    const have = new Set(all.map(x => x.u));
    for (const x of a.net || []) if (!have.has(x.url)) items.push({ u: x.url, w: 0, h: 0, alt: "", k: "red", size: x.size, el: null });
    items.sort((x, y) => (y.w * y.h || (y.size || 0) / 20) - (x.w * x.h || (x.size || 0) / 20));
    const total = items.length;
    items = items.slice(0, Number(a.max) || 12);
    const L = [(document.title ? cut(norm(document.title), 50) : "") + " | " + items.length + " de " + total + " imagenes/videos, mayor primero (descargar n=...)"], got = [];
    for (const it of items) {
      const n = it.el ? reg(it.el) : regUrl(it.u, it.k);
      if (it.el) map.set(n, { url: it.u, k: it.k, otra: it.otra, ref: new WeakRef(it.el) });  // the URL picked here wins over the element
      got.push({ u: it.u, k: it.k, w: it.w, h: it.h, mini: !!it.mini, otra: it.otra || "" });
      L.push(n + " " + it.k + (it.w ? " " + it.w + "x" + it.h : it.size ? " " + Math.round(it.size / 1024) + "KB" : "") +
             (it.alt ? ' "' + it.alt + '"' : "") + " " + cut(it.u, 110));
    }
    if (total === 0) L.push("(ninguna visible; prueba red tipo=imagen)");
<<<<<<< windows
    return { text: L.join("\n"), doc: DOC };
=======
    return { text: L.join("\n"), items: got };
>>>>>>> linux_1.5.0
  }
  function reg_(a) { return { ns: (a.items || []).map(x => regUrl(x.url, x.k)), doc: DOC }; }
  function mediaUrl(a) {
    const v = map.get(Number(a.n));
    if (!v) throw new Error("numero " + a.n + " desconocido: usa imagenes o leer primero");
    const of = v.ref ? v.ref.deref() : null;
    if (v.url) return { url: v.url, kind: v.k, otra: v.otra || "", drm: !!(v.k === "video" && of && of.mediaKeys) };
    const el = v.deref ? v.deref() : null;
    if (!el || !el.isConnected) throw new Error("elemento " + a.n + " ya no existe: vuelve a leer");
    const t = el.tagName;
    const pick = e => e.tagName === "IMG" ? (bestSrcset(e.srcset)?.u || abs(e.currentSrc || e.src)) :
                      e.tagName === "VIDEO" ? abs(e.currentSrc || e.src || e.poster) : "";
    let u = pick(el) || (el.querySelector("img,video") && pick(el.querySelector("img,video")));
    if (!u && t === "A" && /\.(jpe?g|png|gif|webp|avif|mp4|webm)(\?|$)/i.test(el.href)) u = el.href;
    if (!u && t === "A" && /^https?:/i.test(el.href) && (el.hasAttribute("download") || /\.(pdf|zip|docx?|xlsx?|pptx?|csv|txt|mp3|epub|7z|rar|gz)(\?|$)/i.test(el.href))) return { url: el.href, kind: "enlace" };
    if (!u) { const m = /url\((['"]?)(.*?)\1\)/.exec(getComputedStyle(el).backgroundImage || ""); if (m) u = abs(m[2]); }
    if (!u && /(^|\.)drive\.google\.com$/.test(location.host)) {  // a Drive row: its file id gives the cookie-bearing download URL
      const id = el.closest("[data-id]")?.getAttribute("data-id");
      const folder = /carpeta|folder/i.test(el.getAttribute("aria-label") || el.innerText || "");
      if (id && !folder && /^[\w-]{15,}$/.test(id)) return { url: "https://drive.usercontent.google.com/download?id=" + id + "&export=download&confirm=t", kind: "drive" };
      return { menu: true };  // folders (zip) and rows without id: the page's own menu
    }
<<<<<<< windows
    if (!u) throw new Error("el elemento " + a.n + " no es una imagen, un video ni un enlace a un archivo: usa imagenes o pulsar");
    return { url: u, kind: t === "VIDEO" ? "video" : "el" };
=======
    if (!u) throw new Error("el elemento " + a.n + " no es una imagen ni un video: usa imagenes");
    const vid = t === "VIDEO" ? el : t !== "IMG" && !el.querySelector("img") ? el.querySelector("video") : null;
    return { url: u, kind: vid ? "video" : "el", drm: !!(vid && vid.mediaKeys) };
>>>>>>> linux_1.5.0
  }
  async function fetchData(a) {  // the page fetches it with its own cookies/referer (blob:, hotlink protection)
    const r = await fetch(a.url, { credentials: "include" });
    if (!r.ok) throw new Error("la pagina no pudo bajarlo: HTTP " + r.status);
    const b = await r.blob();
    if (b.size > 30e6) throw new Error("demasiado grande para pasarlo (" + Math.round(b.size / 1e6) + " MB)");
    const data = await new Promise((ok, no) => { const f = new FileReader(); f.onload = () => ok(f.result); f.onerror = () => no(f.error); f.readAsDataURL(b); });
    return { data, type: b.type, size: b.size };
  }


  // ---- the page's own <video>/<audio>: state and idempotent controls (never toggles)
  function mediaEls() {
    const out = deepAll("video,audio");
    const area = m => { const r = m.getBoundingClientRect(); return r.width * r.height; };
    return out.filter(m => m.isConnected).sort((x, y) => (area(y) - area(x)) || ((!y.paused) - (!x.paused)));
  }
  const clock = s => { if (!isFinite(s)) return "?"; s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
    return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(x).padStart(2, "0"); };
  function mediaLine(m) {
    const st = m.ended ? "terminado" : m.paused ? "en pausa" : m.readyState < 3 ? "cargando" : m.muted || !m.volume ? "reproduciendo sin sonido" : "sonando";
    return (m.tagName === "AUDIO" ? "audio" : "vídeo") + ": " + st + " " + clock(m.currentTime) + "/" + clock(m.duration) +
      (m.muted ? " · silenciado" : " · volumen " + Math.round(m.volume * 100) + "%") + (document.fullscreenElement ? " · pantalla completa" : "") +
      " · «" + cut(norm(document.title), 40) + "»";
  }
  const mstate = () => { const ms = mediaEls(); return { text: ms.length ? mediaLine(ms[0]) + (ms.length > 1 ? " (+" + (ms.length - 1) + " mas)" : "") : "" }; };
  const playerBtn = (m, rx) => {
    let root = m.parentElement;
    for (let i = 0; i < 5 && root && root.parentElement; i++) root = root.parentElement;
    return [...(root || document).querySelectorAll("button,[role=button]")].find(b => isVisible(b) && rx.test((b.getAttribute("aria-label") || b.title || b.innerText || "")));
  };
  async function media(a) {
    let ms = mediaEls();
    // a player page builds its <video> after it loads (Netflix: ~2-4 s after /watch): wait, do not say «no hay»
    for (let i = 0; !ms.length && i < 25; i++) { await new Promise(r => setTimeout(r, 200)); ms = mediaEls(); }
    if (!ms.length) throw new Error("no hay video ni audio en esta pagina (esperé 5 s)");
    const m = ms[0], op = String(a.op || "").toLowerCase(), val = a.valor;  // the rest of the operations: media() of background.js
    let note = "";
    if (op === "play") {
      if (!m.paused && !m.ended) note = "ya estaba sonando";
      else {
        try { await m.play(); note = "reproduciendo"; }
        catch (e) {
          const b = playerBtn(m, /^(play|reproducir|reanudar|resume)/i);  // blocked without a gesture: the player's own button
          if (!b) throw new Error("el navegador bloqueo la reproduccion: " + (e.name || e));
          await realClick(b); note = "reproduciendo (con su boton)";
        }
        await sleep(250);
        if (m.paused) throw new Error("pedí reproducir y sigue en pausa (" + mediaLine(m) + ")");
      }
    } else if (op === "pantalla_completa") {
      const on = !/^(no|false|0|salir)$/i.test(String(val || ""));
      if (!on === !document.fullscreenElement) note = on ? "ya estaba en pantalla completa" : "ya no estaba en pantalla completa";
      else if (on && navigator.userActivation && !navigator.userActivation.isActive) {
        // no gesture: requestFullscreen would fail, and a player button clicked from here may half-work (the
        // window, not the video); the caller sends a real key instead
        const b = playerBtn(m, /(pantalla completa|full ?screen|fullscreen)/i);
        if (!b) throw new Error("el navegador pide un gesto para la pantalla completa (sin gesto real no se pudo)");
        await realClick(b); await sleep(500);
        if (!document.fullscreenElement) throw new Error("el navegador pide un gesto para la pantalla completa (sin gesto real no se pudo)");
        note = "pantalla completa (con su boton)";
      }
      else {
        try { if (on) await (m.closest("[class*=player],[id*=player]") || m).requestFullscreen(); else await document.exitFullscreen(); note = on ? "pantalla completa" : "salí de pantalla completa"; }
        catch (e) {
          const b = playerBtn(m, /(pantalla completa|full ?screen|fullscreen)/i);
          if (!b) throw new Error("el navegador pide un gesto para la pantalla completa y no encontre el boton del reproductor");
          await realClick(b);
          await sleep(500);  // a synthetic click is no user gesture: most players then refuse; say so, never claim it
          if (!document.fullscreenElement) throw new Error("el navegador pide un gesto para la pantalla completa (sin gesto real no se pudo)");
          note = "pantalla completa (con su boton)";
        }
      }
<<<<<<< windows
    } else throw new Error("media op: estado|play|pause|seek|volumen|silencio|pantalla_completa");
=======
    } else if (op === "armar") {
      // The browser wants a real key for full screen, and not every player listens to «f» (or has the focus): the
      // next real key, wherever it lands in the page, is taken here and puts THIS video in full screen.
      if (document.fullscreenElement) return { text: mediaLine(m) };
      const docs = new Set([window, m.ownerDocument.defaultView]);
      const off = () => docs.forEach(w => w && w.removeEventListener("keydown", on, true));
      const on = e => {
        if (!e.isTrusted || /^(Control|Shift|Alt|Meta|Escape)$/.test(e.key)) return;
        off(); e.preventDefault(); e.stopImmediatePropagation();
        const big = m.getBoundingClientRect(), box = m.closest("[class*=player i],[id*=player i]");
        const r = box && box.getBoundingClientRect();  // its own box keeps the controls; one smaller than the video does not serve
        Promise.resolve((r && r.width >= big.width * 0.95 && r.height >= big.height * 0.95 ? box : m).requestFullscreen())
          .catch(() => m.requestFullscreen().catch(() => {}));
      };
      docs.forEach(w => w && w.addEventListener("keydown", on, true)); setTimeout(off, 3000);
      return { text: mediaLine(m) };
    } else throw new Error("media op desconocida: " + op);
>>>>>>> linux_1.5.0
    await sleep(120);
    return { text: note + " → " + mediaLine(m) };
  }

  function scrollerAt() {
    let el = document.elementFromPoint(innerWidth / 2, innerHeight / 2);
    while (el && el !== document.body && el !== document.documentElement) {
      const cs = getComputedStyle(el);
      if (/(auto|scroll)/.test(cs.overflowY) && el.scrollHeight > el.clientHeight + 20) return el;
      el = el.parentElement;
    }
    return null;
  }
  function scroll(a) {
    if ((a.n !== undefined && a.n !== null && a.n !== "") || a.en) {  // to an element: it ends up in the middle of the view
      const { el } = target({ ...a, _known: "pw,otp,pago,login" }, "any");
      el.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
      return { text: "a la vista: " + line(el), doc: DOC };
    }
    const d = String(a.dir || "abajo"), pages = Number(a.pages) || 0.8;
    const sc = (document.scrollingElement.scrollHeight > innerHeight + 20 ? null : scrollerAt());
    const tgt = sc || document.scrollingElement, h = sc ? sc.clientHeight : innerHeight;
    const opt = { behavior: "instant" };
    if (d === "inicio") tgt.scrollTo({ top: 0, ...opt });
    else if (d === "fin") tgt.scrollTo({ top: tgt.scrollHeight, ...opt });
    else if (d === "arriba") tgt.scrollBy({ top: -h * pages, ...opt });
    else if (d === "izquierda") tgt.scrollBy({ left: -innerWidth * pages, ...opt });
    else if (d === "derecha") tgt.scrollBy({ left: innerWidth * pages, ...opt });
    else tgt.scrollBy({ top: h * pages, ...opt });
    const pct = Math.round(100 * (tgt.scrollTop + h) / Math.max(tgt.scrollHeight, 1));
    return { text: "scroll " + d + " -> " + pct + "%", pct };
  }

  const CLOSE = /^(x|×|✕|✖|cerrar|close|dismiss|descartar|no,? gracias|no thanks|ahora no|not now|later|m[aá]s tarde|omitir|skip|cancelar|cancel)$/i;
  const ACCEPT = /^(aceptar|accept|ok|vale|entendido|got it|allow|permitir|agree|acepto|continuar|continue|de acuerdo|aceptar todo|accept all|actualizar|update)$/i;
  function avisos() {
    const set = new Set(openDialogs());
    // fixed banners/popups with buttons (cookies, update notices): small fixed-position blocks
    for (const el of document.querySelectorAll("div,section,aside,header,footer,[role=alert],[role=status]")) {
      if (set.size > 8) break;
      const cs = getComputedStyle(el);
      if ((cs.position === "fixed" || cs.position === "sticky") && el.querySelector("button,[role=button],a[href]") && isVisible(el)) {
        const r = el.getBoundingClientRect();
        if (r.width * r.height > 0.8 * innerWidth * innerHeight && !el.matches(DLG)) continue;
        const t = norm(el.innerText);
        if (t.length > 3 && t.length < 600 && /cookie|consent|actualiz|update|notific|suscri|subscribe|privacidad|privacy|aviso|notice|oferta|offer|allow|permitir|descarg|instal|sesi[oó]n|log ?in/i.test(t) &&
            ![...set].some(d => d.contains(el) || el.contains(d))) set.add(el);
      }
    }
    const L = [];
    let k = 0;
    for (const d of set) {
      const btns = [...d.querySelectorAll('button,[role=button],a[href],input[type=button],input[type=submit]')].filter(isVisible);
      const t = cut(norm(d.innerText), 160);
      const parts = [];
      for (const b of btns.slice(0, 12)) {
        const nm = name(b);
        const kind = CLOSE.test(nm) ? "cerrar" : ACCEPT.test(nm) ? "aceptar" : "";
        parts.push(reg(b) + (kind ? " [" + kind + "]" : "") + (nm ? ' "' + nm + '"' : ""));
      }
      L.push("AVISO " + (++k) + ': "' + t + '" botones: ' + (parts.join("; ") || "ninguno"));
    }
    return { text: L.length ? L.join("\n") : "Sin avisos ni dialogos visibles.", n: L.length, doc: DOC };
  }

  async function key(m) {
    let t = document.activeElement && document.activeElement !== document.body ? document.activeElement : document.body;
    if ((m.n !== undefined && m.n !== null && m.n !== "") || m.en) {
      t = target(m, "any").el;
      try { t.focus({ preventScroll: false }); } catch (e) { /* ignore */ }
    }
    if (/(^|\+)Enter$/.test(String(m.key))) watch();
    const h0 = hookLog.length;
    pressKey(t, String(m.key || ""));
    await sleep(60);
    const notes = await hookNotes(h0, m);
    return { text: "tecla " + m.key + (t !== document.body ? " en " + reg(t) + (name(t) ? ' "' + name(t) + '"' : "") : "") + (notes ? "; " + notes : ""), doc: DOC };
  }

  B.runtime.onMessage.addListener((m, _s, send) => {
    if (!m || !m.aura) return;
    (async () => {
      try {
        switch (m.aura) {
<<<<<<< windows
          case "read": { const r = await read(m); r.doc = DOC; send(r); break; }
=======
          case "read": send(read(m)); break;
          case "view": send(view(m)); break;
          case "find": send(find(m)); break;
          case "seen": send(seen(m)); break;
>>>>>>> linux_1.5.0
          case "avisos": send(avisos()); break;
          case "click": send(await click(m)); break;
          case "aim": send(aim(m)); break;
          case "under": send(under(m)); break;
          case "landed": send(await landed(m)); break;
          case "type": send(await type(m)); break;
          case "fill": send(await fill(m)); break;
          case "upload": send(await upload(m)); break;
          case "images": send(images(m)); break;
          case "media": send(await media(m)); break;
          case "mstate": send(mstate()); break;
          case "menudl": send(await menuDl(m)); break;
          case "reg": send(reg_(m)); break;
          case "mediaurl": send(mediaUrl(m)); break;
          case "fetchdata": send(await fetchData(m)); break;
          case "settle": send(await settle(m)); break;
<<<<<<< windows
          case "key": send(await key(m)); break;
          case "scroll": send(scroll(m)); break;
=======
          case "key": { watch(); const t = focused();
                        pressKey(t, String(m.key || "")); send({ text: "tecla " + m.key }); break; }
          case "scroll": watch(); send(scroll(m)); break;
>>>>>>> linux_1.5.0
          default: send({ error: "comando desconocido" });
        }
      } catch (e) { send({ error: String((e && e.message) || e), doc: DOC }); }
    })();
    return true;
  });
})();
