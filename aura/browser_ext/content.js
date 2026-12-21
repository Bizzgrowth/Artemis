// Aura browser bridge: content script (isolated world). Numbered elements live in a WeakRef map.
// Numbers are stable for the life of the page (a later read gives the same element the same number); every reply
// carries the page's DOC id so the background can tell a number from another page (it navigated) apart.
(() => {
  if (window.__auraBridge) return;
  window.__auraBridge = true;
  const B = (typeof browser !== "undefined" && browser.runtime) ? browser : chrome;  // browser.* / chrome.* shim
  const DOC = Math.random().toString(36).slice(2, 10);
  const map = new Map();      // number -> WeakRef(element) | {url, k, ref?}
  const ids = new WeakMap();  // element -> number
  let next = 1;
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
    const field = /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) || /^(textbox|searchbox|combobox|listbox|spinbutton|slider|radiogroup)$/.test(el.getAttribute("role") || "");
    if (!n && !field) n = el.innerText || el.textContent || "";
    if (!norm(n)) n = el.getAttribute("title") || el.getAttribute("alt") || el.querySelector?.("img[alt]")?.alt ||
      el.querySelector?.("svg title")?.textContent || el.getAttribute("placeholder") || el.getAttribute("aria-placeholder") ||
      (field ? nearText(el) : "") || el.getAttribute("name") || "";
    n = norm(n);
    const ro = role(el), listy = /^(row|listitem|option|treeitem|gridcell)$/.test(ro);
    // a row of a list (a mail, a file): its end usually holds the time, which tells the newest one apart
    if (listy && n.length > 90) n = n.slice(0, 72) + " … " + n.slice(-14);
    else n = cut(n, listy ? 90 : 48);
    // a control repeated on every row of a table («Seleccionar fila», «Ver», «Más acciones») says nothing alone: its
    // row goes in its name, so each one is told apart and all are listed (Linux 20/12 20:16: she ticked the wrong row)
    if (!own && /^(checkbox|radio|switch|button|menuitem)$/.test(ro) && !/^(TD|TH)$/.test(el.tagName)) {  // a cell is the row itself
      const rt = rowText(el, n);
      if (rt) n = (n ? n + " · " : "") + rt;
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
    if (!n) { n = next++; ids.set(el, n); map.set(n, new WeakRef(el)); }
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
  const TYPED = /^(email|number|date|datetime-local|time|month|week|tel|url|search|password|range|color)$/;
  function shownValue(el) {
    if (el.tagName === "SELECT") return [...el.selectedOptions].map(o => norm(o.text)).join(", ");
    if (el.value !== undefined && el.tagName !== "BUTTON") return el.value;
    if (el.isContentEditable) return el.textContent;
    return el.getAttribute("aria-valuetext") || el.getAttribute("aria-valuenow") || "";
  }
  function line(el, tag) {
    const n = reg(el), ro = role(el);
    let s = n + " " + ro;
    if (el.tagName === "INPUT" && TYPED.test((el.type || "").toLowerCase()) && ro === "input") s += ":" + el.type.toLowerCase();
    const nm = name(el);
    if (nm) s += ' "' + nm + '"';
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
    if (el.disabled || el.getAttribute("aria-disabled") === "true") s += " (off)";
    if (el.getAttribute("aria-selected") === "true" || el.getAttribute("aria-pressed") === "true" || el.getAttribute("aria-expanded") === "true") s += " [on]";
    if (el.required || el.getAttribute("aria-required") === "true") s += " [req]";
    for (const f of facts(el)) s += " [" + f + "]";
    if (opensOnDbl(el)) s += " [dbl]";
    return s + hid + (tag || "");
  }
  const openDialogs = () => deepAll(DLG).filter(isVisible);
  // modal = the page behind it must not be touched: aria-modal / :modal, or a dialog that covers a good part of the view
  function isModal(d) {
    if (d.getAttribute("aria-modal") === "true") return true;
    try { if (d.matches(":modal")) return true; } catch (e) { /* old engines */ }
    const r = d.getBoundingClientRect();
    return r.width * r.height >= 0.2 * innerWidth * innerHeight && /^(fixed|absolute)$/.test(cssOf(d).position);
  }
  const dlgTitle = d => cut(norm(d.getAttribute("aria-label") || d.querySelector("h1,h2,h3,[role=heading]")?.textContent || ""), 60);
  const topDialog = () => { const dl = openDialogs(); return dl.length ? dl[dl.length - 1] : null; };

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
  }

  const NAMED = /^(input|select|textbox|combobox|checkbox|radio|switch|slider|searchbox|file|spinbutton)$/;
  // viewport order: row by row (10 px rows), left to right
  const byView = (a, b) => (Math.round(a.r.top / 10) - Math.round(b.r.top / 10)) || (a.r.left - b.r.left);

  // numbered lines for a list of elements; icons without a name and repeated lines are dropped
  function lines(els, tag, budget, max) {
    const seen = new Map(), out = [], cnt = new Map(); let used = 0;
    for (const el of els.slice(0, 200)) { const k = name(el); if (k) cnt.set(k, (cnt.get(k) || 0) + 1); }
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
      out.push(ln); used += ln.length + 1;
    }
    return { out, used };
  }

  const controlsOf = d => deepAll(SEL).filter(el => within(d, el) && isVisible(el)).map(el => ({ el, r: absRect(el) })).sort(byView).map(x => x.el);

  function read(a) {
    if (a.en) return find(a);
    const top = topDialog();
    const modal = !!top && isModal(top);
    const sy = scrollY, mh = document.documentElement.scrollHeight;
    const L = [];
    const head = (document.title ? cut(norm(document.title), 80) : "") + " | " + location.host + location.pathname.slice(0, 50) +
      " | scroll " + Math.round(100 * (sy + innerHeight) / Math.max(mh, 1)) + "%";
    L.push(head);
    let used = head.length;
    if (top) {
      L.push("DIALOGO abierto: " + dlgTitle(top));
      const d = lines(controlsOf(top), " @dialogo", 1800);
      L.push(...d.out); used += d.used + 30;
    }
    let bg = [], offscreen = 0;
    for (const el of deepAll(SEL)) {
      if (!isVisible(el) || el.closest("[inert]") || (top && within(top, el))) continue;
      const r = absRect(el);
      if (inView(r)) bg.push({ el, r }); else offscreen++;
    }
    if (modal) {
      L.push("FONDO inerte: " + bg.length + " controles tapados por el dialogo; no los pulses. Usa los del dialogo (Escape lo cierra).");
      used += 110;
    } else {
      bg.sort(byView);
      const b = lines(bg.map(x => x.el), "", 2700 - used);
      L.push(...b.out); used += b.used;
      if (offscreen) L.push("(+" + offscreen + " fuera de pantalla: desplaza o leer en=texto)");
    }
    const room = Math.min(3800 - used - 40, 1300);
    if (room > 150) {
      const txt = textIn(top || document.querySelector("main,[role=main]") || document.body, room);
      if (txt) L.push("TEXTO: " + txt);
    }
    return { text: L.join("\n") };
  }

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
    const top = topDialog();
    if (top && !within(top, el) && isModal(top)) return top;
    const [x, y] = center(el), h = pointAt(el, x, y);
    if (h && !(within(el, h) || within(h, el))) {
      const d = h.closest(DLG);
      if (d && !within(d, el)) return d;
    }
    return null;
  }
  async function realClick(el, double) {
    el.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
    const blk = blockedBy(el);
    if (blk) {
      const ctl = lines(controlsOf(blk), " @dialogo", 700).out;
      throw new Error('"' + name(el) + '" esta tapado por el dialogo "' + dlgTitle(blk) + '" (el fondo esta inerte). ' +
        "Pulsa uno de sus botones: " + (ctl.join("; ") || "ninguno (prueba Escape)"));
    }
    const [x, y] = center(el);
    let t = pointAt(el, x, y);
    if (!t || !(within(el, t) || within(t, el))) t = el;
    const base = { clientX: x, clientY: y, screenX: x, screenY: y, button: 0, pointerId: 1, pointerType: "mouse", isPrimary: true };
    // hover first: menus and players that only react to the pointer arriving
    fire(t, "pointerover", base, PointerEvent); fire(t, "pointerenter", base, PointerEvent, false);
    fire(t, "mouseover", base); fire(t, "mouseenter", base, MouseEvent, false);
    fire(t, "pointermove", base, PointerEvent); fire(t, "mousemove", base);
    await sleep(30);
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
  }

  // DOM activity since the action: settle() (asked by the background) waits until it is quiet; added = new visible text
  let cur = null;
  function watch() {
    if (cur) cur.obs.disconnect();
    const w = cur = { last: Date.now(), muts: 0, t0: Date.now(), added: [] };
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
    w.obs.observe(document, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["open", "aria-modal", "hidden", "style", "class"] });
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
    return new Promise(res => {
      const iv = setInterval(() => {
        const now = Date.now(), quiet = now - w.last;
        const fastOk = a.fast && w.muts === 0 && now - w.t0 >= 120;
        if (fastOk || (quiet >= a.quiet && document.readyState === "complete") || now - w.t0 >= a.max) {
          clearInterval(iv); w.obs.disconnect(); if (cur === w) cur = null;
          const top = topDialog();
          res({ dialog: top ? dlgTitle(top) || "si" : "", muts: w.muts, added: a.fast === false ? "" : addedText(w), doc: DOC });
        }
      }, 30);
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
  async function click(a) {
    const { el, note } = target(a, "click");
    const nm = name(el), t0 = Date.now(), s0 = snap(), h0 = hookLog.length;
    const tag = el.tagName, rl = role(el), n = reg(el);
    if (tag === "SELECT") throw new Error('"' + nm + '" es un desplegable: usa escribir n=' + n + " texto=<opción> (opciones: " + [...el.options].slice(0, 12).map(o => norm(o.text)).join(", ") + ")");
    if (tag === "INPUT" && el.type === "file") throw new Error('"' + nm + '" es para adjuntar un archivo: usa subir n=' + n + " archivo=<ruta>");
    const w = watch();
    const lk = linkOf(el);
    const plain = /^(BUTTON|INPUT|SELECT|TEXTAREA|A|SUMMARY)$/.test(tag) || /^(button|link|checkbox|radio|switch|tab|menuitem|combobox|textbox|searchbox|slider)$/.test(rl);
    const changed = async () => {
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
      const r = await B.runtime.sendMessage({ auraOpen: true, url: lk.url });
      return { ...(await out("href", true)), text: "enlace a pestaña nueva «" + cut(nm, 30) + "»" + (r && r.id ? "" : " (no se pudo)") };
    }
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

  async function type(a) {
    const { el, note } = target(a, "campo");
    const txt = String(a.text ?? "");
    // a whole one-time code into one of its boxes: one character per box, from the first box (never echoed)
    const code = txt.replace(/[\s-]/g, ""), row = code.length > 1 ? codeBoxes(el) : [];
    if (row.length >= 4) {
      const i0 = code.length === row.length ? 0 : row.indexOf(el);
      if (i0 + code.length > row.length) throw new Error("el código tiene " + code.length + " caracteres y hay " + (row.length - i0) + " casillas");
      if (a.enter) watch();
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
      } else if (b && b.score > 1 && !im.currentSrc) u = b.u;
      add(u, w, h, im.alt || im.title, "img", im);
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
    const n = next++; map.set(n, { url, k }); return n;
  }
  function images(a) {
    let items = mediaItems();
    const have = new Set(items.map(x => x.u));
    for (const x of a.net || []) if (!have.has(x.url)) items.push({ u: x.url, w: 0, h: 0, alt: "", k: "red", size: x.size, el: null });
    items.sort((x, y) => (y.w * y.h || (y.size || 0) / 20) - (x.w * x.h || (x.size || 0) / 20));
    const total = items.length;
    items = items.slice(0, 12);
    const L = [(document.title ? cut(norm(document.title), 50) : "") + " | " + items.length + " de " + total + " imagenes/videos, mayor primero (descargar n=...)"];
    for (const it of items) {
      const n = it.el ? reg(it.el) : regUrl(it.u, it.k);
      if (it.el) map.set(n, { url: it.u, k: it.k, ref: new WeakRef(it.el) });  // the URL picked here wins over the element
      L.push(n + " " + it.k + (it.w ? " " + it.w + "x" + it.h : it.size ? " " + Math.round(it.size / 1024) + "KB" : "") +
             (it.alt ? ' "' + it.alt + '"' : "") + " " + cut(it.u, 110));
    }
    if (total === 0) L.push("(ninguna visible; prueba red tipo=imagen)");
    return { text: L.join("\n"), doc: DOC };
  }
  function reg_(a) { return { ns: (a.items || []).map(x => regUrl(x.url, x.k)), doc: DOC }; }
  function mediaUrl(a) {
    const v = map.get(Number(a.n));
    if (!v) throw new Error("numero " + a.n + " desconocido: usa imagenes o leer primero");
    if (v.url) return { url: v.url, kind: v.k };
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
    if (!u) throw new Error("el elemento " + a.n + " no es una imagen, un video ni un enlace a un archivo: usa imagenes o pulsar");
    return { url: u, kind: t === "VIDEO" ? "video" : "el" };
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
    const st = m.ended ? "terminado" : m.paused ? "en pausa" : (m.readyState < 3 ? "cargando" : "sonando");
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
  function parseSeek(v, cur) {
    v = String(v ?? "").trim();
    if (/^[+-]/.test(v)) return cur + Number(v);
    if (v.includes(":")) return v.split(":").reduce((a, x) => a * 60 + Number(x), 0);
    return Number(v);
  }
  async function media(a) {
    let ms = mediaEls();
    // a player page builds its <video> after it loads (Netflix: ~2-4 s after /watch): wait, do not say «no hay»
    for (let i = 0; !ms.length && i < 25; i++) { await new Promise(r => setTimeout(r, 200)); ms = mediaEls(); }
    if (!ms.length) throw new Error("no hay video ni audio en esta pagina (esperé 5 s)");
    const m = ms[0], op = String(a.op || "estado").toLowerCase(), val = a.valor;
    let note = "";
    if (op === "estado") return { text: mediaLine(m) };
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
    } else if (op === "pause" || op === "pausa") {
      if (m.paused) note = "ya estaba en pausa"; else { m.pause(); note = "en pausa"; }
    } else if (op === "seek" || op === "ir") {
      const t = parseSeek(val, m.currentTime);
      if (!isFinite(t)) throw new Error("seek necesita valor: segundos, +10, -10 o m:ss");
      m.currentTime = Math.max(0, isFinite(m.duration) ? Math.min(t, m.duration) : t); note = "salté a " + clock(m.currentTime);
    } else if (op === "volumen") {
      const v = Number(val); if (!(v >= 0 && v <= 100)) throw new Error("volumen: 0 a 100");
      m.volume = v / 100; if (v > 0) m.muted = false; note = "volumen " + Math.round(v) + "%";
    } else if (op === "silencio") {
      const want = /^(no|false|0|quitar)$/i.test(String(val || "")) ? false : true;
      m.muted = want; note = want ? "silenciado" : "con sonido";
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
    } else throw new Error("media op: estado|play|pause|seek|volumen|silencio|pantalla_completa");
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
          case "read": { const r = await read(m); r.doc = DOC; send(r); break; }
          case "avisos": send(avisos()); break;
          case "click": send(await click(m)); break;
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
          case "key": send(await key(m)); break;
          case "scroll": send(scroll(m)); break;
          default: send({ error: "comando desconocido" });
        }
      } catch (e) { send({ error: String((e && e.message) || e), doc: DOC }); }
    })();
    return true;
  });
})();
