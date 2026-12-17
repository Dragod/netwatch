// What both pages share: the language (English or Italian, i18n.js), the theme (Carbon's
// g10 or g100: the system's, or light or dark as chosen), the header's right side (whether
// the page hears the monitor, and the settings panel), numbers and times as people read
// them, and the small Carbon pieces both pages draw with.
"use strict";
const NW = (() => {
  const kept = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
  const keep = (k, v) => { try { localStorage.setItem(k, v); } catch { /* a private window: for this page only */ } };
  const $ = (id) => document.getElementById(id);
  const el = (tag, attrs, text, parent) => {
    const e = document.createElement(tag);
    for (const k in attrs || {}) e.setAttribute(k, attrs[k]);
    if (text !== undefined && text !== null) e.textContent = text;
    parent?.appendChild(e);
    return e;
  };
  const NS = "http://www.w3.org/2000/svg";
  /** An SVG element with its attributes, added to `parent`. */
  const svgEl = (tag, attrs, parent) => {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs || {}) e.setAttribute(k, attrs[k]);
    parent?.appendChild(e);
    return e;
  };

  // ---- Language: as chosen, else the browser's ----
  let lang = NW_TEXT[kept("nw-lang")] ? kept("nw-lang") : (navigator.language || "").toLowerCase().startsWith("it") ? "it" : "en";
  const locale = () => (lang === "it" ? "it-IT" : "en-GB");
  // What the words take from the home's settings, by way of the server: the provider ({isp}),
  // the language of the message to it ({letterLang}), how often the public IP is read
  // ({ipEvery}). Kept, so that a page opened again says them before the server answers.
  const site = { isp: kept("nw-isp") || "…", letterLanguage: kept("nw-letter") || "it", ipEvery: 30 };
  /** The words of `key` in the language chosen, each {name} filled from `vars`, else from the settings. */
  const t = (key, vars) => {
    const s = NW_TEXT[lang][key] ?? NW_TEXT.en[key] ?? key;
    const all = { ...site, letterLang: NW_TEXT[lang]["letterLang_" + site.letterLanguage] ?? site.letterLanguage, ...vars };
    return s.replace(/\{(\w+)\}/g, (m, k) => (k in all ? String(all[k]) : m));
  };
  /** The settings as the server says them (config.shown): the page's words follow them. */
  function setSite(s) {
    if (!s?.isp) return;
    const next = { isp: s.isp.name, letterLanguage: s.isp.letterLanguage, ipEvery: s.publicIpEverySec || site.ipEvery };
    if (Object.keys(next).every((k) => next[k] === site[k])) return;
    Object.assign(site, next); keep("nw-isp", site.isp); keep("nw-letter", site.letterLanguage); applyText();
  }
  /** The page's own words: every element with data-i18n (its text) or data-i18n-aria (its name). */
  function applyText() {
    document.documentElement.lang = lang;
    document.querySelectorAll("[data-i18n]").forEach((e) => { e.textContent = t(e.dataset.i18n); });
    document.querySelectorAll("[data-i18n-aria]").forEach((e) => e.setAttribute("aria-label", t(e.dataset.i18nAria)));
  }

  // ---- Theme: "system" follows the computer, "light" and "dark" stay ----
  const THEMES = ["system", "light", "dark"];
  let themeChoice = THEMES.includes(kept("nw-theme")) ? kept("nw-theme") : "system";
  const dark = matchMedia("(prefers-color-scheme: dark)");
  let printing = false; // paper is always light
  const theme = () => (!printing && (themeChoice === "dark" || (themeChoice === "system" && dark.matches)) ? "g100" : "g10");
  const applyTheme = () => {
    document.body.classList.remove("cds--g10", "cds--g100");
    document.body.classList.add("cds--" + theme());
    document.documentElement.style.colorScheme = theme() === "g100" ? "dark" : "light";
  };
  const changed = () => { applyTheme(); applyText(); drawHeader(); NW.onChange?.(); };
  dark.addEventListener("change", () => { if (themeChoice === "system") changed(); });

  // ---- Numbers and times ----
  const pad2 = (n) => String(n).padStart(2, "0");
  const hm = (ms) => { const d = new Date(ms); return pad2(d.getHours()) + ":" + pad2(d.getMinutes()); };
  const hms = (ms) => hm(ms) + ":" + pad2(new Date(ms).getSeconds());
  const dayName = (ms) => new Date(ms).toLocaleDateString(locale(), { weekday: "short", day: "numeric", month: "short" });
  const when = (ms) => dayName(ms) + ", " + hm(ms);
  const NB = "\u00a0"; // a number and its unit stay on one line
  const dur = (s) => {
    if (s === null || s === undefined) return "–";
    s = Math.round(s);
    if (s < 60) return s + NB + "s";
    const m = Math.floor(s / 60), r = s % 60;
    if (m < 60) return m + NB + "min" + (r ? " " + r + NB + "s" : "");
    return Math.floor(m / 60) + NB + "h" + (m % 60 ? " " + (m % 60) + NB + "min" : "");
  };
  const fmt = (v, unit, dp = 0) => (v === null || v === undefined || Number.isNaN(v) ? "–" : Number(v).toLocaleString(locale(), { maximumFractionDigits: dp }) + (unit ? NB + unit : ""));
  /** How long ago, in words: "3 h 12 min", and past two days "4 days". */
  const ago = (s) => (s < 172800 ? dur(s) : t("nDays", { n: Math.round(s / 86400) }));
  /** A percentage with no space before its sign, as both languages write it on these pages. */
  const pct = (v, dp = 0) => (v === null || v === undefined || Number.isNaN(v) ? "–" : fmt(v, null, dp) + "%");
  const median = (xs) => { if (!xs.length) return null; const s = xs.slice().sort((a, b) => a - b); const i = (s.length - 1) / 2; return (s[Math.floor(i)] + s[Math.ceil(i)]) / 2; };

  // ---- The header's right side: the connection, and the settings panel ----
  let conn = { live: false, key: "connecting" };
  /** Whether the page hears the monitor; `key` its words. */
  function connection(live, key) {
    if (conn.live === live && conn.key === key) return;
    conn = { live, key };
    drawConn();
  }
  function drawConn() {
    const box = $("conn"); if (!box) return;
    box.className = "nw-conn " + (conn.live ? "is-live" : "is-off");
    box.textContent = t(conn.key);
  }
  // Carbon's "Settings, adjust" 20 px: three sliders.
  const SLIDERS = "M30 8h-4.1c-.5-2.3-2.5-4-4.9-4s-4.4 1.7-4.9 4H2v2h14.1c.5 2.3 2.5 4 4.9 4s4.4-1.7 4.9-4H30V8zm-9 4c-1.7 0-3-1.3-3-3s1.3-3 3-3 3 1.3 3 3-1.3 3-3 3zM2 24h4.1c.5 2.3 2.5 4 4.9 4s4.4-1.7 4.9-4H30v-2H15.9c-.5-2.3-2.5-4-4.9-4s-4.4 1.7-4.9 4H2v2zm9-4c1.7 0 3 1.3 3 3s-1.3 3-3 3-3-1.3-3-3 1.3-3 3-3z";
  function drawHeader() {
    const box = $("header-global"); if (!box) return;
    const open = $("prefs")?.classList.contains("cds--header-panel--expanded");
    box.replaceChildren();
    el("div", { id: "conn", role: "status" }, null, box);
    drawConn();
    const btn = el("button", { type: "button", class: "cds--header__action" + (open ? " cds--header__action--active" : ""), "aria-label": t("settings"), "aria-expanded": String(!!open), "aria-controls": "prefs" }, null, box);
    const svg = svgEl("svg", { width: 20, height: 20, viewBox: "0 0 32 32", fill: "currentColor", "aria-hidden": "true" }, btn);
    svgEl("path", { d: SLIDERS }, svg);
    let panel = $("prefs");
    if (!panel) panel = el("div", { id: "prefs", class: "cds--header-panel nw-prefs" }, null, document.querySelector(".cds--header"));
    panel.className = "cds--header-panel nw-prefs" + (open ? " cds--header-panel--expanded" : "");
    panel.setAttribute("aria-label", t("settings"));
    panel.replaceChildren();
    const group = (label, items, on, pick) => {
      const g = el("div", { class: "nw-pref" }, null, panel);
      el("p", { class: "cds--label" }, label, g);
      switcher(el("div", {}, null, g), label, items, on, pick);
    };
    group(t("language"), [["en", "English"], ["it", "Italiano"]], lang, (v) => { lang = v; keep("nw-lang", v); changed(); });
    group(t("theme"), THEMES.map((k) => [k, t("theme" + k[0].toUpperCase() + k.slice(1))]), themeChoice, (v) => { themeChoice = v; keep("nw-theme", v); changed(); });
    if ("Notification" in window) {
      group(t("notifyH"), [["off", t("notifyOff")], ["on", t("notifyOn")]], notifyWanted() ? "on" : "off", async (v) => {
        if (v === "on" && Notification.permission !== "granted") await Notification.requestPermission().catch(() => null);
        keep("nw-notify", v === "on" && Notification.permission === "granted" ? "on" : "off");
        drawHeader();
      });
      el("p", { class: "nw-note" }, Notification.permission === "denied" ? t("notifyDenied") : t("notifyNote"), panel.lastChild);
    }
    btn.addEventListener("click", (ev) => { ev.stopPropagation(); setOpen(!panel.classList.contains("cds--header-panel--expanded")); });
  }
  // ---- Alerts: a notification of the system, from the Live tab that holds the stream ----
  const notifyWanted = () => kept("nw-notify") === "on" && "Notification" in window && Notification.permission === "granted";
  /** Shows a notification if the person asked for them; `tag` replaces one still on screen. */
  function notify(title, body, tag) {
    if (!notifyWanted()) return;
    try { new Notification(title, { body, tag, renotify: true }); } catch { /* the browser refused: nothing to do */ }
  }

  // ---- Paper: printed, or saved as PDF, always in the light theme ----
  function lightForPaper(on) {
    if (printing === on || theme() === "g10" && !printing) { printing = on; return false; }
    printing = on;
    changed();
    return true;
  }
  addEventListener("beforeprint", () => lightForPaper(true));
  addEventListener("afterprint", () => lightForPaper(false));
  /** Saves the page as PDF through the browser's print dialog, its charts drawn light first. */
  function savePdf() {
    const redrawn = lightForPaper(true);
    setTimeout(() => window.print(), redrawn ? 700 : 0); // the charts draw again before the dialog
  }

  function setOpen(open) {
    const panel = $("prefs"), btn = document.querySelector("#header-global .cds--header__action");
    if (!panel || !btn) return;
    panel.classList.toggle("cds--header-panel--expanded", open);
    btn.classList.toggle("cds--header__action--active", open);
    btn.setAttribute("aria-expanded", String(open));
  }
  document.addEventListener("click", (ev) => { if (!ev.target.closest?.("#prefs")) setOpen(false); });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") setOpen(false); });

  /** A small Carbon content switcher: `items` [value, words], the one `on`, `pick` called with a value. */
  function switcher(box, label, items, on, pick) {
    box.replaceChildren();
    box.className = "cds--content-switcher cds--content-switcher--sm";
    box.setAttribute("role", "tablist");
    box.setAttribute("aria-label", label);
    for (const [value, words] of items) {
      const sel = value === on;
      const b = el("button", { type: "button", role: "tab", "aria-selected": String(sel), tabindex: sel ? "0" : "-1", class: "cds--content-switcher-btn" + (sel ? " cds--content-switcher--selected" : "") }, null, box);
      el("span", { class: "cds--content-switcher__label" }, words, b);
      b.addEventListener("click", (ev) => { ev.stopPropagation(); pick(value); });
    }
    // One stop of Tab, the arrows between its choices; the focus stays on the one chosen.
    box.onkeydown = (ev) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[ev.key];
      if (!step) return;
      ev.preventDefault();
      const i = items.findIndex(([v]) => v === on);
      pick(items[(i + step + items.length) % items.length][0]);
      (box.isConnected ? box : $(box.id))?.querySelector('[aria-selected="true"]')?.focus();
    };
  }

  /** A Carbon data table; `numeric` the columns written to the right. Returns the table. */
  function table(box, head, rows, numeric = [], empty = t("nothingYet")) {
    box.replaceChildren();
    if (!rows.length) { el("p", { class: "nw-note" }, empty, box); return null; }
    // One that scrolls is reached with the keyboard too.
    const wrap = el("div", { class: "cds--data-table-content", ...(rows.length > 12 ? { tabindex: "0", role: "region", "aria-label": head.filter(Boolean).join(", ") } : {}) }, null, box);
    const tb = el("table", { class: "cds--data-table cds--data-table--sm" }, null, wrap);
    const tr = el("tr", {}, null, el("thead", {}, null, tb));
    head.forEach((c, i) => { const th = el("th", { class: numeric.includes(i) ? "num" : "", scope: "col" }, null, tr); el("div", { class: "cds--table-header-label" }, c, th); });
    const body = el("tbody", {}, null, tb);
    for (const r of rows) { const row = el("tr", {}, null, body); r.forEach((c, i) => el("td", { class: numeric.includes(i) ? "num" : "" }, c, row)); }
    return tb;
  }

  /** The figures under the band's sentence: [name, value, detail, tone] each. */
  function facts(box, rows) {
    box.replaceChildren();
    for (const [name, value, detail, tone] of rows) {
      const f = el("div", { class: "nw-fact" + (tone ? " is-" + tone : "") }, null, box);
      el("dt", {}, name, f);
      el("dd", { class: "nw-fact-value" }, value, f);
      if (detail) el("dd", { class: "nw-fact-detail" }, detail, f);
    }
  }

  /** A legend: [class of its key, words] each. The key is drawn as the figure draws it. */
  function legend(box, keys) {
    box.replaceChildren();
    for (const [key, words] of keys) { const s = el("span", {}, null, box); el("i", { class: "nw-key nw-key--" + key, "aria-hidden": "true" }, null, s); s.append(words); }
  }

  // ---- The tooltip of the figures drawn here (Carbon's charts have their own) ----
  const hideTip = () => { const tip = $("tip"); if (tip) tip.hidden = true; };
  /** Shows `lines`, the first as a heading, beside the pointer. */
  function showTip(ev, lines) {
    const tip = $("tip");
    tip.replaceChildren(...lines.map((x, i) => el("div", i ? {} : { class: "nw-tip-head" }, x)));
    tip.hidden = false;
    tip.style.left = Math.max(8, Math.min(innerWidth - tip.offsetWidth - 8, ev.clientX + 14)) + "px";
    tip.style.top = Math.max(8, ev.clientY - tip.offsetHeight - 12) + "px";
  }
  /** `lines(x, y)` says what is under the pointer over `node`, in its own pixels, or null. */
  function tipOver(node, lines) {
    const at = (ev) => { const r = node.getBoundingClientRect(), said = lines(ev.clientX - r.left, ev.clientY - r.top); if (said) showTip(ev, said); else hideTip(); };
    node.addEventListener("pointermove", at);
    node.addEventListener("pointerdown", at);
    node.addEventListener("pointerleave", hideTip);
  }

  /** Hours of the day as words, those that touch as one: "between 20:00 and 22:00". */
  function hoursSaid(hours) {
    const spans = [];
    for (const h of hours.slice().sort((a, b) => a - b)) { if (spans.at(-1)?.[1] === h) spans.at(-1)[1] = h + 1; else spans.push([h, h + 1]); }
    return spans.map(([a, b]) => t("betweenHours", { a: pad2(a) + ":00", b: pad2(b % 24) + ":00" })).join(" " + t("and") + " ");
  }

  /** A reading of a speed test, or null where the part failed: nothing arrived at all. */
  const reading = (v) => (v > 0 ? v : null);

  /** Every speed test against the plan, in two charts that each reach their own plan: the
   * downloads, four at once and one alone, and the uploads. `tests` are {ts, down, single,
   * up}, `domain` the stretch shown ([from, to] in ms). */
  function speedPanels(box, tests, plan, domain) {
    box.replaceChildren();
    const C = SPEEDS();
    const panel = (title, most, series) => {
      const main = tests.map((x) => reading(x[series[0].key])).filter((v) => v !== null), mid = median(main);
      const p = el("div", { class: "nw-panel" }, null, box);
      el("h3", { class: "nw-h3" }, title, p);
      const figure = el("p", { class: "nw-figure" }, null, p);
      el("span", { class: "nw-figure-value" }, fmt(mid), figure);
      figure.append(" " + t("ofPlan", { plan: fmt(most) }));
      el("p", { class: "nw-note" }, main.length ? t("medianPanel", { n: main.length, pct: pct((100 * mid) / most), best: fmt(Math.max(...main)) }) : t("noData"), p);
      const data = series.flatMap((s) => tests.map((x) => ({ group: s.name, date: new Date(x.ts), value: reading(x[s.key]) })));
      const holder = el("div", { class: "nw-chart nw-speed" }, null, p);
      el("p", { class: "nw-plan" }, t("planIs", { plan: fmt(most) }), holder);
      const few = tests.length <= 120;
      new Charts.LineChart(el("div", {}, null, holder), { data, options: { ...chartBase(), height: "260px", curve: "curveLinear",
        points: { enabled: few, radius: 2, filled: true, fillOpacity: 1 }, tooltip: { showTotal: false },
        legend: { alignment: "left", truncation: { type: "none" } },
        color: { scale: Object.fromEntries(series.map((s) => [s.name, C[s.key]])) },
        axes: { bottom: { mapsTo: "date", scaleType: "time", domain: domain.map((x) => new Date(x)), ticks: { number: innerWidth < 672 ? 4 : 5 } },
          left: { mapsTo: "value", domain: [0, most], ticks: { number: 5 }, thresholds: [{ value: most, label: t("planIs", { plan: fmt(most) }), fillColor: theme() === "g100" ? "#c6c6c6" : "#525252" }] } } } });
    };
    panel(t("download"), plan.downMbps, [{ key: "down", name: t("colDown4") }, { key: "single", name: t("colDown1") }]);
    panel(t("upload"), plan.upMbps, [{ key: "up", name: t("colUp4") }]);
  }

  /** A speed as a cell of a table: its Mbit/s, or that the part failed. */
  /** Who measured a test: the names of the servers its parts were done by, each once ("–": not said, an older test). */
  const servedBy = (by, names) => [...new Set(Object.values(by || {}).filter(Boolean))].map((id) => names?.[id] || id).join(", ") || "–";
  const speedCell = (v) => (v === null || v === undefined ? "–" : v > 0 ? fmt(v, "Mbit/s") : t("testFailed"));

  /** What every Carbon chart here is given besides its own options. */
  const chartBase = () => ({ theme: theme(), animations: false, grid: { x: { enabled: false } }, toolbar: { enabled: false }, locale: { code: locale() }, legend: { truncation: { type: "none" } },
    timeScale: { addSpaceOnEdges: 0, timeIntervalFormats: {
      "15seconds": { primary: "HH:mm:ss", secondary: "HH:mm:ss" }, minute: { primary: "HH:mm", secondary: "HH:mm" },
      "30minutes": { primary: "HH:mm", secondary: "HH:mm" }, hourly: { primary: "HH:mm", secondary: "HH:mm" },
      daily: { primary: "dd/MM", secondary: "dd/MM" }, monthly: { primary: "MM/yyyy", secondary: "MM" } } } });

  /** The two series' colours, Carbon's blue 60 and gray 50 (blue 50 in the dark). */
  const SERIES = () => (theme() === "g100" ? { internet: "#4589ff", router: "#8d8d8d" } : { internet: "#0f62fe", router: "#8d8d8d" });
  /** The three parts of a speed test: Carbon's blue, magenta and yellow, checked for every
   * pair against colour blindness on each theme's layer. */
  const SPEEDS = () => (theme() === "g100" ? { down: "#4589ff", single: "#ee5396", up: "#b28600" } : { down: "#0f62fe", single: "#9f1853", up: "#b28600" });
  /** A Carbon accordion of one item: `title`, folded until pressed; `onOpen` runs the first
   * time it opens (a chart drawn while folded would be drawn 0 px wide). Returns the box to fill. */
  function folded(box, title, onOpen) {
    box.replaceChildren();
    const ul = el("ul", { class: "cds--accordion cds--accordion--start" }, null, box);
    const li = el("li", { class: "cds--accordion__item" }, null, ul);
    const id = "acc-" + Math.random().toString(36).slice(2);
    const btn = el("button", { type: "button", class: "cds--accordion__heading", "aria-expanded": "false", "aria-controls": id }, null, li);
    const svg = svgEl("svg", { class: "cds--accordion__arrow", width: 16, height: 16, viewBox: "0 0 16 16", "aria-hidden": "true", fill: "currentColor" }, btn);
    svgEl("path", { d: "M11 8L6 13 5.3 12.3 9.6 8 5.3 3.7 6 3z" }, svg);
    el("div", { class: "cds--accordion__title" }, title, btn);
    const wrap = el("div", { class: "cds--accordion__wrapper" }, null, li);
    const content = el("div", { class: "cds--accordion__content", id }, null, wrap);
    let opened = false;
    btn.addEventListener("click", () => {
      const open = li.classList.toggle("cds--accordion__item--active");
      btn.setAttribute("aria-expanded", String(open));
      if (open && !opened && onOpen) { opened = true; requestAnimationFrame(() => onOpen(content)); }
    });
    return content;
  }

  applyTheme();
  applyText();
  drawHeader();
  return { t, setSite, lang: () => lang, theme, notify, savePdf, SERIES, SPEEDS, hoursSaid, speedPanels, speedCell, servedBy, reading, facts, legend, tipOver, folded, switcher, $, el, svgEl, pad2, hm, hms, dayName, when, dur, ago, fmt, pct, median, table, connection, chartBase, onChange: null };
})();
