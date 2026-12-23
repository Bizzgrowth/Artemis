// Status popup: reads the background's state. Nothing here touches pages.
const B = (typeof browser !== "undefined" && browser.runtime) ? browser : chrome;
const $ = id => document.getElementById(id);
const NAMES = { brave: "Brave", chrome: "Google Chrome", chromium: "Chromium", edge: "Microsoft Edge", vivaldi: "Vivaldi",
  opera: "Opera", firefox: "Firefox", librewolf: "LibreWolf" };
const ago = ms => ms < 5000 ? "ahora mismo" : ms < 60000 ? "hace " + Math.round(ms / 1000) + " s" :
  ms < 3600000 ? "hace " + Math.round(ms / 60000) + " min" : "hace " + Math.round(ms / 3600000) + " h";
async function tick() {
  try {
    const s = await B.runtime.sendMessage({ auraStatus: true });
    $("dot").className = s.aura ? "on" : "";
    $("state").textContent = s.aura ? "Conectada a Artemis" : "Artemis no est\u00e1 abierta";
    $("br").textContent = NAMES[s.browser] || s.browser;
    $("last").textContent = s.lastCmd ? ago(s.now - s.lastCmd) + " (" + s.lastName + ")" : "ninguno todav\u00eda";
  } catch (e) { $("state").textContent = "Sin respuesta"; }
}
tick(); setInterval(tick, 1000);
