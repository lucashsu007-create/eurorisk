# Decisions

Each methodological choice in EuroRisk, the options considered, the choice, and the reason.
Lucas made every choice; Claude proposed the options and the trade-offs.
Where no reason was given, the entry says so and quotes the trade-off that was accepted.

Format: **Options** (first = proposed recommendation) → **Choice** → **Reason** → **Where in code/config**.

---

## D1 — Which ECB curve to price off (2026-12-03)

- **Options:** (a) fetch and store both AAA (`G_N_A`) and all-government (`G_N_C`), price off AAA;
  (b) AAA only; (c) all-government only.
- **Choice:** (a).
- **Reason:** not given; accepted the trade-off: AAA is the nearest to a risk-free government curve and
  keeps credit spreads out of "rate" risk; storing both allows a comparison at almost no cost.
  Known weakness: the set of AAA countries changes over time, which can cause jumps in the curve.
- **Where:** `config.toml` `[ecb] curves`, `[curve] pricing_curve`.

## D2 — Day-count and date conventions (2026-12-03)

- **Options:** (a) market day counts, weekend roll only, no holiday calendar; (b) full market standard
  with the TARGET calendar and modified following; (c) ACT/365F everywhere, unadjusted dates.
- **Choice:** (b) — not the proposed recommendation.
- **Reason:** not given. Trade-off accepted: more code (calendar, Easter rule, date rolls) for a very small
  effect on PV and risk, in exchange for conventions that match how the instruments really trade.
- **Detail:** bonds ACT/ACT ICMA, annual coupons, T+2 settlement, unadjusted coupon dates for accrual,
  payment on the following business day; swap fixed leg 30/360 annual, float leg ACT/360 semi-annual
  (6M EURIBOR, single curve), T+2 spot start, modified following; TARGET holidays: 1 Jan, Good Friday,
  Easter Monday, 1 May, 25 Dec, 26 Dec.
- **Where:** `config.toml` `[conventions]`, `src/eurorisk/dates.py`.

## D3 — How the portfolio moves through time (2026-12-03)

- **Options:** (a) monthly roll: on the last data day of each month, replace each position with a new
  par instrument at the same tenor; (b) daily constant maturity; (c) one fixed set of instruments, no roll.
- **Choice:** (a).
- **Reason:** not given; accepted the trade-off: the risk profile stays stable over 20 years (so the
  backtest compares like with like), while instruments still age within each month and values move off par.
- **Where:** `config.toml` `[portfolio] roll`, `src/eurorisk/portfolio.py`.

## D4 — Role of the 10y swap (2026-12-03)

- **Options:** (a) pay fixed, fixed notional (partial hedge); (b) pay fixed, notional reset to make the
  portfolio DV01-neutral; (c) receive fixed.
- **Choice:** (a).
- **Reason:** not given; accepted the trade-off: a simple treasury-style partial hedge; some level risk
  and curve risk stay, which the key-rate view then shows.
- **Where:** `config.toml` `[[portfolio.positions]] SWAP_10Y`.

## D5 — VaR scenario shifts (2026-12-03)

- **Options:** (a) absolute daily changes of zero rates on a fixed tenor grid, added to today's curve;
  (b) daily changes of the Svensson parameters; (c) relative (ratio) changes of rates.
- **Choice:** (a).
- **Reason:** not given; accepted the trade-off: works with negative rates (2014–2022); the fitted
  Svensson parameters are not stable day to day; ratios fail near zero.
- **Where:** `config.toml` `[var] scenario_grid_y`, `src/eurorisk/var.py`.

## D6 — VaR revaluation method (2026-12-03)

- **Options:** (a) full revaluation; (b) key-rate delta approximation; (c) full revaluation plus delta as
  a comparison column.
- **Choice:** (a).
- **Reason:** not given; accepted the trade-off: exact under the model and includes convexity, and it is
  fast enough at this portfolio size.
- **Where:** `src/eurorisk/var.py`.

## D7 — VaR window length (2026-12-03)

- **Options:** (a) 500 days; (b) 250 days; (c) 1000 days. The other two are reported as sensitivity.
- **Choice:** (a) 500 days, with 250 and 1000 in the backtest table.
- **Reason:** not given; accepted the trade-off: the 99 % quantile is the 5th worst of 500, a more
  stable estimate than the 3rd worst of 250; it reacts more slowly to a new regime.
- **Where:** `config.toml` `[var] window`, `sensitivity_windows`.

## D8 — Key-rate definition (2026-12-03)

- **Options:** (a) triangular 1 bp zero-rate bumps at 2/5/10/30y, flat outside the end keys;
  (b) bucket bumps; (c) par-rate bumps with a bootstrap.
- **Choice:** (a).
- **Reason:** not given; accepted the trade-off: smooth, and the four key-rate DV01s sum to the parallel
  DV01; par-rate key rates are closer to desk practice but need a bootstrap on top of Svensson.
- **Where:** `config.toml` `[risk] key_tenors_y`, `src/eurorisk/risk.py`.

## D9 — Backtest P&L definition (2026-12-03)

- **Options:** (a) P&L includes one-day carry: held positions revalued at the next business day on the
  next day's curve, and VaR scenarios also age one day; (b) pure market move, no time passage.
- **Choice:** (a).
- **Reason:** not given; accepted the trade-off: it is the P&L the book really makes, and both sides of
  the comparison (VaR and P&L) use the same time step.
- **Where:** `config.toml` `[var] carry`, `src/eurorisk/var.py`.

## D10 — Backtest period (2026-12-03)

- **Options:** (a) full history (from about autumn 2006, when the first 500-day window is full) plus
  sub-periods; (b) last 5 years; (c) 2010–2026.
- **Choice:** (a).
- **Reason:** not given; accepted the trade-off: ~5,000 days give the tests power, and the sub-periods
  show in which regimes the model fails.
- **Where:** `config.toml` `[backtest] periods`.

## D11 — Data in the public repo (2026-12-03)

- **Options:** (a) commit a small CSV snapshot of the Svensson parameters; (b) commit nothing;
  (c) commit the SQLite database.
- **Choice:** (a). Raw downloads and the database stay out of git.
- **Reason:** not given; accepted the trade-off: anyone can clone and run offline; the update command
  adds new days; no binary database in git.
- **Where:** `data/snapshot/`, `.gitignore`.

## D12 — How EuroRisk appears on the website (2026-12-03)

- **Options:** (a) public repo + project card on the site; (b) plus a hosted Streamlit app;
  (c) plus a static results page.
- **Choice:** (a) on 2026-12-03; **revised the same day** (see below).
- **Reason:** not given; accepted the trade-off: no server to keep alive; the README carries the results.
- **Revision (2026-12-03):** Lucas asked for a UI on the website. New options: (a) a `/work/eurorisk/`
  case study in the site's editorial pattern plus an interactive static explorer at `/eurorisk/`;
  (b) case study only, static charts; (c) keep card only. **Choice:** (a). Reason: not given; accepted the
  trade-off: same pattern as the site's Toolkit and Gaia Logbook pages, at the cost of about 4–5 h more.
- **Where:** `lucas-hsu-site-github`: `src/data/projects.ts`, `src/pages/work/eurorisk.astro`,
  `src/pages/eurorisk.astro`, `public/eurorisk-app/` (synced), via a PR.

## D13 — Days where the ECB parameters miss the ECB's own spot rates (2026-12-03)

- **Finding:** rebuilt zero rates were compared with all 68,244 published spot rates (2004-09-06 to
  2026-12-02). All-government curve: max error 1e-10 pp. AAA curve: 2022-06-23 misses by up to 5.6 bp
  (30y) and 3.8 bp (20y); 2007-05-23 to 2007-05-28 miss by at most 0.006 bp; every other day < 1e-8 pp.
  On 2022-06-23 BETA0 is published with 8 decimals (others 15+); a refit of BETA0 and BETA1 alone still
  leaves 2.9 bp, so more than one parameter is inconsistent. Unchanged, the day gives two false 30y moves
  (about −13 bp, then +10 bp) in the P&L, the backtest and 500 days of VaR scenarios.
- **Options:** (a) a daily check stores the max error per date in `data_quality`; dates above a threshold
  (0.1 bp) leave the pricing history; (b) keep every date, flag only; (c) refit all six parameters to the
  published spot rates and par yields on flagged dates.
- **Choice:** (a).
- **Reason:** not given; accepted the trade-off: one daily step becomes a two-day step once, instead of
  two false moves; the curve stays the ECB's own on every date that is used.
- **Where:** `config.toml` `[quality] max_spot_error_bp`, `src/eurorisk/quality.py`, table `data_quality`.

## D14 — How the website explorer is built (2026-12-03)

- **Options:** (a) EuroRisk exports static JSON plus a plain JS/SVG app, synced into the site's `public/`
  with `SOURCE.txt` and a content hash; (b) an Astro page with a React chart island; (c) host the
  Streamlit app on a server and link or frame it.
- **Choice:** (a).
- **Reason:** not given; accepted the trade-off: no new dependency, no server, simple CSP; the site has no
  application server by design. The Streamlit dashboard stays as the local tool.
- **Where:** `tools/export_site.py` and `site/` (app.js, charts.js, util.js, app.css) in this repo →
  `public/eurorisk-app/` in the site repo, with `SOURCE.txt` (commit and content hash).

## D15 — Look of the case study and explorer (2026-12-03)

- **Options:** (a) the site's editorial tokens (paper `#f4f0e8`, Newsreader / Instrument Sans / IBM Plex
  Mono, accent `#1747b8`); (b) an own darker "risk desk" world inside the site frame.
- **Choice:** (a).
- **Reason:** not given; accepted the trade-off: one visual system across the site, calm and readable
  for a reviewer; less distinct identity than a separate world.

## D16 — Homepage placement (2026-12-03)

- **Options:** (a) `featured: "secondary"`; (b) `featured: "primary"` (first, moves Gaia Logbook down);
  (c) `featured: "archive"` (Work page only).
- **Choice:** (a).
- **Reason:** not given; accepted the trade-off: visible on the homepage without moving Gaia Logbook,
  which stays first for now; EuroRisk can be promoted later.

## D17 — Explorer layout (2026-12-03)

- **Options** (drawn on the Claude Design canvas): (a) plan A, a desk grid: every panel for one day on
  one screen; (b) plan B, a reading column: a daily risk note generated from the data, one sentence
  headline and one chart for each section, the 22-year timeline at the end to pick another day.
- **Choice:** (b) — not the proposed default order (A was drawn first).
- **Reason:** not given; accepted the trade-off: easier to read for a reviewer who is not on a desk,
  at the cost of less information on one screen. The positions table moves into a "Show the five
  positions" disclosure.
- **Where:** `/eurorisk/` on the site; layout from canvas artboard "Plan B".
