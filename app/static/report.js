// The report: how many times the line dropped and when, said and drawn in the band at the
// top; then every drop, the speed against the plan and the message for TIM, from /api/report.
"use strict";
(() => {
  const { $, el, pad2, hm, dayName, when, dur, fmt, pct, t } = NW;
  const DAYS = [1, 7, 30];
  let days = DAYS.includes(Number(localStorage.getItem("nw-days"))) ? Number(localStorage.getItem("nw-days")) : 7;
  let D = null;

  const chart = (box, Kind, data, options) => {
    box.replaceChildren();
    if (!data.length) { el("p", { class: "nw-note" }, t("noData"), box); return; }
    new Charts[Kind](box, { data, options: { ...NW.chartBase(), ...options } });
  };
  const clock = (h) => pad2(h % 24) + ":00";

  // ---- The band: the verdict, each day as its line, and the five figures ----
  function drawBand() {
    const S = D.summary, h = NW.ago(S.monitoredHours * 3600), down = dur(S.downMinutes * 60), spans = S.outages > 1 ? NW.hoursSaid(S.worstHours) : "";
    $("top").className = "nw-top is-up";
    $("period").textContent = dayName(D.from) === dayName(D.to) ? t("periodDay", { day: dayName(D.from), a: hm(D.from), b: hm(D.to) }) : t("period", { a: when(D.from), b: when(D.to) });
    $("verdict").textContent = t(S.outages === 0 ? "verdictNone" : S.outages === 1 ? "verdictOne" : "verdictMany", { n: fmt(S.outages) });
    $("verdict-sub").textContent = !S.outages ? t("verdictNever", { h }) : spans ? t("verdictMostly", { d: down, h, spans }) : t("verdictDown", { d: down, h });
    drawDaysFigure();
    NW.facts($("facts"), [
      [t("availT"), pct(S.availability, 2), t("availD")],
      [t("longestT"), S.longestSec ? dur(S.longestSec) : "–", S.longestAt ? when(S.longestAt) : t("noneSoFar")],
      [t("lossT"), pct(S.internetLoss, 1), t("lossD", { r: pct(S.routerLoss, 1) })],
      [t("rttT"), fmt(S.rttP50, "ms"), t("rttD", { p95: fmt(S.rttP95, "ms") })],
      [t("tcpT"), pct(S.tcpBadPct, 1), t("tcpD")],
    ]);
  }
  function drawDaysFigure() {
    NWFigures.days($("days-figure"), D, $("verdict").textContent + ". " + $("verdict-sub").textContent);
    NW.legend($("days-legend"), [["line", t("keyLine")], ["drop", t("keyDrop")], ["silent", t("keySilent")]].concat(D.summary.outages ? [["column", t("keyHour")]] : []));
  }

  // ---- Every drop, the newest first, each with its length drawn beside it ----
  function drawOutages() {
    const longest = Math.max(1, ...D.outages.map((o) => o.seconds)), all = D.outages.slice().reverse();
    const row = (o) => [when(o.start), o.end ? dur(o.seconds) : t("stillGoing"), null, t(o.kind === "line" ? "pastRouter" : "homeNetWhere"),
      o.trace?.filter((x) => x.ok).at(-1)?.addr || "–"];
    const fill = (box, some) => {
      const tb = NW.table(box, [t("started"), t("lasted"), "", t("where"), t("lastHop")], some.map(row), [1], t("noOutage"));
      tb?.classList.add("nw-drops");
      tb?.querySelectorAll("tbody tr").forEach((tr, i) => { el("div", { class: "nw-length", "aria-hidden": "true" }, null, tr.children[2]).style.inlineSize = Math.max(1, (some[i].seconds / longest) * 100) + "%"; });
    };
    fill($("outages"), all.slice(0, 10));
    $("outages-older").replaceChildren(); $("hours-table").replaceChildren();
    if (all.length > 10) NW.folded($("outages-older"), t("olderOutages", { n: all.length - 10 }), (c) => fill(c, all.slice(10)));
    if (all.length) NW.folded($("hours-table"), t("byHourTable"), (c) => NW.table(c, [t("hour"), t("dropsWord"), t("minutesWithout")],
      D.byHour.map((b) => [clock(b.hour) + "–" + clock(b.hour + 1), fmt(b.outages), fmt(b.minutes, null, 1)]), [1, 2]));
    const sessions = (D.ipChanges || []).slice().reverse();
    NW.table($("sessions"), [t("when"), t("colIp"), t("colPrev")],
      sessions.map((c) => [when(c.ts) + (c.whileOff ? " (" + t("ipWhileOff") + ")" : ""), c.ip, c.previous]), [], t("ipNone"));
    $("out-note").textContent = D.summary.outages ? t("outagesNote", { m: dur(D.summary.medianOutageSec) }) : "";
    const away = D.unwatched.filter((g) => g.why !== "restart");
    $("gaps").textContent = [away.length ? t("gapsList", { list: away.map((g) => dayName(g.from) + " " + hm(g.from) + "–" + hm(g.to)).join(", ") }) : "",
      D.restarts?.n ? t(D.restarts.n === 1 ? "restartNote" : "restartsNote", { n: fmt(D.restarts.n), d: dur(D.restarts.seconds) }) : ""].filter(Boolean).join(" ");
  }

  /** The rows of the speed table as tests: each begins with its download alone. */
  function testsOf() {
    const K = D.speedKinds, tests = [];
    for (const s of D.speeds) { if (s.kind === K.single || !tests.length) tests.push({ t: s.t }); tests.at(-1)[s.kind] = s; }
    return tests.map((x) => ({ ts: x[K.parallel]?.t ?? x.t, down: x[K.parallel]?.mbps ?? null, single: x[K.single]?.mbps ?? null, up: x[K.up]?.mbps ?? null,
      idle: x[K.parallel]?.idleRtt, loaded: x[K.parallel]?.loadedRtt,
      by: { single: x[K.single]?.server, down: x[K.parallel]?.server, up: x[K.up]?.server } }));
  }
  function drawSpeed() {
    const tests = testsOf();
    $("speed-note").textContent = D.speedEveryMin === 0 ? t("speedsOff") : t("speedNote", { m: D.speedEveryMin, n: fmt(tests.length) });
    $("speeds").replaceChildren(); $("speeds-table").replaceChildren();
    if (!tests.length) { el("p", { class: "nw-note" }, t("noData"), $("speeds")); return; }
    NW.speedPanels($("speeds"), tests, D.plan, [D.from, D.to]);
    NW.folded($("speeds-table"), t("everyTest", { n: fmt(tests.length) }), (c) => NW.table(c, [t("when"), t("colDown4"), t("colDown1"), t("colUp4"), t("colRtt"), t("colServer")],
      tests.slice().reverse().map((x) => [when(x.ts), NW.speedCell(x.down), NW.speedCell(x.single), NW.speedCell(x.up), fmt(x.idle, "ms") + " / " + fmt(x.loaded, "ms"), NW.servedBy(x.by, D.speedServers)]), [1, 2, 3, 4]));
  }

  // ---- What fewer people need: folded, each chart drawn when first opened ----
  function drawMore() {
    const box = $("more"); box.replaceChildren();
    const L = D.last24.filter((p) => D.targets.some((x) => p[x.id])), C = NW.SERIES();
    const internet = D.targets.filter((x) => x.kind === "internet").map((x) => x.id), router = D.targets.find((x) => x.kind === "lan")?.id;
    const names = [t("seriesInternet"), t("seriesRouter")], scale = { [names[0]]: C.internet, [names[1]]: C.router };
    // Shown open, each part under its own heading: the owner wants it read, not opened.
    const fold = (title, fill) => { const part = el("div", { class: "nw-part" }, null, box); el("h3", { class: "nw-h3 nw-part-h" }, title, part); fill(part); };
    fold(t("more24"), (c) => {
      if (!L.length) { el("p", { class: "nw-note" }, t("noData"), c); return; }
      const x0 = L[0].t, x1 = L[L.length - 1].t + 60000, word = t("outage");
      const bands = D.outages.filter((o) => (o.end ?? D.to) >= x0 && o.start <= x1).map((o) => ({ start: new Date(Math.max(o.start, x0)), end: new Date(Math.min(o.end ?? D.to, x1)), label: word }));
      const time = { mapsTo: "date", scaleType: "time", domain: [new Date(x0), new Date(x1)],
        highlights: { highlightStartMapsTo: "start", highlightEndMapsTo: "end", labelMapsTo: "label", color: { scale: { [word]: "#da1e28" } }, data: bands } };
      const draw = (title, unit, top, of) => {
        el("h4", { class: "nw-h4" }, title, c);
        chart(el("div", { class: "nw-chart" }, null, c), "LineChart", L.flatMap((p) => of(p).map((value, i) => ({ group: names[i], date: new Date(p.t), value: value ?? null }))),
          { height: "240px", points: { enabled: false }, curve: "curveLinear", legend: { alignment: "left", truncation: { type: "none" } }, color: { scale }, axes: { bottom: time, left: { mapsTo: "value", title: unit, domain: [0, top] } } });
      };
      const rtt = (p) => [NW.median(internet.map((id) => p[id]?.p50).filter((v) => v !== null && v !== undefined)), p[router]?.p50];
      const vals = L.flatMap(rtt).filter((v) => v !== null && v !== undefined).sort((a, b) => a - b);
      draw(t("rttT"), "ms", Math.max(50, Math.ceil(((vals[Math.floor((vals.length - 1) * 0.99)] ?? 50) * 1.15) / 10) * 10), rtt);
      // Up to what was lost, not to 100%: a scale to 100 draws 1% as a flat line.
      const loss = (p) => [p.internetLoss, p[router]?.loss];
      const lost = L.flatMap(loss).filter((v) => v !== null && v !== undefined).sort((a, b) => a - b);
      draw(t("lossT"), "%", Math.min(100, Math.max(5, Math.ceil((lost[Math.floor((lost.length - 1) * 0.995)] ?? 5) * 1.25))), loss);
    });
    fold(t("moreTcp"), (c) => {
      el("p", { class: "nw-note" }, t("tcpNote", { s: D.tcpEverySec }), c);
      chart(el("div", { class: "nw-chart" }, null, c), "LineChart", D.tcpSeries.length > 1 ? D.tcpSeries.map((s) => ({ group: t("slowFailed"), date: new Date(s.t), value: s.bad })) : [], {
        height: "240px", curve: "curveLinear", points: { enabled: false }, legend: { alignment: "left" }, color: { scale: { [t("slowFailed")]: C.internet } },
        axes: { bottom: { mapsTo: "date", scaleType: "time" }, left: { mapsTo: "value", title: "%" } } });
    });
    fold(t("moreDns"), (c) => {
      NW.table(el("div", {}, null, c), [t("dnsServer"), t("questions"), t("failed"), t("medianAnswer")], Object.entries(D.summary.dns).map(([k, v]) => [k.charAt(0).toUpperCase() + k.slice(1), fmt(v.n), pct(v.failedPct, 1), fmt(v.p50, "ms")]), [1, 2, 3]);
    });
  }

  function drawAll() {
    if (!D) return;
    $("rest").hidden = false;
    document.querySelectorAll(".nw-copy, .nw-print").forEach((b) => { b.hidden = false; });
    // AGCOM's certified test is Italy's alone.
    const misura = $("misura"), italy = (D.isp?.country || "").toUpperCase() === "IT";
    misura.hidden = !italy;
    misura.replaceChildren();
    if (italy) {
      misura.append(t("misuraNote") + " ");
      el("a", { href: "https://www.misurainternet.it/", target: "_blank", rel: "noopener" }, "misurainternet.it", misura);
    }
    document.querySelector(".nw-sessions").hidden = D.publicIpEverySec === 0;
    $("tim").lang = D.isp?.letterLanguage || "it";
    drawBand(); drawOutages(); drawSpeed(); drawMore();
    $("tim").innerHTML = D.letter; // written by the server, every value escaped there
    $("footer").textContent = t("footer", { db: D.db || D.dataDir });
  }

  function drawDays() {
    NW.switcher($("days"), t("daysShown"), DAYS.map((d) => [d, d === 1 ? t("oneDay") : t("nDays", { n: d })]), days,
      (d) => { days = d; localStorage.setItem("nw-days", d); drawDays(); load(); });
  }

  /** The letter as plain text: a blank line between its paragraphs, a dash for each point. */
  const letter = () => [...$("tim").children].map((x) => (x.tagName === "UL" ? [...x.children].map((li) => "- " + li.textContent.trim()).join("\n") : x.textContent.trim())).join("\n\n");
  for (const btn of document.querySelectorAll(".nw-copy")) {
    btn.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(letter()); btn.textContent = t("copied"); }
      catch { btn.textContent = t("copyFailed"); }
      setTimeout(() => { btn.textContent = t("copyTim"); }, 2500);
    });
  }

  async function load() {
    const asked = days;
    $("period").textContent = t("counting");
    try {
      const res = await fetch("/api/report?days=" + asked);
      if (!res.ok) throw new Error(await res.text());
      const got = await res.json();
      if (asked !== days) return; // another period was chosen meanwhile
      D = got;
      NW.setSite({ isp: D.isp, publicIpEverySec: D.publicIpEverySec });
      NW.connection(true, "upToDate");
      drawAll();
    } catch (err) {
      NW.connection(false, "notReachable");
      $("period").textContent = t("cannotRead", { e: err.message });
    }
  }

  NW.onChange = () => { drawDays(); if (D) drawAll(); };
  let rt, width = innerWidth;
  addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { if (D && innerWidth !== width) { width = innerWidth; drawDaysFigure(); } }, 150); });
  drawDays();
  load();
  setInterval(load, 600000);
  $("print").addEventListener("click", () => NW.savePdf());
})();
