// The live page: what the line is doing now, said in the band at the top with its last 24
// hours; then the speed, the minutes behind and what happened. It holds what /api/live and
// the stream said, and draws again.
"use strict";
(() => {
  const { $, el, hm, hms, dur, ago, fmt, pct, median, t } = NW;
  const MIN = 60000, HOUR = 60 * MIN, DAY_MS = 24 * HOUR;
  const S = { targets: [], pings: {}, outage: null, outages: [], lastOutage: null, unwatched: [], day: { from: 0, lost: [] }, probes: { tcp: {}, dns: {}, http: {} },
    tcpRecent: [], speed: {}, speeds: [], feed: [], keepMs: HOUR, plan: {}, measuredFrom: 0, watchingSince: 0,
    ip: { now: null, since: null }, ipChanges: [] };
  const SPANS = [5, 10, 30, 60];
  let span = SPANS.includes(Number(localStorage.getItem("nw-span"))) ? Number(localStorage.getItem("nw-span")) : 10;
  let skew = 0;
  const now = () => Date.now() + skew;
  const ofKind = (k) => S.targets.filter((x) => x.kind === k);
  const since = (id, from) => (S.pings[id] || []).filter((p) => p[0] >= from);
  const answered = (ps) => ps.filter((p) => p[1] >= 0).map((p) => p[1]);
  const lostOf = (ps) => ps.length - answered(ps).length;
  const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
  const sameDay = (ms) => new Date(ms).toDateString() === new Date(now()).toDateString();
  /** A moment inside a sentence: "at 20:30" today, "on Tue 15 Dec, 20:30" before. */
  const whenSaid = (ms) => (sameDay(ms) ? t("atTime", { t: hm(ms) }) : t("onDay", { t: NW.when(ms) }));

  /** Pings to the internet lost in the last minute: [lost, sent]. */
  function internetMinute() {
    let lost = 0, sent = 0;
    for (const x of ofKind("internet")) { const ps = since(x.id, now() - MIN); lost += lostOf(ps); sent += ps.length; }
    return [lost, sent];
  }

  /** The stretch the page looks back over: 24 hours, or less while there is little to show. */
  function stretch() {
    const measured = now() - S.measuredFrom, hours = [3, 6, 12].find((h) => measured <= h * HOUR) || 24;
    return [now() - hours * HOUR, now()];
  }

  /** The state of the line: a tone (up, poor, down, unknown), a sentence and what follows it. */
  function stateOf() {
    const last = Math.max(0, ...S.targets.map((x) => (S.pings[x.id] || []).at(-1)?.[0] || 0));
    if (!last || now() - last > 15000) return { tone: "unknown", title: last ? t("noMeasurements") : t("waitingFirst"), sub: last ? t("silentFor", { d: dur((now() - last) / 1000) }) : "" };
    if (S.outage) {
      const d = dur((now() - S.outage.start) / 1000);
      return S.outage.kind === "line" ? { tone: "down", title: t("lineDownFor", { d }), sub: t("lineDownSub") } : { tone: "down", title: t("homeDownFor", { d }), sub: t("routerSilent") };
    }
    const [lost, sent] = internetMinute(), share = sent ? (100 * lost) / sent : 0, o = S.outages.at(-1) || S.lastOutage;
    const before = o ? t("lastDrop", { ago: ago((now() - o.end) / 1000), when: whenSaid(o.start), d: dur(o.seconds) })
      : t("neverDropped", { when: whenSaid(S.watchingSince) });
    return share >= 2 ? { tone: "poor", title: t("upLosing"), sub: t("losingSub", { pct: pct(share) }) + " " + before } : { tone: "up", title: t("upTitle"), sub: before };
  }

  // ---- The band: the state, the last 24 hours as a line, and the four figures ----
  let toneSaid = null;
  function drawState() {
    const s = stateOf(), h = $("verdict");
    h.removeAttribute("data-i18n");
    if (h.textContent !== s.title) h.textContent = s.title;
    if ($("verdict-sub").textContent !== s.sub) $("verdict-sub").textContent = s.sub;
    $("top").className = "nw-top is-" + s.tone;
    document.title = s.title + " · netwatch";
    // A screen reader is told when the state changes, not every second of an outage.
    if (toneSaid !== null && toneSaid !== s.tone) $("verdict-said").textContent = s.title + ". " + s.sub;
    toneSaid = s.tone;
  }

  /** The minutes that ended since the page was read, counted from its own pings. */
  function countMinutes() {
    const ids = ofKind("internet").map((x) => x.id);
    for (let m = S.day.from + S.day.lost.length * MIN; m + MIN <= now(); m += MIN) {
      let lost = 0, sent = 0;
      for (const id of ids) for (const [ts, rtt] of S.pings[id] || []) if (ts >= m && ts < m + MIN) { sent++; if (rtt < 0) lost++; }
      S.day.lost.push(sent ? Math.round((100 * lost) / sent) : null);
    }
    const old = Math.floor((now() - DAY_MS - S.day.from) / MIN);
    if (old > 0) { S.day.lost.splice(0, old); S.day.from += old * MIN; }
  }

  let traceDrawn = "";
  function drawTrace(force = false) {
    // Drawn again when a minute ended or a drop began or ended; a second moves nothing.
    const key = [S.day.from, S.day.lost.length, S.outages.length, S.outage?.start].join();
    if (!force && (key === traceDrawn || $("trace").matches(":hover"))) return;
    traceDrawn = key;
    const [from, to] = stretch();
    NWFigures.trace($("trace"), { from, to, lost: { from: S.day.from, values: S.day.lost }, outages: S.outages, outage: S.outage, measuredFrom: S.measuredFrom, unwatched: S.unwatched });
    NW.legend($("trace-legend"), [["line", t("keyLine")], ["drop", t("keyDrop")], ["silent", t("keySilent")]]);
  }

  function drawFacts() {
    const line = S.outages.concat(S.outage ? [{ ...S.outage, seconds: (now() - S.outage.start) / 1000 }] : []);
    const down = line.reduce((a, o) => a + o.seconds, 0), [from] = stretch();
    const whole = S.measuredFrom <= now() - DAY_MS + 10 * MIN || from <= now() - DAY_MS;
    const first = ofKind("internet")[0], ps = first ? since(first.id, now() - 10000) : [], ms = median(answered(ps));
    const [lost, sent] = internetMinute();
    // The newest test; where its part failed, the newest that worked, with its time.
    const speed = (name, key, plan, plain) => {
      const x = S.speeds.findLast((s) => NW.reading(s[key]) !== null);
      if (!x) return [name, "–", t(S.speeds.length ? "testFailed" : "factNoTest")];
      return [x === S.speeds.at(-1) ? name : t("factAt", { name: plain, t: hm(x.ts) }), fmt(x[key], "Mbit/s"), t("factOfPlan", { pct: pct((100 * x[key]) / plan), plan: fmt(plan) })];
    };
    NW.facts($("facts"), [
      [whole ? t("factDrops") : t("factDropsSince", { t: hm(S.measuredFrom) }), fmt(line.length), line.length ? t("factDownFor", { d: dur(down) }) : t("factNoneDown")],
      [t("factRtt"), ms === null ? t("noAnswer") : fmt(ms, "ms"), lost ? t("factRttLost", { pct: pct((100 * lost) / sent, 1) }) : t("factRttGood")],
      speed(t("factDown"), "down", S.plan.downMbps, t("download")),
      speed(t("factUp"), "up", S.plan.upMbps, t("upload")),
    ]);
  }

  /** The newest test beside the charts: its three readings, each with its line's colour. */
  function drawLastTest(x) {
    const box = $("last-test"); box.replaceChildren();
    if (!x) return;
    el("h3", { class: "nw-h3" }, t("speedLast", { when: whenSaid(x.ts) }), box);
    const dl = el("dl", {}, null, box), colors = NW.SPEEDS();
    for (const [k, name] of [["down", t("colDown4")], ["single", t("colDown1")], ["up", t("colUp4")]]) {
      const dt = el("dt", {}, null, dl);
      el("i", { class: "nw-key nw-key--series", "aria-hidden": "true" }, null, dt).style.background = colors[k];
      dt.append(name);
      el("dd", {}, NW.speedCell(x[k]), dl);
    }
    const names = S.site?.speedServers || {}, by = NW.servedBy(x.by, names);
    if (by !== "–") el("p", { class: "nw-note" }, t("speedBy", { s: by }), box);
    // A download that did not work is no point on the chart: say why here, or the chart looks stuck.
    const resting = Object.entries(S.speed?.rests || {}).filter(([, until]) => until > now());
    const others = Object.keys(names).filter((id) => !resting.some(([r]) => r === id));
    for (const [id, until] of resting) {
      const said = { s: names[id] || id, t: hm(until) };
      el("p", { class: "nw-note nw-rest" }, others.length ? t("speedRestOther", { ...said, o: others.map((o) => names[o]).join(", ") }) : t("speedRest", said), box);
    }
    if (!resting.length && x.error && NW.reading(x.down) === null) el("p", { class: "nw-note nw-rest" }, t("speedDownFailed", { e: x.error }), box);
  }

  // ---- Speed: every test of the last 24 hours, drawn again only when there is a new one ----
  let speedsDrawn = null;
  function drawSpeeds(force = false) {
    const sp = S.speed || {}, phase = sp.phase && (sp.phase.startsWith("up") ? t("phaseUp") : sp.phase.includes("one") ? t("phaseOne") : t("phaseDown"));
    $("testing").textContent = phase || "";
    const tests = S.speeds.filter((x) => x.ts >= now() - DAY_MS);
    const every = S.site?.speedEveryMin ?? 15;
    $("speed-note").textContent = every === 0 ? t("speedsOff") : tests.length ? t("speedLive", { m: every }) : t("speedsNone");
    drawLastTest(tests.at(-1));
    const key = tests.length + ":" + (tests.at(-1)?.ts ?? 0);
    if (!force && key === speedsDrawn) return;
    speedsDrawn = key;
    if (!tests.length) { $("speeds").replaceChildren(); $("speeds-table").replaceChildren(); return; }
    NW.speedPanels($("speeds"), tests, S.plan, stretch());
    NW.folded($("speeds-table"), t("everyTest", { n: tests.length }), (c) => NW.table(c, [t("when"), t("colDown4"), t("colDown1"), t("colUp4"), t("colServer")],
      tests.slice().reverse().map((x) => [sameDay(x.ts) ? hm(x.ts) : NW.when(x.ts), NW.speedCell(x.down), NW.speedCell(x.single), NW.speedCell(x.up), NW.servedBy(x.by, S.site?.speedServers)]), [1, 2, 3]));
  }

  // ---- Response time: the internet (median of its targets) and the router, a point a bucket ----
  let chart = null, lastRtt = 0;
  function rttData(x0, x1) {
    const buckets = Math.min(span * 60, 600), step = (x1 - x0) / buckets, data = [], C = NW.SERIES();
    const series = [["internet", t("seriesInternet"), ofKind("internet")], ["router", t("seriesRouter"), ofKind("lan").slice(0, 1)]];
    for (const [, name, targets] of series) {
      const b = new Map();
      let last = Infinity;
      for (const x of targets) for (const [ts, v] of since(x.id, x0)) { const k = Math.floor((ts - x0) / step); (b.get(k) || b.set(k, []).get(k)).push(v); }
      for (const [k, vs] of [...b.entries()].sort((p, q) => p[0] - q[0])) {
        const ok = vs.filter((v) => v >= 0);
        // A stretch nothing was sent in breaks the line too, as one with no answer does.
        if (k - last > 3) data.push({ group: name, date: new Date(x0 + (last + 1.5) * step), value: null });
        last = k;
        data.push({ group: name, date: new Date(x0 + (k + 0.5) * step), value: ok.length ? Math.round(median(ok) * 10) / 10 : null });
      }
    }
    return { data, colors: { [series[0][1]]: C.internet, [series[1][1]]: C.router } };
  }
  function drawRtt() {
    const box = $("rtt");
    if (chart && box.matches(":hover")) return; // held still while it is read
    lastRtt = Date.now();
    const x1 = now(), x0 = x1 - span * MIN;
    const { data, colors } = rttData(x0, x1);
    if (!data.length) { box.replaceChildren(el("p", { class: "nw-note" }, t("waitingFirst"))); chart = null; return; }
    const vals = data.map((d) => d.value).filter((v) => v !== null).sort((a, b) => a - b);
    const yMax = Math.max(50, Math.ceil((vals[Math.floor((vals.length - 1) * 0.98)] ?? 50) * 1.15 / 10) * 10);
    const word = t("outage");
    const bands = S.outages.concat(S.outage ? [{ start: S.outage.start, end: null }] : [])
      .filter((o) => (o.end ?? x1) >= x0).map((o) => ({ start: new Date(Math.max(o.start, x0)), end: new Date(o.end ?? x1), label: word }));
    $("rtt-note").textContent = t("rttNote", { y: yMax });
    const options = {
      ...NW.chartBase(), height: "260px", curve: "curveMonotoneX", points: { enabled: false }, legend: { alignment: "left", truncation: { type: "none" } },
      tooltip: { showTotal: false }, color: { scale: colors },
      axes: {
        bottom: { mapsTo: "date", scaleType: "time", domain: [new Date(x0), new Date(x1)], ticks: { number: innerWidth < 672 ? 4 : 8 },
          highlights: { highlightStartMapsTo: "start", highlightEndMapsTo: "end", labelMapsTo: "label", data: bands, color: { scale: { [word]: "#da1e28" } } } },
        left: { mapsTo: "value", scaleType: "linear", title: "ms", domain: [0, yMax], ticks: { number: 5 } },
      },
    };
    if (!chart) { box.replaceChildren(); chart = new Charts.LineChart(box, { data, options }); return; }
    chart.model.setOptions(options);
    chart.model.setData(data);
  }

  // ---- Every ping: a lane for each target, under the chart and on its same minutes ----
  let lanes = null; // the rows, made once for each language: {x, value, detail, plot}
  function makeLanes() {
    const box = $("lanes"); box.replaceChildren();
    lanes = { rows: [], times: null };
    for (const [kind, words] of [["lan", t("atHome")], ["internet", t("pastLine")]]) {
      el("h3", { class: "nw-lanes-h" }, words, box);
      for (const x of ofKind(kind)) {
        const row = el("div", { class: "nw-lane" }, null, box), side = el("div", { class: "nw-lane-side" }, null, row);
        el("span", { class: "nw-lane-name" }, x.name, side);
        const value = el("span", { class: "nw-lane-value" }, null, side), detail = el("span", { class: "nw-lane-detail" }, null, side);
        lanes.rows.push({ x, row, value, detail, plot: el("div", { class: "nw-lane-plot" }, null, row) });
      }
    }
    const row = el("div", { class: "nw-lane nw-lane--times" }, null, box); el("div", {}, null, row);
    lanes.times = el("div", { class: "nw-lane-plot" }, null, row);
  }
  function drawLanes() {
    if (!lanes) makeLanes();
    const to = now(), from = to - span * MIN, held = $("lanes").matches(":hover");
    // The chart's own plot, so that a minute stands under the same minute.
    const plot = document.querySelector("#rtt .chart-grid-backdrop")?.getBoundingClientRect(), at = lanes.times.getBoundingClientRect();
    const l = plot?.width ? Math.max(0, plot.left - at.left) : 0, r = plot?.width ? Math.min(at.width, plot.right - at.left) : at.width;
    for (const { x, row, value, detail, plot: box } of lanes.rows) {
      const minute = since(x.id, to - MIN), lost = lostOf(minute), ms = median(answered(since(x.id, to - 10000)));
      const silent = minute.length && minute.at(-1)[1] < 0 && lostOf(since(x.id, to - 4000)) >= 3;
      value.textContent = !minute.length ? "–" : ms === null ? t("noAnswer") : fmt(ms, "ms");
      detail.textContent = lost ? t("lostOfMinute", { lost, n: minute.length }) : "";
      row.classList.toggle("is-silent", !!silent);
      if (!held) NWFigures.lane(box, { name: x.name, pings: since(x.id, from), from, to, minutes: span, unwatched: S.unwatched }, l, r);
    }
    if (!held) NWFigures.laneTimes(lanes.times, { from, to }, l, r);
    // The legend names what can always be met, and the rarer silences while one is in sight.
    const seen = new Set(S.unwatched.filter((g) => g.to > from).map((g) => g.why)), key = NW.lang() + [...seen].sort();
    if (lanes.legend === key) return;
    lanes.legend = key;
    NW.legend($("lanes-legend"), [["ok", t("answered")], ["lost", t("lostWord")], ["restart", t("restarted")], ...(seen.has("sleep") ? [["sleep", t("asleep")]] : []), ...(seen.has("off") ? [["off", t("monitorOff")]] : []), ["silent", t("notMeasured")]]);
  }

  /** The two other things asked of the line, each in a line: name lookups and new connections. */
  function drawChecks() {
    const box = $("checks"), dns = Object.entries(S.probes.dns || {}), tr = S.tcpRecent, bad = tr.filter((x) => x[1] === null || x[1] > S.tcpSlowMs).length;
    box.replaceChildren();
    const line = (name, words) => { const d = el("div", { class: "nw-check" }, null, box); el("dt", {}, name, d); el("dd", {}, words, d); };
    if (dns.length) line(t("dnsH"), dns.map(([k, v]) => (v.ms === null ? t("dnsFailedOne", { k: cap(k), e: v.error }) : cap(k) + " " + fmt(v.ms, "ms"))).join(", "));
    if (tr.length) line(t("connH"), bad ? t("connBad", { bad, n: tr.length }) : t("connGood", { n: tr.length }));
    if (S.site?.publicIpEverySec === 0) return; // switched off in the settings
    const n = S.ipChanges.filter((c) => c.ts >= now() - DAY_MS).length;
    line(t("ipH"), !S.ip.now ? t("ipUnknown") : t(sameDay(S.ip.since) ? "ipSinceToday" : "ipSinceDay", { ip: S.ip.now, t: sameDay(S.ip.since) ? hm(S.ip.since) : NW.when(S.ip.since) })
      + " " + (n === 0 ? t("ipNoChange") : n === 1 ? t("ipOneChange") : t("ipChanges", { n })));
  }

  // ---- What happened, newest first: the drops, and when the monitor itself was not watching ----
  function drawLog() {
    const box = $("log"); box.replaceChildren();
    const seconds = (g) => (g.to - g.from) / 1000, restarts = S.unwatched.filter((g) => g.why === "restart"), last = restarts.at(-1);
    const rows = S.outages.map((o) => ({ at: o.start, tone: "drop", words: t(o.kind === "line" ? "logDrop" : "logHome", { d: dur(o.seconds) }) }));
    if (S.outage) rows.push({ at: S.outage.start, tone: "drop", words: t(S.outage.kind === "line" ? "logDownNow" : "logHomeNow") });
    for (const g of S.unwatched.filter((k) => k.why !== "restart")) rows.push({ at: g.from, tone: "quiet", words: t(g.why === "sleep" ? "logAsleep" : "logOff", { d: dur(seconds(g)) }) });
    for (const c of S.ipChanges) rows.push({ at: c.ts, tone: c.whileOff ? "quiet" : "drop", words: t(c.whileOff ? "logIpOff" : "logIp", { ip: c.ip, prev: c.previous }) });
    if (last) rows.push({ at: last.from, tone: "quiet", words: t(restarts.length > 1 ? "logRestarts" : "logRestart", { n: restarts.length, d: dur(restarts.reduce((a, g) => a + seconds(g), 0)) }) });
    if (!rows.length) { el("li", { class: "nw-log-empty" }, t("logEmpty"), box); return; }
    for (const r of rows.sort((a, b) => b.at - a.at)) {
      const li = el("li", { class: "is-" + r.tone }, null, box);
      el("time", { datetime: new Date(r.at).toISOString() }, sameDay(r.at) ? hms(r.at) : NW.dayName(r.at) + ", " + hms(r.at), li);
      el("span", {}, r.words, li);
    }
  }

  function drawSpans() {
    NW.switcher($("spans"), t("howMuch"), SPANS.map((m) => [m, m === 60 ? t("oneHour") : t("nMin", { n: m })]), span,
      (m) => { span = m; localStorage.setItem("nw-span", m); drawSpans(); drawRtt(); drawLanes(); });
  }

  // The chart is the dearest part to draw (some 50 ms): every 2 seconds is enough for a window
  // of minutes, and the rest still moves every second.
  const drawAll = (all = true) => {
    drawState(); drawTrace(all); drawFacts(); drawChecks();
    if (all || !chart || Date.now() - lastRtt >= 1900) drawRtt();
    drawLanes();
  };
  const trim = () => { const from = now() - S.keepMs; for (const id in S.pings) { const l = S.pings[id]; let k = 0; while (k < l.length && l[k][0] < from) k++; if (k) l.splice(0, k); } };

  // ---- What the stream says, in one stream for the whole browser ----
  // A browser keeps 6 connections to one address, and a stream holds one for as long as it is
  // open: a stream in each tab left the seventh page waiting for ever. So the tab that holds
  // the lock listens and tells the others on a BroadcastChannel; when it closes, the next one
  // takes over. All the page knows comes by an ordinary request, /api/live (compressed).
  let ready = false, loading = false, pending = [], heard = 0;
  // Only the tab that holds the stream tells the system: one notification, however many tabs.
  let leader = false;
  function alertOf(before, d) {
    if (!leader || !ready) return;
    if (!before && d.outage) {
      const line = d.outage.kind === "line";
      NW.notify(t(line ? "ntfDown" : "ntfHome"), t(line ? "ntfDownBody" : "ntfHomeBody", { t: hms(d.outage.start) }), "nw-line");
    } else if (before && !d.outage) {
      const o = d.outages.at(-1);
      if (o) NW.notify(t("ntfBack"), t("ntfBackBody", { d: dur(o.seconds), t: hms(o.start) }), "nw-line");
    }
  }
  const applyTick = (d) => {
    skew = d.now - Date.now();
    alertOf(S.outage, d);
    for (const [id, ts, rtt] of d.pings) { const l = (S.pings[id] ||= []); if (!l.length || ts > l[l.length - 1][0]) l.push([ts, rtt]); }
    const changed = S.outage?.start !== d.outage?.start || S.outages.length !== d.outages.length;
    Object.assign(S, { outage: d.outage, outages: d.outages, probes: d.probes, tcpRecent: d.tcpRecent });
    if (changed && ready && !document.hidden) drawLog();
    countMinutes(); // also while hidden: the pings behind a minute are kept an hour
    trim();
  };
  /** The feed tells what the ticks do not: that the computer slept. */
  const applyFeed = (e) => {
    if (e.type === "gap" && !S.unwatched.some((g) => g.to === e.ts)) S.unwatched.push({ from: e.ts - e.seconds * 1000, to: e.ts, why: "sleep" });
    if (e.type === "ip") {
      S.ip = { now: e.ip, since: e.ts };
      if (e.previous && !S.ipChanges.some((c) => c.ts === e.ts)) {
        S.ipChanges.push({ ts: e.ts, ip: e.ip, previous: e.previous, whileOff: e.whileOff });
        if (leader && ready && !e.whileOff) NW.notify(t("ntfIp"), t("ntfIpBody", { ip: e.ip, t: hms(e.ts) }), "nw-ip");
      }
    }
  };
  const applySpeed = (d) => {
    S.speed = d;
    if (d.last && !S.speeds.some((x) => x.ts === d.last.ts)) S.speeds.push(d.last);
    S.speeds = S.speeds.filter((x) => x.ts >= now() - DAY_MS);
  };
  const apply = { tick: applyTick, speed: applySpeed, feed: applyFeed };
  const drawn = { tick: () => { NW.connection(true, "live"); drawAll(false); }, speed: () => { drawSpeeds(); drawFacts(); }, feed: () => { drawLog(); drawChecks(); } };
  function arrived(type, d) {
    heard = Date.now();
    if (!ready) { pending.push([type, d]); pending = pending.slice(-600); return; }
    apply[type](d);
    if (!document.hidden) drawn[type](); // a tab nobody sees draws nothing, and is drawn when shown
  }
  const on = { hello: () => load(), tick: (d) => arrived("tick", d), speed: (d) => arrived("speed", d), feed: (d) => arrived("feed", d) };
  async function load() {
    if (loading) return;
    loading = true;
    ready = false; // what arrives meanwhile waits, and is laid over what is read
    try {
      const res = await fetch("/api/live", { cache: "no-store" });
      if (!res.ok) throw new Error(res.status);
      Object.assign(S, await res.json());
      NW.setSite(S.site);
      skew = S.now - Date.now();
      for (const [type, d] of pending) apply[type](d);
      pending = []; ready = true; heard = Date.now();
      NW.connection(true, "live"); lanes = null; drawSpans(); drawAll(); drawSpeeds(true); drawLog();
    } catch {
      NW.connection(false, "reconnecting");
      setTimeout(load, 3000);
    } finally {
      loading = false;
    }
  }
  const channel = "BroadcastChannel" in window ? new BroadcastChannel("nw-live") : null;
  if (channel) channel.onmessage = (m) => on[m.data.type]?.(m.data.data);
  function listen() {
    const es = new EventSource("/events");
    for (const type of Object.keys(on)) {
      es.addEventListener(type, (ev) => { const d = JSON.parse(ev.data); on[type](d); channel?.postMessage({ type, data: d }); });
    }
  }
  if (channel && navigator.locks) navigator.locks.request("nw-live-stream", () => { leader = true; listen(); return new Promise(() => {}); });
  else { leader = true; listen(); }
  NW.connection(false, "connecting");
  load();
  // Nothing heard for a while: the stream is being asked for again.
  setInterval(() => { if (ready && Date.now() - heard > 6000) { NW.connection(false, "reconnecting"); drawState(); } }, 2000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden && ready) { drawAll(); drawSpeeds(); drawLog(); } });
  NW.onChange = () => { chart = null; lanes = null; toneSaid = null; drawSpans(); if (ready) { drawAll(); drawSpeeds(true); drawLog(); } };
  let rt; addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { if (ready) { drawTrace(true); drawLanes(); } }, 150); });
})();
