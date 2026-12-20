// Aura browser bridge: content script (isolated world). Numbered elements live in a WeakRef map.
(() => {
  if (window.__auraBridge) return;
  window.__auraBridge = true;
  const B = (typeof browser !== "undefined" && browser.runtime) ? browser : chrome;  // browser.* / chrome.* shim
  let map = new Map();      // number -> WeakRef(element)
  let ids = new WeakMap();  // element -> number
  let next = 1;
  const MAXEL = 55;

  const norm = s => (s || "").replace(/\s+/g, " ").trim();
  const cut = (s, n) => s.length > n ? s.slice(0, n - 1) + "…" : s;
  const isVisible = el => {
    if (!el.isConnected) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const cs = getComputedStyle(el);
    return cs.visibility !== "hidden" && cs.display !== "none" && cs.opacity !== "0";
  };
  const inView = r => r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth;

  const SEL = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[contenteditable=""],[contenteditable=true],' +
    '[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[role=radio],[role=switch],[role=option],' +
    '[role=combobox],[role=textbox],[role=searchbox],[role=slider],[onclick],[tabindex]:not([tabindex="-1"]),' +
    '[role=row][tabindex],[role=row][aria-selected],[role=treeitem],[role=gridcell][tabindex],[role=listitem][tabindex],tr[tabindex],[ondblclick]';
  const DLG = 'dialog[open],[role=dialog],[role=alertdialog],[aria-modal=true]';

  function name(el) {
    let n = el.getAttribute("aria-label");
    if (!n) {
      const lb = el.getAttribute("aria-labelledby");
      if (lb) n = lb.split(/\s+/).map(i => document.getElementById(i)?.textContent || "").join(" ");
    }
    if (!n && el.labels && el.labels.length) {  // label text without the controls nested in it (select options...)
      const c = el.labels[0].cloneNode(true);
      c.querySelectorAll("select,input,textarea,button").forEach(x => x.remove());
      n = c.textContent;
    }
    if (!n) n = el.tagName === "INPUT" && /^(button|submit|reset)$/i.test(el.type) ? el.value : "";
    if (!n) n = el.innerText || el.textContent || "";
    if (!norm(n)) n = el.getAttribute("title") || el.getAttribute("alt") || el.querySelector("img[alt]")?.alt ||
      el.querySelector("svg title")?.textContent || el.getAttribute("placeholder") || el.getAttribute("name") || "";
    return cut(norm(n), 48);
  }
  function role(el) {
    const r = el.getAttribute("role"), t = el.tagName;
    if (r) return r;
    if (t === "A") return "link";
    if (t === "BUTTON" || t === "SUMMARY") return "button";
    if (t === "SELECT") return "select";
    if (t === "TR") return "row";
    if (t === "TEXTAREA") return "input";
    if (t === "INPUT") { const ty = (el.type || "text").toLowerCase(); return ["checkbox", "radio"].includes(ty) ? ty : /^(button|submit|reset|image)$/.test(ty) ? "button" : "input"; }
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
  // rows/cells/items that are selected by one click and opened by a double click (file lists, tables, mail rows)
  const opensOnDbl = el => /^(row|gridcell|cell|option|treeitem|listitem|item)$/.test(role(el)) || el.hasAttribute("ondblclick") ||
    (el.tagName === "LI" && el.hasAttribute("tabindex")) || (el.hasAttribute("aria-selected") && !/^(tab|button|link)$/.test(role(el)));
  function line(el, tag) {
    const n = reg(el), ro = role(el);
    let s = n + " " + ro;
    const nm = name(el);
    if (nm) s += ' "' + nm + '"';
    if (ro === "input" || ro === "select" || ro === "textbox" || ro === "combobox") {
      const v = el.value !== undefined ? el.value : (el.isContentEditable ? el.textContent : "");
      if (v && el.type !== "password") s += " =" + JSON.stringify(cut(norm(v), 30));
    }
    if (el.checked) s += " [x]";
    if (el.disabled || el.getAttribute("aria-disabled") === "true") s += " (off)";
    if (el.getAttribute("aria-selected") === "true" || el.getAttribute("aria-pressed") === "true") s += " [on]";
    for (const f of facts(el)) s += " [" + f + "]";
    if (opensOnDbl(el)) s += " [dbl]";
    return s + (tag || "");
  }
  const openDialogs = () => [...document.querySelectorAll(DLG)].filter(isVisible);
  // modal = the page behind it must not be touched: aria-modal / :modal, or a dialog that covers a good part of the view
  function isModal(d) {
    if (d.getAttribute("aria-modal") === "true") return true;
    try { if (d.matches(":modal")) return true; } catch (e) { /* old engines */ }
    const r = d.getBoundingClientRect();
    return r.width * r.height >= 0.2 * innerWidth * innerHeight && /^(fixed|absolute)$/.test(getComputedStyle(d).position);
  }
  const dlgTitle = d => cut(norm(d.getAttribute("aria-label") || d.querySelector("h1,h2,h3,[role=heading]")?.textContent || ""), 60);

  function textIn(root, cap) {
    const out = []; let len = 0, seen = 0;
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode: n => /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(n.parentElement?.tagName || "SCRIPT") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
    const okp = new Map();
    let n;
    while ((n = w.nextNode()) && len < cap && seen++ < 6000) {
      const t = norm(n.nodeValue);
      if (t.length < 2) continue;
      const p = n.parentElement;
      let ok = okp.get(p);
      if (ok === undefined) { const r = p.getBoundingClientRect(); ok = r.width > 0 && r.height > 0 && inView(r) && isVisible(p); okp.set(p, ok); }
      if (!ok) continue;
      out.push(t); len += t.length + 1;
    }
    return cut(out.join(" "), cap);
  }

  const NAMED = /^(input|select|textbox|combobox|checkbox|radio|switch|slider|searchbox)$/;
  // viewport order: row by row (10 px rows), left to right
  const byView = (a, b) => (Math.round(a.r.top / 10) - Math.round(b.r.top / 10)) || (a.r.left - b.r.left);

  // numbered lines for a list of elements; icons without a name and repeated lines are dropped
  function lines(els, tag, budget) {
    const seen = new Map(), out = []; let used = 0;
    for (const el of els) {
      if (out.length >= MAXEL) break;
      const ro = role(el), nm = name(el);
      if (!nm && !NAMED.test(ro)) continue;
      const k = ro + "|" + nm;
      if (nm && (seen.get(k) || 0) >= 2) continue;
      seen.set(k, (seen.get(k) || 0) + 1);
      const ln = line(el, tag);
      if (used + ln.length + 1 > budget) break;
      out.push(ln); used += ln.length + 1;
    }
    return { out, used };
  }

  function controlsOf(d) {
    return [...d.querySelectorAll(SEL)].filter(isVisible).map(el => ({ el, r: el.getBoundingClientRect() })).sort(byView).map(x => x.el);
  }

  function read(a) {
    map = new Map(); ids = new WeakMap(); next = 1;
    const dl = openDialogs();
    const top = dl.length ? dl[dl.length - 1] : null;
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
    for (const el of document.querySelectorAll(SEL)) {
      if (!isVisible(el) || el.closest("[inert]") || (top && top.contains(el))) continue;
      const r = el.getBoundingClientRect();
      if (inView(r)) bg.push({ el, r }); else offscreen++;
    }
    if (modal) {
      L.push("FONDO inerte: " + bg.length + " controles tapados por el dialogo; no los pulses. Usa los del dialogo (Escape lo cierra).");
      used += 110;
    } else {
      bg.sort(byView);
      const b = lines(bg.map(x => x.el), "", 2700 - used);
      L.push(...b.out); used += b.used;
      if (offscreen) L.push("(+" + offscreen + " fuera de pantalla: desplaza)");
    }
    const room = Math.min(3800 - used - 40, 1300);
    if (room > 150) {
      const txt = textIn(top || document.querySelector("main,[role=main]") || document.body, room);
      if (txt) L.push("TEXTO: " + txt);
    }
    return { text: L.join("\n") };
  }

  function byNum(a) {
    const n = Number(a.n);
    const v = map.get(n), el = v ? (v.deref ? v.deref() : v.ref && v.ref.deref()) : null;
    if (!el || !el.isConnected) throw new Error("elemento " + n + " ya no existe: vuelve a leer");
    return el;
  }
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  function fire(el, type, init, C, bubbles) {
    el.dispatchEvent(new (C || MouseEvent)(type, { bubbles: bubbles !== false, cancelable: true, composed: true, view: window, ...init }));
  }
  function center(el) {
    const r = el.getBoundingClientRect();
    return [Math.round(Math.min(Math.max(r.left + r.width / 2, 1), innerWidth - 1)),
            Math.round(Math.min(Math.max(r.top + r.height / 2, 1), innerHeight - 1))];
  }
  // the modal (if any) that keeps this element from receiving the click
  function blockedBy(el) {
    const dl = openDialogs();
    const top = dl.length ? dl[dl.length - 1] : null;
    if (top && !top.contains(el) && isModal(top)) return top;
    const [x, y] = center(el), h = document.elementFromPoint(x, y);
    if (h && !(el.contains(h) || h.contains(el))) {
      const d = h.closest(DLG);
      if (d && !d.contains(el)) return d;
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
    let t = document.elementFromPoint(x, y);
    if (!t || !(el.contains(t) || t.contains(el))) t = el;
    const base = { clientX: x, clientY: y, screenX: x, screenY: y, button: 0, pointerId: 1, pointerType: "mouse", isPrimary: true };
    // hover first: menus and players that only react to the pointer arriving
    fire(t, "pointerover", base, PointerEvent); fire(t, "pointerenter", base, PointerEvent, false);
    fire(t, "mouseover", base); fire(t, "mouseenter", base, MouseEvent, false);
    fire(t, "pointermove", base, PointerEvent); fire(t, "mousemove", base);
    await sleep(30);
    fire(t, "pointerdown", { ...base, buttons: 1 }, PointerEvent);
    fire(t, "mousedown", { ...base, buttons: 1 });
    try { el.focus({ preventScroll: true }); } catch (e) { /* not focusable */ }
    if (!document.hasFocus() && document.activeElement === el) {  // the window is not in front (we never raise it): focus events do not fire by themselves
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
    pressKey(document.activeElement || el, key);
  }

  // DOM activity since the action: settle() (asked by the background) waits until it is quiet
  let cur = null;
  function watch() {
    if (cur) cur.obs.disconnect();
    const w = cur = { last: Date.now(), muts: 0, t0: Date.now() };
    w.obs = new MutationObserver(ml => {
      for (const m of ml) if (m.type !== "attributes" || m.target.matches?.(DLG) || m.attributeName === "open") { w.last = Date.now(); w.muts++; return; }
    });
    w.obs.observe(document, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["open", "aria-modal", "hidden"] });
    return w;
  }
  function settle(a) {
    const w = cur || watch();
    return new Promise(res => {
      const iv = setInterval(() => {
        const now = Date.now(), quiet = now - w.last;
        const fastOk = a.fast && w.muts === 0 && now - w.t0 >= 120;
        if (fastOk || (quiet >= a.quiet && document.readyState === "complete") || now - w.t0 >= a.max) {
          clearInterval(iv); w.obs.disconnect(); if (cur === w) cur = null;
          const dl = openDialogs();
          res({ dialog: dl.length ? dlgTitle(dl[dl.length - 1]) || "si" : "", muts: w.muts });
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
    const el = byNum(a), nm = name(el), t0 = Date.now(), s0 = snap();
    const w = watch();
    const lk = linkOf(el);
    const tag = el.tagName, rl = role(el);
    const plain = /^(BUTTON|INPUT|SELECT|TEXTAREA|A|SUMMARY)$/.test(tag) || /^(button|link|checkbox|radio|switch|tab|menuitem|combobox|textbox|searchbox|slider)$/.test(rl);
    const changed = async () => {
      await sleep(190);
      return w.muts > 0 || snap() !== s0 || await outside(t0);
    };
    const out = (how, ch, hint) => ({ text: "clic en " + a.n + (nm ? ' "' + nm + '"' : "") + (how === "dblclick" && a.doble ? " (doble)" : ""),
      label: nm, changed: ch, how, hint });
    if (lk && lk.blank) {  // untrusted clicks cannot open pop-ups: the browser opens the tab
      const r = await B.runtime.sendMessage({ auraOpen: true, url: lk.url });
      return { ...out("href", true), text: "enlace a pestaña nueva «" + cut(nm, 30) + "»" + (r && r.id ? "" : " (no se pudo)") };
    }
    const wantDouble = /^(si|sí|true|1|yes)$/i.test(String(a.doble || ""));
    await realClick(el, wantDouble);
    if (await changed()) return out(wantDouble ? "dblclick" : "click", true);
    if (plain && !wantDouble) {  // buttons and links: never retried (a second press could toggle it back)
      return out("click", false, rl === "link" || tag === "A" ? "el enlace no hizo nada" : "el boton no cambio la pagina");
    }
    if (!wantDouble) {  // rows/items: one click only selected them. 1) their link, 2) double click, 3) Enter
      if (lk && !lk.blank && lk.url !== location.href) { location.assign(lk.url); return out("href", true); }
      await realClick(el, true);
      if (await changed()) return out("dblclick", true);
      pressOn(el, "Enter");
      if (await changed()) return out("enter", true);
    }
    const sel = el.getAttribute("aria-selected") === "true" || el.matches(".selected,[data-selected=true]");
    return out("click", false, sel ? "solo quedo seleccionado (probe clic, doble clic y Enter)" : "ni clic, doble clic ni Enter cambiaron nada");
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
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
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
    if (!plain || txt.length > 150) {  // long text or special types: one insertion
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

  async function type(a) {
    const el = byNum(a), txt = String(a.text ?? "");
    el.scrollIntoView({ block: "center", behavior: "instant" });
    const blk = blockedBy(el);
    if (blk) throw new Error('"' + name(el) + '" esta tapado por el dialogo "' + dlgTitle(blk) + '": escribe en un campo del dialogo o cierralo.');
    if (a.enter) watch();
    el.focus();
    if (el.isContentEditable) {
      document.execCommand("selectAll", false);
      if (!document.execCommand("insertText", false, txt)) { el.textContent = txt; el.dispatchEvent(inputEv("input", txt, "insertText")); }
    } else if (el.tagName === "SELECT") {
      const o = [...el.options].find(o => norm(o.text).toLowerCase() === norm(txt).toLowerCase() || o.value === txt) ||
                [...el.options].find(o => norm(o.text).toLowerCase().includes(norm(txt).toLowerCase()));
      if (!o) throw new Error("no hay opcion " + txt);
      el.value = o.value; el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true }));
    } else {
      typeChars(el, txt);
      el.dispatchEvent(new Event("change", { bubbles: true }));
    }
    let extra = "";
    if (a.enter) {
      const prevented = pressKey(el, "Enter");
      if (!prevented && el.form) { el.form.requestSubmit(); }
      extra = " + Enter";
    }
    return { text: "escrito en " + a.n + extra, label: name(el) };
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
    for (const im of document.images) {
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
    for (const v of document.querySelectorAll("video")) {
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
    return { text: L.join("\n") };
  }
  function reg_(a) { return { ns: (a.items || []).map(x => regUrl(x.url, x.k)) }; }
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
    if (!u) { const m = /url\((['"]?)(.*?)\1\)/.exec(getComputedStyle(el).backgroundImage || ""); if (m) u = abs(m[2]); }
    if (!u && /(^|\.)drive\.google\.com$/.test(location.host)) {  // a Drive row: its file id gives the cookie-bearing download URL
      const id = el.closest("[data-id]")?.getAttribute("data-id");
      const folder = /carpeta|folder/i.test(el.getAttribute("aria-label") || el.innerText || "");
      if (id && !folder && /^[\w-]{15,}$/.test(id)) return { url: "https://drive.usercontent.google.com/download?id=" + id + "&export=download&confirm=t", kind: "drive" };
      return { menu: true };  // folders (zip) and rows without id: the page's own menu
    }
    if (!u) throw new Error("el elemento " + a.n + " no es una imagen ni un video: usa imagenes");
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
    const out = [];
    const scan = doc => {
      for (const m of doc.querySelectorAll("video,audio")) out.push(m);
      for (const f of doc.querySelectorAll("iframe")) { try { if (f.contentDocument) scan(f.contentDocument); } catch (e) { /* cross-origin */ } }
    };
    scan(document);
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
    return { text: L.length ? L.join("\n") : "Sin avisos ni dialogos visibles.", n: L.length };
  }

  B.runtime.onMessage.addListener((m, _s, send) => {
    if (!m || !m.aura) return;
    (async () => {
      try {
        switch (m.aura) {
          case "read": send(read(m)); break;
          case "avisos": send(avisos()); break;
          case "click": send(await click(m)); break;
          case "type": send(await type(m)); break;
          case "images": send(images(m)); break;
          case "media": send(await media(m)); break;
          case "mstate": send(mstate()); break;
          case "menudl": send(await menuDl(m)); break;
          case "reg": send(reg_(m)); break;
          case "mediaurl": send(mediaUrl(m)); break;
          case "fetchdata": send(await fetchData(m)); break;
          case "settle": send(await settle(m)); break;
          case "key": { if (/(^|\+)Enter$/.test(String(m.key))) watch(); const t = document.activeElement && document.activeElement !== document.body ? document.activeElement : document.body;
                        pressKey(t, String(m.key || "")); send({ text: "tecla " + m.key }); break; }
          case "scroll": send(scroll(m)); break;
          default: send({ error: "comando desconocido" });
        }
      } catch (e) { send({ error: String((e && e.message) || e) }); }
    })();
    return true;
  });
})();
