// SVG charts for the EuroRisk explorer. Each chart is drawn at the real width of its container
// (1 SVG unit = 1 CSS pixel), so text keeps its size on a phone.

import { eurK, eurSigned, longDate, niceTicks, parseISO, s, shortDate, spreadLabels, yearsBetween, zero } from "./util.js";

const narrow = (W) => W < 560;

/** Zero curves: lines = [{p, cls, label}], key tenors marked. */
export function curveChart(W, lines, keyTenors, ariaLabel) {
  const H = narrow(W) ? 250 : 300;
  const left = 46;
  const right = W - 12;
  const top = 18;
  const bottom = H - 34;
  const ts = Array.from({ length: 120 }, (_, n) => 0.25 + (n * 29.75) / 119);
  const ys = lines.flatMap((l) => ts.map((t) => zero(l.p, t)));
  const pad = Math.max(0.1, (Math.max(...ys) - Math.min(...ys)) * 0.08);
  const y0 = Math.min(...ys) - pad;
  const y1 = Math.max(...ys) + pad;
  const X = (t) => left + (t / 30) * (right - left);
  const Y = (v) => bottom - ((v - y0) / (y1 - y0)) * (bottom - top);
  const path = (p) => ts.map((t, n) => `${n ? "L" : "M"}${X(t).toFixed(1)},${Y(zero(p, t)).toFixed(1)}`).join(" ");
  const ticks = niceTicks(y0, y1, narrow(W) ? 4 : 5);
  const xTicks = narrow(W) ? [0, 10, 20, 30] : [0, 5, 10, 15, 20, 25, 30];
  // direct labels near the right end, pushed apart so they never overlap
  const labelX = X(narrow(W) ? 29.5 : 29.6);
  const rawY = lines.map((l) => Y(zero(l.p, 30)) - 8);
  const labelY = spreadLabels(rawY, 16, top + 10, bottom - 4);
  return s("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": ariaLabel },
    ...ticks.map((v) => s("line", { x1: left, x2: right, y1: Y(v), y2: Y(v), class: "er-grid" })),
    ...ticks.map((v) => s("text", { x: left - 6, y: Y(v) + 4, class: "er-axis", "text-anchor": "end" }, `${v.toFixed(1)}%`)),
    ...xTicks.map((t) => s("text", { x: X(t), y: H - 12, class: "er-axis", "text-anchor": t === 30 ? "end" : "middle" },
      t === 30 ? "30y" : String(t))),
    ...keyTenors.map((k) => s("line", { x1: X(k), x2: X(k), y1: top, y2: bottom, class: "er-key" })),
    ...lines.map((l) => s("path", { d: path(l.p), class: `er-line ${l.cls}` })),
    ...lines.map((l, n) => s("text", { x: labelX, y: labelY[n], class: `er-label ${l.cls}`, "text-anchor": "end" }, l.label)));
}

/** Diverging horizontal bars of key-rate DV01. */
export function keyRateChart(W, keys, values) {
  const rowH = 44;
  const H = keys.length * rowH + 16;
  const left = 44;
  const valueRoom = narrow(W) ? 72 : 84;
  const maxPos = Math.max(0, ...values);
  const maxNeg = Math.max(0, ...values.map((v) => -v));
  // negative labels sit right of the zero line, so only positive bars need room on the right
  const scale = (W - left - valueRoom - 8) / ((maxPos + maxNeg) || 1);
  const x0 = left + maxNeg * scale;
  const label = `Key-rate DV01 in euros per basis point: ${keys.map((k, n) => `${k} years ${eurSigned(values[n])}`).join("; ")}.`;
  return s("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": label },
    s("line", { x1: x0, x2: x0, y1: 4, y2: H - 4, class: "er-zero" }),
    ...keys.flatMap((k, n) => {
      const v = values[n];
      const y = 10 + n * rowH;
      const w = Math.max(Math.abs(v) * scale, 1);
      return [
        s("text", { x: 4, y: y + 19, class: "er-axis er-axis--big" }, `${k}y`),
        s("rect", { x: v >= 0 ? x0 : x0 - w, y, width: w, height: 28, rx: 4, class: v < 0 ? "er-bar er-bar--neg" : "er-bar" }),
        s("text", { x: v >= 0 ? x0 + w + 8 : x0 + 8, y: y + 19, class: v < 0 ? "er-value er-value--neg" : "er-value" },
          eurSigned(v)),
      ];
    }));
}

/** Next-day P&L bars, minus-VaR line, exceedance dots; the last point is the selected day. */
export function varChart(W, dates, pnl, varLine) {
  const H = narrow(W) ? 220 : 260;
  const left = 58;
  const right = W - 10;
  const top = 12;
  const bottom = H - 26;
  const vals = pnl.flatMap((v, n) => [v ?? 0, -varLine[n]]);
  const lo = Math.min(...vals);
  const hi = Math.max(0, ...vals);
  const n = dates.length;
  const X = (k) => left + (k / Math.max(n - 1, 1)) * (right - left);
  const Y = (v) => bottom - ((v - lo) / ((hi - lo) || 1)) * (bottom - top);
  const ticks = niceTicks(lo, hi, 4);
  const hits = pnl.map((v, k) => (v !== null && v < -varLine[k] ? k : -1)).filter((k) => k >= 0);
  const line = varLine.map((v, k) => `${k ? "L" : "M"}${X(k).toFixed(1)},${Y(-v).toFixed(1)}`).join(" ");
  const label = `Next-day profit and loss against minus the 99% VaR for ${n} days to ${longDate(dates.at(-1))}; ` +
    `${hits.length} exceedances.`;
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": label },
    ...ticks.map((v) => s("line", { x1: left, x2: right, y1: Y(v), y2: Y(v), class: v === 0 ? "er-zero" : "er-grid" })),
    ...ticks.map((v) => s("text", { x: left - 6, y: Y(v) + 4, class: "er-axis", "text-anchor": "end" }, eurK(v))),
    ...pnl.map((v, k) => (v === null ? null : s("line", { x1: X(k), x2: X(k), y1: Y(0), y2: Y(v), class: "er-pnl" }))),
    s("path", { d: line, class: "er-varline" }),
    ...hits.map((k) => s("circle", { cx: X(k), cy: Y(pnl[k]), r: 4, class: "er-hit" })),
    s("line", { x1: X(n - 1), x2: X(n - 1), y1: top, y2: bottom, class: "er-marker" }),
    s("text", { x: left, y: H - 6, class: "er-axis" }, shortDate(dates[0])),
    s("text", { x: right, y: H - 6, class: "er-axis", "text-anchor": "end" }, shortDate(dates.at(-1))));
  return { svg, hits: hits.length };
}

/** The 10-year AAA rate over the whole history; click picks a day. Returns {svg, xOf}. */
export function timelineChart(W, dates, rate10, bands, onPick) {
  const H = narrow(W) ? 170 : 200;
  const left = 40;
  const right = W - 10;
  const top = 10;
  const bottom = H - 24;
  const first = dates[0];
  const total = yearsBetween(first, dates.at(-1));
  const X = (iso) => left + (yearsBetween(first, iso) / total) * (right - left);
  const lo = Math.min(...rate10, 0) - 0.3;
  const hi = Math.max(...rate10) + 0.3;
  const Y = (v) => bottom - ((v - lo) / (hi - lo)) * (bottom - top);
  const stride = Math.max(1, Math.floor(dates.length / (2 * W)));
  let d = "";
  for (let k = 0; k < dates.length; k += stride) d += `${k ? "L" : "M"}${X(dates[k]).toFixed(1)},${Y(rate10[k]).toFixed(1)}`;
  const yearStep = W < 520 ? 6 : W < 800 ? 4 : 2;
  const years = [];
  for (let y = Number(first.slice(0, 4)) + 2; y <= Number(dates.at(-1).slice(0, 4)); y += yearStep) years.push(y);
  const marker = s("line", { x1: 0, x2: 0, y1: top, y2: bottom, class: "er-marker" });
  const svg = s("svg", {
    viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", class: "er-clickable",
    "aria-label": `AAA 10-year zero rate, ${shortDate(first)} to ${shortDate(dates.at(-1))}, with the backtest sub-periods shaded. Click to open a day.`,
    onclick: (e) => {
      const box = svg.getBoundingClientRect();
      const frac = ((e.clientX - box.left) * (W / box.width) - left) / (right - left);
      const when = new Date(parseISO(first).getTime() + Math.min(Math.max(frac, 0), 1) * total * 365.25 * 864e5);
      onPick(when.toISOString().slice(0, 10));
    },
  },
  ...bands.map((b, n) => (n % 2 ? null : s("rect", { x: X(b.start), y: top, width: X(b.end) - X(b.start), height: bottom - top, class: "er-band" }))),
  ...niceTicks(lo, hi, 4).map((v) => s("line", { x1: left, x2: right, y1: Y(v), y2: Y(v), class: v === 0 ? "er-zero" : "er-grid" })),
  ...niceTicks(lo, hi, 4).map((v) => s("text", { x: left - 6, y: Y(v) + 4, class: "er-axis", "text-anchor": "end" }, `${v}%`)),
  ...years.map((y) => s("text", { x: X(`${y}-01-01`), y: H - 6, class: "er-axis", "text-anchor": "middle" }, String(y))),
  s("path", { d, class: "er-line er-line--main" }),
  marker);
  const place = (iso) => {
    const x = X(iso).toFixed(1);
    marker.setAttribute("x1", x);
    marker.setAttribute("x2", x);
  };
  return { svg, place };
}

