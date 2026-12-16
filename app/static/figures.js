// The figures netwatch draws itself, in SVG: the line of the last 24 hours and the line of
// each day, broken where the connection dropped, and the lane of every ping. Their colours
// are the stylesheet's, by class, so a theme changes them without drawing again.
"use strict";
const NWFigures = (() => {
  const { el, svgEl, t, hm, hms, pad2, dayName, dur, pct, tipOver } = NW;
  const MIN = 60000, HOUR = 60 * MIN;

  /** The line through `points` ([x, y], null where nothing was measured) and the area under
   * it down to `base`, as two paths. */
  function runs(points, base) {
    let line = "", area = "", open = null, last = null;
    const close = () => { if (open !== null) area += `L${last[0]} ${base}L${open} ${base}Z`; open = null; };
    for (const p of points) {
      if (!p) { close(); continue; }
      const xy = p[0].toFixed(1) + " " + p[1].toFixed(1);
      if (open === null) { open = p[0].toFixed(1); line += "M" + xy; area += "M" + xy; } else { line += "L" + xy; area += "L" + xy; }
      last = [p[0].toFixed(1), p[1]];
    }
    close();
    return { line, area };
  }

  /** The outages in groups whose labels do not touch: each {from, to, n, seconds, x}, `gap`
   * the pixels a label needs. Two groups that come too close become one, until none do. */
  function grouped(outages, xOf, end, gap) {
    let gs = outages.map((o) => ({ from: o.start, to: o.end ?? end, n: 1, seconds: o.seconds ?? (end - o.start) / 1000 }));
    const mid = (g) => (xOf(g.from) + xOf(g.to)) / 2;
    for (let again = true; again;) {
      again = false;
      const out = [];
      for (const g of gs) {
        const p = out.at(-1);
        if (p && mid(g) - mid(p) < gap) { p.to = Math.max(p.to, g.to); p.n += g.n; p.seconds += g.seconds; again = true; } else out.push({ ...g });
      }
      gs = out;
    }
    return gs.map((g) => ({ ...g, x: mid(g) }));
  }

  /** Why nothing was measured over `g`, a stretch of the monitor's or the computer's own. */
  const whySilent = (g) => t({ restart: "restartedTip", off: "offTip", sleep: "asleepTip" }[g.why], { d: dur((g.to - g.from) / 1000) });
  const said = (o, end) => t(o.kind === "local" ? "dropHome" : "dropLasted", { d: dur(o.seconds ?? (end - o.start) / 1000) });

  /** The last hours as one line across the window, up to now.
   * `d`: {from, to, lost: {from, values}, outages, outage, measuredFrom}. */
  function trace(box, d) {
    const W = box.clientWidth, wrap = box.parentElement.querySelector(".nw-wrap");
    const pad = parseFloat(getComputedStyle(wrap).paddingInlineEnd), R = wrap.getBoundingClientRect().right - box.getBoundingClientRect().left - pad;
    const small = W < 672, top = 44, h = small ? 88 : 132, base = top + h, H = base + 28;
    const x = (ms) => (Math.min(Math.max(ms, d.from), d.to) - d.from) / (d.to - d.from) * R;
    const y = (lost) => top + (lost / 100) * h;
    box.replaceChildren();
    const all = d.outages.concat(d.outage ? [d.outage] : []).filter((o) => (o.end ?? d.to) > d.from);
    const summary = all.length ? t(all.length === 1 ? "dayTotalOne" : "dropsCount", { n: all.length, d: dur(all.reduce((a, o) => a + (o.seconds ?? (d.to - o.start) / 1000), 0)) }) : t("dayNone");
    const svg = svgEl("svg", { width: W, height: H, role: "img", "aria-label": t("traceAria", { a: hm(d.from), said: summary }) }, box);

    const points = d.lost.values.map((v, i) => { const ms = d.lost.from + i * MIN; return ms < d.from - MIN ? null : v === null ? null : [x(ms + MIN / 2), y(v)]; });
    while (points.length && !points[0]) points.shift();
    if (points.at(-1)) points.push([R, points.at(-1)[1]]);
    const first = points.length ? points[0][0] : R;
    if (d.measuredFrom <= d.from + 2 * MIN && points.length) points.unshift([0, points[0][1]]); // the line comes in from the left
    const silent = (x0, x1) => { if (x1 - x0 > 4) svgEl("line", { x1: x0 + 3, x2: x1 - 3, y1: top, y2: top, class: "nw-f-silent" }, svg); };
    if (!points.length) silent(0, R); else if (points[0][0] > 0) silent(0, points[0][0]);
    for (let i = 1, from = null; i < points.length; i++) { if (!points[i]) from ??= points[i - 1]; else if (from) { silent(from[0], points[i][0]); from = null; } }
    const p = runs(points, base);
    svgEl("path", { d: p.area, class: "nw-f-area" }, svg);
    svgEl("path", { d: p.line, class: "nw-f-line" }, svg);
    for (const o of all) svgEl("rect", { x: (x(o.start) - 1).toFixed(1), y: top - 6, width: Math.max(3, x(o.end ?? d.to) - x(o.start)).toFixed(1), height: h + 6, class: "nw-f-drop" }, svg);

    // Over each drop, or each crowd of them, when it was and how long it lasted.
    const label = (px, lines, anchor) => lines.forEach((words, i) => { svgEl("text", { x: px, y: 13 + i * 16, "text-anchor": anchor, class: i ? "nw-f-text" : "nw-f-text nw-f-strong" }, svg).textContent = words; });
    for (const g of grouped(all, x, d.to, small ? 128 : 144)) {
      const until = d.outage && g.to === d.to ? t("nowWord") : hm(g.to);
      const anchor = g.x < 70 ? "start" : g.x > R - 70 ? "end" : "middle";
      label(anchor === "start" ? 8 : anchor === "end" ? R : g.x, [hm(g.from) === until || g.n === 1 ? hm(g.from) : hm(g.from) + "–" + until, g.n === 1 ? dur(g.seconds) : t("dropsCount", { n: g.n, d: dur(g.seconds) })], anchor);
    }
    if (first > 180) svgEl("text", { x: first - 12, y: top + 24, "text-anchor": "end", class: "nw-f-text" }, svg).textContent = t("watchedFrom", { t: hm(d.measuredFrom) });

    // The hours; at midnight the day that begins.
    const every = (d.to - d.from) / HOUR <= 3 ? 1 : (d.to - d.from) / HOUR <= 6 ? (small ? 2 : 1) : small ? 6 : (d.to - d.from) / HOUR <= 12 ? 2 : 3;
    const tick = new Date(d.from); tick.setMinutes(0, 0, 0);
    for (; tick.getTime() <= d.to; tick.setHours(tick.getHours() + 1)) {
      const ms = tick.getTime();
      if (ms < d.from || tick.getHours() % every || x(ms) < 24 || R - x(ms) < 64) continue;
      svgEl("line", { x1: x(ms), x2: x(ms), y1: base, y2: base + 5, class: "nw-f-tick" }, svg);
      svgEl("text", { x: x(ms), y: base + 20, "text-anchor": "middle", class: "nw-f-text" }, svg).textContent = tick.getHours() ? hm(ms) : dayName(ms);
    }
    svgEl("line", { x1: 0, x2: R, y1: base, y2: base, class: "nw-f-base" }, svg);
    svgEl("text", { x: R, y: base + 20, "text-anchor": "end", class: "nw-f-text nw-f-strong" }, svg).textContent = t("nowWord");
    const tip = points.at(-1), g = svgEl("g", { class: "nw-f-now", transform: `translate(${R} ${d.outage ? base : tip ? tip[1] : top})` }, svg);
    svgEl("circle", { r: 5, class: "nw-f-pulse" }, g); svgEl("circle", { r: 5 }, g);

    tipOver(svg, (px) => {
      if (px > R) return null;
      const ms = d.from + (px / R) * (d.to - d.from), slack = ((d.to - d.from) / R) * 4;
      const o = all.find((k) => ms >= k.start - slack && ms <= (k.end ?? d.to) + slack);
      if (o) return [hms(o.start) + " – " + (o.end ? hms(o.end) : t("nowWord")), said(o, d.to)];
      const v = d.lost.values[Math.floor((ms - d.lost.from) / MIN)];
      const g = d.unwatched.find((k) => k.from <= ms + slack && k.to >= ms - slack);
      return [hm(ms), v === null || v === undefined ? (g ? whySilent(g) : t("notMeasured")) : v ? t("minuteLost", { pct: pct(v) }) : t("minuteAllAnswered")];
    });
  }

  /** Each day as its own line, midnight to midnight, the newest at the top; under them, on the
   * same hours, the minutes without internet of each hour. `D`: the report's numbers. */
  function days(box, D, total) {
    const W = box.clientWidth, small = W < 672, rows = D.heat.slice().reverse(), end = D.to;
    const left = small ? 52 : 96, right = small ? 0 : 148, plot = W - left - right, gap = 8;
    const rowH = rows.length <= 2 ? 72 : rows.length <= 8 ? (small ? 30 : 36) : 14, hist = 56, top = 4;
    const histTop = top + rows.length * (rowH + gap) + 24, H = histTop + hist + 24;
    const line = D.outages.filter((o) => o.kind === "line"), most = Math.max(...D.byHour.map((b) => b.minutes));
    box.replaceChildren();
    const svg = svgEl("svg", { width: W, height: H, role: "img", "aria-label": t("daysAria", { said: total }) }, box);
    const text = (px, py, words, anchor = "start", more = "") => { svgEl("text", { x: px, y: py, "text-anchor": anchor, class: "nw-f-text" + more }, svg).textContent = words; };
    const hourX = (hh) => left + (hh / 24) * plot;
    for (let hh = 0; hh <= 24; hh += small ? 6 : 3) svgEl("line", { x1: hourX(hh), x2: hourX(hh), y1: top, y2: histTop + hist, class: "nw-f-hour" }, svg);

    const dayLines = rows.map((r, i) => {
      const y0 = top + i * (rowH + gap), a = r.start, b = new Date(new Date(a).setDate(new Date(a).getDate() + 1)).getTime();
      const x = (ms) => left + ((Math.min(Math.max(ms, a), b) - a) / (b - a)) * plot;
      const mine = line.filter((o) => o.start < b && (o.end ?? end) > a);
      const seconds = mine.reduce((s, o) => s + (Math.min(o.end ?? end, b) - Math.max(o.start, a)) / 1000, 0);
      const d = new Date(a);
      text(0, y0 + Math.min(rowH, 20) / 2 + 5, small ? d.getDate() + " " + d.toLocaleDateString(NW.lang(), { month: "short" }) : dayName(a), "start", mine.length ? " nw-f-strong" : "");
      for (let q = 0; q < 96; q++) {
        if (r.cells[q]) continue;
        const q0 = q; while (q < 95 && !r.cells[q + 1]) q++;
        svgEl("line", { x1: left + (q0 / 96) * plot + 3, x2: left + ((q + 1) / 96) * plot - 3, y1: y0 + 1, y2: y0 + 1, class: "nw-f-silent" }, svg);
      }
      const pts = r.cells.flatMap((c, q) => (c ? [[left + (q / 96) * plot, y0 + 1 + (c[0] / 100) * (rowH - 1)], [left + ((q + 1) / 96) * plot, y0 + 1 + (c[0] / 100) * (rowH - 1)]] : [null]));
      const p = runs(pts, y0 + rowH);
      svgEl("path", { d: p.area, class: "nw-f-area" }, svg);
      svgEl("path", { d: p.line, class: "nw-f-line nw-f-line--thin" }, svg);
      for (const o of mine) svgEl("rect", { x: (x(o.start) - 0.5).toFixed(1), y: y0 - 2, width: Math.max(2.5, x(o.end ?? end) - x(o.start)).toFixed(1), height: rowH + 2, class: "nw-f-drop" }, svg);
      const words = mine.length ? t(mine.length === 1 ? "dayTotalOne" : "dayTotal", { n: mine.length, d: dur(seconds) }) : t("dayNone");
      if (!small) text(W, y0 + Math.min(rowH, 20) / 2 + 5, words, "end", mine.length ? " nw-f-strong" : "");
      return { y0, a, b, mine, words, cells: r.cells };
    });

    // The hours add up underneath: a column each, the worst with its minutes written over it.
    const worst = D.byHour.filter((b) => b.minutes > 0).sort((p, q) => q.minutes - p.minutes).slice(0, 1).map((b) => b.hour);
    const slot = plot / 24, wide = Math.min(24, slot - 2);
    svgEl("line", { x1: left, x2: left + plot, y1: histTop + hist, y2: histTop + hist, class: "nw-f-base" }, svg);
    for (const b of D.byHour) {
      const hh = most ? (b.minutes / most) * hist : 0, cx = hourX(b.hour) + slot / 2;
      if (hh) svgEl("rect", { x: cx - wide / 2, y: histTop + hist - Math.max(2, hh), width: wide, height: Math.max(2, hh), class: "nw-f-drop" }, svg);
      if (worst.includes(b.hour)) text(cx, histTop - 6, dur(b.seconds), "middle", " nw-f-strong");
    }
    for (let hh = 0; hh <= 24; hh += small ? 6 : 3) text(hourX(hh), histTop + hist + 18, pad2(hh % 24) + ":00", hh === 0 ? "start" : hh === 24 ? "end" : "middle");

    tipOver(svg, (px, py) => {
      if (px < left || px > left + plot) return null;
      const hh = Math.min(23, Math.floor((px - left) / slot));
      if (py >= histTop - 20) return [pad2(hh) + ":00 – " + pad2((hh + 1) % 24) + ":00", D.byHour[hh].minutes ? t(D.byHour[hh].outages === 1 ? "dayTotalOne" : "dayTotal", { n: D.byHour[hh].outages, d: dur(D.byHour[hh].seconds) }) : t("dayNone")];
      const r = dayLines.find((k) => py >= k.y0 - gap / 2 && py < k.y0 + rowH + gap / 2);
      if (!r) return null;
      const ms = r.a + ((px - left) / plot) * (r.b - r.a), slack = ((r.b - r.a) / plot) * 4;
      const o = r.mine.find((k) => ms >= k.start - slack && ms <= (k.end ?? end) + slack);
      if (o) return [dayName(o.start) + ", " + hms(o.start), said(o, end), r.words];
      const c = r.cells[Math.floor(((px - left) / plot) * 96)];
      const g = D.unwatched.find((k) => k.from <= ms && k.to >= ms);
      return [dayName(r.a) + ", " + hm(Math.floor(ms / (15 * MIN)) * 15 * MIN), !c && g ? whySilent(g) : c ? (c[0] ? t("minuteLost", { pct: pct(c[0], 1) }) : t("minuteAllAnswered")) : t("notMeasured")];
    });
  }

  /** One target's pings as a lane of `box`, its plot from `l` to `r`: a line while they are answered, a mark
   * for each stretch that lost some, a dotted line where nothing was sent and, told apart,
   * where the monitor was restarting or the computer asleep.
   * `d`: {name, pings, from, to, minutes, unwatched}. */
  function lane(box, d, l, r) {
    const W = box.clientWidth, H = 20, mid = H / 2, plot = Math.max(40, r - l);
    const n = Math.max(1, Math.min(d.minutes * 60, Math.floor(plot / 2))), step = (d.to - d.from) / n;
    const cells = Array.from({ length: n }, () => [0, 0]);
    for (const [ts, rtt] of d.pings) { const i = Math.floor((ts - d.from) / step); if (i >= 0 && i < n) cells[i][rtt < 0 ? 1 : 0]++; }
    const gapAt = (i) => { const a = d.from + i * step, b = a + step; return d.unwatched.find((g) => g.from < b && g.to > a); };
    const state = (i) => (cells[i][1] ? "lost" : cells[i][0] ? "ok" : gapAt(i)?.why || "none");
    const lost = d.pings.filter((p) => p[1] < 0).length;
    box.replaceChildren();
    const svg = svgEl("svg", { width: W, height: H, role: "img", "aria-label": t("stripAria", { name: d.name, m: d.minutes, lost, n: d.pings.length }) }, box);
    for (let i = 0; i < n;) {
      const s = state(i); let j = i;
      while (j + 1 < n && state(j + 1) === s) j++;
      const x0 = l + (i * plot) / n, w = ((j - i + 1) * plot) / n;
      const [y, h] = s === "lost" ? [1, H - 2] : s === "ok" ? [mid - 1.5, 3] : [mid - 4, 8];
      if (s === "none") { if (w > 4) svgEl("line", { x1: x0 + 3, x2: x0 + w - 3, y1: mid, y2: mid, class: "nw-f-silent" }, svg); } else svgEl("rect", { x: x0.toFixed(1), y, width: Math.max(s === "lost" ? 2 : 1, w).toFixed(1), height: h, class: "nw-l-" + s }, svg);
      i = j + 1;
    }
    tipOver(svg, (px) => {
      const i = Math.floor(((px - l) / plot) * n);
      if (i < 0 || i >= n) return null;
      const a = d.from + i * step, s = state(i), g = gapAt(i);
      const words = { ok: () => t("answered"), lost: () => t("nLost", { n: cells[i][1] }), none: () => t("notMeasured"),
        restart: () => whySilent(g), off: () => whySilent(g), sleep: () => whySilent(g) }[s]();
      return [hms(a) + (step > 1500 ? " – " + hms(a + step) : ""), d.name + ": " + words];
    });
  }

  /** The times under the lanes, on the same plot. */
  function laneTimes(box, d, l, r) {
    box.replaceChildren();
    const svg = svgEl("svg", { width: box.clientWidth, height: 18, "aria-hidden": "true" }, box), plot = Math.max(40, r - l);
    const every = [1, 2, 5, 10, 15].map((m) => m * MIN).find((s) => (d.to - d.from) / s <= Math.max(2, plot / 72)) || 15 * MIN;
    for (let tk = Math.ceil(d.from / every) * every; tk <= d.to; tk += every) {
      const px = l + ((tk - d.from) / (d.to - d.from)) * plot;
      if (px - l > 16 && r - px > 16) svgEl("text", { x: px, y: 13, "text-anchor": "middle", class: "nw-f-text" }, svg).textContent = hm(tk);
    }
  }

  return { trace, days, lane, laneTimes };
})();
