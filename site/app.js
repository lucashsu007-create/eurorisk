// EuroRisk explorer: a daily risk note generated from the data (layout: reading column, D17).
// Reads ./data/*.json written by tools/export_site.py and computes nothing except the Svensson zero
// curve from the stored ECB parameters. Builds the DOM with createElement only (no innerHTML).

import { curveChart, keyRateChart, timelineChart, varChart } from "./charts.js";
import {
  eur, eurM, eurSigned, formatP, h, indexOnOrBefore, int, isoOf, listJoin, longDate, parseISO, pct,
  shortDate, two, zero,
} from "./util.js";

const DATA = new URL("./data/", import.meta.url);
const POSITION_NAMES = {
  BOND_2Y: "Bond 2y", BOND_5Y: "Bond 5y", BOND_10Y: "Bond 10y", BOND_30Y: "Bond 30y", SWAP_10Y: "Swap 10y, pay fixed",
};

const state = { meta: null, series: null, curves: null, i: 0, positions: {} };
const ui = {};

async function getJSON(name) {
  const res = await fetch(new URL(name, DATA));
  if (!res.ok) throw new Error(`${name}: HTTP ${res.status}`);
  return res.json();
}

const widthOf = (box) => Math.max(280, Math.floor(box.clientWidth - 2 * parseFloat(getComputedStyle(box).paddingLeft || 0)));
const eyebrow = (text) => h("p", { class: "er-eyebrow" }, text);

// ------------------------------------------------------------------ layout (built once)

function buildLayout(root) {
  const { meta } = state;
  ui.prev = h("button", { type: "button", class: "er-step", "aria-label": "Previous day with data", onclick: () => step(-1) }, "‹");
  ui.next = h("button", { type: "button", class: "er-step", "aria-label": "Next day with data", onclick: () => step(1) }, "›");
  ui.date = h("input", {
    type: "date", class: "er-date", id: "er-date", min: meta.first, max: meta.as_of,
    onchange: (e) => e.target.value && go(e.target.value),
  });
  ui.lead = h("p", { class: "er-lead" });
  ui.sub = h("p", { class: "er-sub" });
  const intro = h("section", { class: "er-intro", "aria-label": "Daily risk note" },
    h("div", { class: "er-datebar" },
      ui.prev, h("label", { class: "er-visually-hidden", for: "er-date" }, "Date"), ui.date, ui.next,
      h("a", { href: "#er-history", class: "er-jump" }, "or pick a day on the 22-year timeline ↓")),
    h("div", { "aria-live": "polite" }, ui.lead, ui.sub),
    h("p", { class: "er-meta" },
      `ECB AAA curve · five synthetic positions re-struck at par each month · data to ${shortDate(meta.as_of)}`));

  ui.curveTitle = h("h2", { class: "er-h2", id: "er-curve" });
  ui.curveChart = h("div", { class: "er-chart" });
  ui.curveNote = h("p", { class: "er-note" });
  const curve = h("section", { class: "er-section", "aria-labelledby": "er-curve" },
    eyebrow("01 · The curve"), ui.curveTitle, ui.curveChart, ui.curveNote);

  ui.riskTitle = h("h2", { class: "er-h2", id: "er-risk" });
  ui.riskChart = h("div", { class: "er-chart" });
  ui.riskNote = h("p", { class: "er-body" });
  ui.posBody = h("div", { class: "er-positions" }, h("p", { class: "er-note" }, "Loading…"));
  ui.posDetails = h("details", { class: "er-details", ontoggle: () => ui.posDetails.open && renderPositions() },
    h("summary", {}, "Show the five positions"), ui.posBody);
  const risk = h("section", { class: "er-section", "aria-labelledby": "er-risk" },
    eyebrow("02 · The risk"), ui.riskTitle, ui.riskChart, ui.riskNote, ui.posDetails);

  ui.checkTitle = h("h2", { class: "er-h2", id: "er-check" });
  ui.checkChart = h("div", { class: "er-chart" });
  ui.checkNote = h("p", { class: "er-note" });
  const check = h("section", { class: "er-section", "aria-labelledby": "er-check" },
    eyebrow("03 · The model check"), ui.checkTitle, ui.checkChart, ui.checkNote, backtestBlock());

  ui.timeline = h("div", { class: "er-chart" });
  const history = h("section", { class: "er-section", id: "er-history", "aria-labelledby": "er-hist" },
    eyebrow("04 · Pick another day"),
    h("h2", { class: "er-h2", id: "er-hist" }, "Twenty-two years of the AAA curve, from 5% to below zero and back."),
    ui.timeline,
    h("p", { class: "er-note" }, "Blue: the AAA 10-year zero rate. Shaded: the backtest sub-periods. Click the chart to open a day."),
    h("div", { class: "er-chips" },
      ...meta.events.map((ev) => h("button", { type: "button", class: "er-chip", onclick: () => go(ev.date, true) },
        `${ev.label} · ${shortDate(ev.date)}`)),
      h("button", { type: "button", class: "er-chip", onclick: () => go(meta.as_of, true) }, "Latest")));

  const excluded = meta.excluded.map((e) => `${e.date} (${e.max_abs_err_bp} bp)`).join(", ");
  const foot = h("p", { class: "er-note er-source" },
    "Source: European Central Bank, ECB Data Portal, dataset YC. Zero rates, prices, risk and VaR are EuroRisk ",
    "computations from the ECB's Svensson parameters; single-curve pricing off a government curve, not €STR/OIS; ",
    "synthetic positions. ", excluded ? `Excluded by the data-quality check: ${excluded}. ` : "", "Not investment advice.");

  ui.app = h("div", { class: "er-app" }, intro, curve, risk, check, history, foot);
  root.replaceChildren(ui.app);
}

function backtestBlock() {
  const { meta } = state;
  const rows = meta.backtest.filter((b) => b.window === meta.window);
  const full = rows.find((b) => b.period === "Full");
  const verdict = (p) => (p < meta.alpha ? "reject" : "pass");
  const card = (label, value, text, caution) =>
    h("article", { class: `er-card${caution ? " er-card--caution" : ""}` },
      h("span", { class: "er-card__label" }, label), h("strong", {}, value), h("span", {}, text));
  const cards = h("div", { class: "er-cards" },
    card(`${full.start.slice(0, 4)}–${full.end.slice(0, 4)} · ${meta.window} days`,
      `${full.x} / ${int(full.expected)}`, "exceedances vs expected", false),
    card("Kupiec", `p = ${formatP(full.p_pof)}`, `is the count right? ${verdict(full.p_pof)}`, full.p_pof < meta.alpha),
    card("Christoffersen", `p ${formatP(full.p_ind).startsWith("<") ? "" : "= "}${formatP(full.p_ind)}`,
      `do misses cluster? ${verdict(full.p_ind)}`, full.p_ind < meta.alpha));
  const sub = rows.filter((b) => b.period !== "Full" && b.period !== "Common");
  const cell = (p) => h("td", { class: p < meta.alpha ? "er-caution" : null }, `${formatP(p)} ${verdict(p)}`);
  const table = h("table", { class: "er-table" },
    h("caption", { class: "er-visually-hidden" }, `Backtest by period, ${meta.window}-day window`),
    h("thead", {}, h("tr", {}, ...["Period", "Days", "Exceed.", "Expected", "Kupiec p", "Christoffersen p"]
      .map((c) => h("th", { scope: "col" }, c)))),
    h("tbody", {}, ...sub.map((b) => h("tr", {},
      h("th", { scope: "row" }, b.period), h("td", {}, int(b.n)), h("td", {}, String(b.x)),
      h("td", {}, String(b.expected)), cell(b.p_pof), cell(b.p_ind)))));
  return h("div", { class: "er-backtest" }, cards,
    h("div", { class: "er-table-wrap" }, table),
    h("div", { class: "er-callout" },
      h("strong", {}, "What the number does not prove"),
      h("p", {}, "The count over twenty years is about right, but the misses come in clusters. Historical VaR ",
        "gives a calm day from two years ago the same weight as yesterday, so it reacts slowly when volatility jumps.")));
}

// ------------------------------------------------------------------ text and charts for one day

function curveOn(iso, curveId) {
  const k = indexOnOrBefore(state.curves.dates, iso);
  return k < 0 ? null : state.curves[curveId][k];
}

function renderText() {
  const { series, meta } = state;
  const i = state.i;
  const iso = series.dates[i];
  ui.date.value = iso;
  ui.prev.disabled = i === 0;
  ui.next.disabled = i === series.dates.length - 1;
  const dv01 = series.dv01[i];
  const keys = meta.key_tenors.map(String);
  const kr = keys.map((k) => series.kr[k][i]);
  const against = keys.filter((k, n) => kr[n] !== 0 && Math.sign(kr[n]) === -Math.sign(dv01));
  const long = dv01 >= 0;
  ui.lead.textContent = `On ${longDate(iso)}, the portfolio was worth ${eurM(series.pv[i])} and would ` +
    `${long ? "lose" : "gain"} ${eur(dv01)} for every basis point that rates rise.`;
  ui.sub.textContent = (against.length
    ? `That one number hides a ${long ? "short" : "long"} position at ${listJoin(against)} years. `
    : "All four key rates point the same way. ") +
    "Below: the curve that day, where the risk sits, and whether the next day's loss stayed inside the VaR.";

  // 01 the curve
  const today = curveOn(iso, meta.pricing_curve);
  const yearAgoIso = isoOf(new Date(parseISO(iso) - 365 * 864e5));
  const yearAgo = yearAgoIso >= state.curves.dates[0] ? curveOn(yearAgoIso, meta.pricing_curve) : null;
  const gov = curveOn(iso, "G_N_C");
  if (yearAgo) {
    const move = (t) => {
      const d = zero(today, t) - zero(yearAgo, t);
      return Math.abs(d) < 0.005 ? "unchanged" : `${two(Math.abs(d))} points ${d > 0 ? "higher" : "lower"}`;
    };
    ui.curveTitle.textContent = `Rates were ${move(2)} at 2 years than a year before, and ${move(30)} at 30.`;
  } else {
    ui.curveTitle.textContent = `The AAA curve ran from ${pct(zero(today, 0.25))} at three months to ${pct(zero(today, 30))} at 30 years.`;
  }
  ui.curveNote.textContent = `AAA zero rate ${pct(zero(today, 2))} at 2y, ${pct(zero(today, 10))} at 10y, ${pct(zero(today, 30))} at 30y` +
    (gov ? `. The all-government curve is ${two(zero(gov, 30) - zero(today, 30))} points above AAA at 30 years` : "") +
    ". Rebuilt from the ECB's Svensson parameters; continuous compounding; dotted lines mark the key tenors.";
  ui.curveLines = [
    yearAgo && { p: yearAgo, cls: "er-line--prev", label: "AAA a year earlier" },
    gov && { p: gov, cls: "er-line--gov", label: "All government" },
    { p: today, cls: "er-line--main", label: "AAA" },
  ].filter(Boolean);
  ui.curveLabel = `Zero curves on ${longDate(iso)}: AAA ${pct(zero(today, 2))} at 2 years, ${pct(zero(today, 10))} at 10, ` +
    `${pct(zero(today, 30))} at 30` + (gov ? `; all government ${pct(zero(gov, 30))} at 30` : "") +
    (yearAgo ? `; AAA a year earlier ${pct(zero(yearAgo, 30))} at 30` : "") + ".";

  // 02 the risk
  ui.kr = { keys, kr };
  ui.riskTitle.textContent = against.length
    ? `DV01 says ${long ? "long" : "short"}. At ${listJoin(against)} years the book is ${long ? "short" : "long"}.`
    : `DV01 says ${long ? "long" : "short"}, and every key rate agrees.`;
  ui.riskNote.textContent = `The four bars add up to the DV01 of ${eurSigned(dv01)} per basis point, so a parallel move ` +
    "of one basis point costs about that." + (against.length
    ? ` A move where ${listJoin(against)}-year rates ${long ? "fall" : "rise"} while the others ${long ? "rise" : "fall"} ` +
      "costs more, because every part loses at the same time."
    : "");

  // 03 the model check
  const w = String(meta.window);
  const varI = series.var[w][i];
  const pnl = series.pnl[i];
  if (varI === null) {
    ui.checkTitle.textContent = `There are not yet ${meta.window} days of history for a VaR on this day.`;
  } else {
    ui.checkTitle.textContent = `The VaR said the next day would not lose more than ${eur(varI)}.` +
      (pnl === null ? " The next day is not in the data yet."
        : ` It ${pnl < 0 ? "lost" : "gained"} ${eur(pnl)}.${pnl < -varI ? " That was an exceedance." : ""}`);
  }
}

function renderCharts() {
  const { series, meta } = state;
  const i = state.i;
  ui.curveChart.replaceChildren(curveChart(widthOf(ui.curveChart), ui.curveLines, meta.key_tenors, ui.curveLabel));
  ui.riskChart.replaceChildren(keyRateChart(widthOf(ui.riskChart), ui.kr.keys, ui.kr.kr));

  const w = String(meta.window);
  const idx = [];
  for (let k = Math.max(0, i - 499); k <= i; k += 1) if (series.var[w][k] !== null) idx.push(k);
  if (!idx.length) {
    ui.checkChart.replaceChildren(h("p", { class: "er-empty" }, "The VaR chart starts when the first window is full."));
    ui.checkNote.textContent = "";
  } else {
    const { svg, hits } = varChart(widthOf(ui.checkChart), idx.map((k) => series.dates[k]),
      idx.map((k) => series.pnl[k]), idx.map((k) => series.var[w][k]));
    ui.checkChart.replaceChildren(svg);
    ui.checkNote.textContent = `Grey: next-day P&L. Black line: minus the one-day 99% VaR (${meta.window}-day window). ` +
      `Orange dots: losses larger than the VaR (${hits} in this view).`;
  }
  ui.timelinePlace?.(series.dates[i]);
}

function renderTimeline() {
  const { curves, meta } = state;
  const rate10 = curves[meta.pricing_curve].map((p) => zero(p, 10));
  const bands = meta.backtest.filter((b) => b.window === meta.window && !["Full", "Common"].includes(b.period));
  const { svg, place } = timelineChart(widthOf(ui.timeline), curves.dates, rate10, bands, (iso) => go(iso, true));
  ui.timeline.replaceChildren(svg);
  ui.timelinePlace = place;
  place(state.series.dates[state.i]);
}

async function renderPositions() {
  const { series, meta } = state;
  const iso = series.dates[state.i];
  const year = iso.slice(0, 4);
  try {
    state.positions = { ...state.positions, [year]: state.positions[year] ?? await getJSON(`positions/${year}.json`) };
  } catch {
    ui.posBody.replaceChildren(h("p", { class: "er-note" }, "The positions could not be loaded."));
    return;
  }
  if (series.dates[state.i] !== iso) return; // the date changed while loading
  const rows = state.positions[year][iso] ?? [];
  const keys = meta.key_tenors;
  const num = (v) => eurSigned(v).replace("€", "");
  const table = h("table", { class: "er-table" },
    h("caption", { class: "er-visually-hidden" }, `Positions on ${longDate(iso)}`),
    h("thead", {}, h("tr", {}, ...["Position", "Rate", "Matures", "Value €", "Clean price", "DV01", ...keys.map((k) => `${k}y`)]
      .map((c) => h("th", { scope: "col" }, c)))),
    h("tbody", {}, ...rows.map((r) => h("tr", {},
      h("th", { scope: "row" }, POSITION_NAMES[r[0]] ?? r[0]),
      h("td", {}, `${r[1].toFixed(3)}%`), h("td", {}, shortDate(r[2])), h("td", {}, int(r[3])),
      h("td", {}, r.at(-1) === null ? "—" : r.at(-1).toFixed(3)), h("td", {}, num(r[4])),
      ...keys.map((_, n) => h("td", {}, num(r[5 + n])))))));
  ui.posBody.replaceChildren(h("div", { class: "er-table-wrap" }, table),
    h("p", { class: "er-note" }, "DV01 and key rates in € per basis point; positive = loses money when rates rise. ",
      "Bond prices per 100 for T+2 settlement. Swap: pays fixed annually (30/360), receives 6M (ACT/360), single curve."));
}

function render() {
  renderText();
  renderCharts();
  if (ui.posDetails.open) renderPositions();
  const url = new URL(window.location.href);
  url.searchParams.set("date", state.series.dates[state.i]);
  window.history.replaceState(null, "", url);
}

// ------------------------------------------------------------------ navigation and start

function go(iso, scroll = false) {
  state.i = Math.max(0, indexOnOrBefore(state.series.dates, iso));
  render();
  if (scroll) ui.app.querySelector(".er-intro").scrollIntoView({ behavior: "smooth", block: "start" });
}

function step(delta) {
  state.i = Math.min(Math.max(state.i + delta, 0), state.series.dates.length - 1);
  render();
}

async function main() {
  const root = document.getElementById("eurorisk-explorer");
  if (!root) return;
  try {
    const [meta, series, curves] = await Promise.all(["meta.json", "series.json", "curves.json"].map(getJSON));
    Object.assign(state, { meta, series, curves });
  } catch {
    root.append(h("p", { class: "er-error", role: "alert" }, "The explorer data could not be loaded. Please reload the page."));
    return;
  }
  buildLayout(root);
  const wanted = new URL(window.location.href).searchParams.get("date");
  state.i = Math.max(0, indexOnOrBefore(state.series.dates,
    wanted && /^\d{4}-\d{2}-\d{2}$/.test(wanted) ? wanted : state.meta.as_of));
  renderText();
  renderTimeline();
  renderCharts();
  let lastWidth = ui.app.clientWidth;
  let frame = 0;
  new ResizeObserver(() => {
    if (ui.app.clientWidth === lastWidth) return;
    lastWidth = ui.app.clientWidth;
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => { renderTimeline(); renderCharts(); });
  }).observe(ui.app);
}

main();
