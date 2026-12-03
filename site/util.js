// Helpers for the EuroRisk explorer: DOM builders, number and date formats, the Svensson curve.

const SVG_NS = "http://www.w3.org/2000/svg";
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
  "October", "November", "December"];
const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

function build(node, attrs, children, isSvg) {
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "class" && !isSvg) node.className = v;
    else node.setAttribute(k, v === true ? "" : String(v));
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

/** HTML element; children are nodes or strings (never parsed as HTML). */
export const h = (tag, attrs = {}, ...children) => build(document.createElement(tag), attrs, children, false);
/** SVG element. */
export const s = (tag, attrs = {}, ...children) => build(document.createElementNS(SVG_NS, tag), attrs, children, true);

const nf0 = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
const nf2 = new Intl.NumberFormat("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const int = (x) => nf0.format(x);
export const eur = (x) => `€${nf0.format(Math.abs(x))}`;
export const eurSigned = (x) => `${x < 0 ? "−" : x > 0 ? "+" : ""}${eur(x)}`;
export const eurM = (x) => `€${nf2.format(x / 1e6)}m`;
export const two = (x) => nf2.format(x);
export const pct = (x) => `${x < 0 ? "−" : ""}${nf2.format(Math.abs(x))}%`;
export const eurK = (v) => (v === 0 ? "€0" : `${v < 0 ? "−" : ""}€${nf0.format(Math.abs(v) / 1000)}k`);

/** p-value for display: three significant digits, '< 0.001' below that. */
export function formatP(p) {
  if (p < 0.001) return "< 0.001";
  return Number(p.toPrecision(3)).toString();
}

export function parseISO(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}
export const isoOf = (date) => date.toISOString().slice(0, 10);
export function longDate(iso) {
  const d = parseISO(iso);
  return `${WEEKDAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}
export function shortDate(iso) {
  const d = parseISO(iso);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()].slice(0, 3)} ${d.getUTCFullYear()}`;
}
export const yearsBetween = (a, b) => (parseISO(b) - parseISO(a)) / (365.25 * 864e5);

/** Last index k with dates[k] <= iso, or -1 if iso is before the first date. Dates are sorted ISO strings. */
export function indexOnOrBefore(dates, iso) {
  if (!dates.length || iso < dates[0]) return -1;
  let lo = 0;
  let hi = dates.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (dates[mid] <= iso) lo = mid;
    else hi = mid - 1;
  }
  return lo;
}

/** ECB Svensson zero rate in percent (continuous compounding); p = [b0, b1, b2, b3, tau1, tau2], t in years. */
export function zero(p, t) {
  const [b0, b1, b2, b3, t1, t2] = p;
  const f = (x) => (x === 0 ? 1 : -Math.expm1(-x) / x);
  const x1 = t / t1;
  const x2 = t / t2;
  return b0 + b1 * f(x1) + b2 * (f(x1) - Math.exp(-x1)) + b3 * (f(x2) - Math.exp(-x2));
}

/** Round tick values covering [lo, hi] with about `count` steps of 1, 2, 2.5 or 5 x 10^n. */
export function niceTicks(lo, hi, count = 5) {
  const span = hi - lo || 1;
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((m) => m >= raw);
  const ticks = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) ticks.push(Number(v.toFixed(10)));
  return ticks;
}

export function listJoin(items) {
  if (items.length <= 1) return items.join("");
  return `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`;
}

/** Spread label positions (sorted top to bottom) so that neighbours are at least `gap` apart. */
export function spreadLabels(ys, gap, min, max) {
  const order = ys.map((y, n) => [y, n]).sort((a, b) => a[0] - b[0]);
  const out = new Array(ys.length);
  let prev = -Infinity;
  for (const [y, n] of order) {
    const v = Math.max(y, prev + gap, min);
    out[n] = v;
    prev = v;
  }
  const overflow = prev - max;
  if (overflow > 0) for (let n = 0; n < out.length; n += 1) out[n] -= overflow;
  return out;
}
