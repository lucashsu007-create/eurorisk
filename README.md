# EuroRisk

Every day since 2004, EuroRisk prices a small euro government bond + interest-rate swap portfolio off the
ECB euro-area yield curve, measures its interest-rate risk, and tests whether its risk model holds up.

- **Data:** ECB Data Portal, dataset `YC` — daily Svensson parameters for the AAA and the all-government
  euro-area curves, 6 Sep 2004 to today, stored raw with checksums.
- **Pricing:** four fixed-coupon bonds and a 10-year pay-fixed swap, market conventions on the TARGET
  calendar, one curve for discounting and forwards.
- **Risk:** DV01, key-rate DV01 and key-rate durations (2, 5, 10, 30 years), one-day 99% historical VaR.
- **Model check:** 20 years of VaR backtest with the Kupiec and Christoffersen tests.
- **Tool:** a Streamlit dashboard — pick a date, see the curve, positions, risk and the VaR history.

Each methodological choice, the options it beat and the trade-off are logged in [DECISIONS.md](DECISIONS.md).

![Dashboard](docs/figures/dashboard.png)

## Run it

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 and the dependencies).

```bash
make all     # fetch new ECB days, rebuild every table (about 30 s from a fresh clone)
make app     # Streamlit dashboard on http://localhost:8501
make test    # 119 Python tests + 8 JavaScript tests, offline
```

`make all` runs `eurorisk update` then `eurorisk build`. A fresh clone starts from the committed parameter
snapshot (`data/snapshot/curve_params.csv`) and the data-quality exclusion list
(`data/snapshot/quality_exclusions.csv`), so it also works offline with the same results; with a network
it adds the days since the snapshot. A repeated update with no new ECB data adds no rows and no files.
`uv run python scripts/checks.py` recomputes the ECB consistency check and the P&L-explain figure below. Raw downloads (`data/raw/`) and the database (`data/eurorisk.sqlite`) are rebuilt and
not committed. Everything is set in one file, [config.toml](config.toml).

## Website explorer

The same results as a public page: a daily risk note generated from the data (reading-column layout,
D17) — pick a date to see the curve, the key-rate risk, and whether the next day's loss stayed inside
the VaR. Plain JavaScript and SVG, no framework, no server; it reads JSON exported from the database.

```bash
make site                                        # export site/data/ from the database
uv run python -m http.server -d site 8600        # local preview on http://localhost:8600
uv run python tools/export_site.py --to <site>/public/eurorisk-app   # synchronized copy for the website
```

## Results

All numbers below are from the data up to **2 December 2026**, AAA curve.

### Risk on the latest date

| | Value | DV01 | Key-rate DV01 2y | 5y | 10y | 30y | VaR 99%, 1 day (500 d) |
|---|---|---|---|---|---|---|---|
| Portfolio | €34.95m | **+€12,309** per bp | +€2,908 | +€4,550 | **−€2,001** | +€6,852 | €95,284 |

DV01 says the book is long rates (it loses about €12.3k if every zero rate rises 1 bp). The key rates show
more: the pay-fixed swap more than offsets the 10-year bond, so the book is **short at 10 years** and long
at 2, 5 and 30. A curve twist — 10-year rates down while the others rise — loses on every bucket at once,
which a single DV01 cannot show.

Over 20 years, the key-rate DV01s explain **99.6%** of the variance of the daily P&L (carry removed);
the rest is curve moves between the key tenors and convexity.

### Backtest: 99% one-day historical VaR, 500-day window

![VaR backtest](docs/figures/var_backtest_500.png)

| Period | Days | Exceedances | Expected | Kupiec p | Christoffersen p |
|---|---|---|---|---|---|
| **Full, Aug 2006 – Dec 2026** | 5,185 | **65** | 51.9 | **0.077** pass | **0.0001** reject |
| 2006–07 pre-crisis | 352 | 3 | 3.5 | 0.78 | 0.82 |
| 2008–09 financial crisis | 512 | 16 | 5.1 | **0.0001** reject | 0.52 |
| 2010–12 euro crisis | 771 | 6 | 7.7 | 0.52 | 0.76 |
| 2013–21 low and negative rates | 2,294 | 25 | 22.9 | 0.67 | **0.0001** reject |
| 2022– hikes and after | 1,256 | 15 | 12.6 | 0.50 | 0.17 |

Window sensitivity on the common range (Jul 2008 – Dec 2026, 4,685 days, 46.9 expected):
250 days 71 exceedances (Kupiec p 0.001, reject); 500 days 56 (p 0.19); 1,000 days 57 (p 0.15).
Christoffersen rejects all three windows.

**Reading.** Over the full history the 500-day VaR has about the right *number* of misses, but they
*cluster*: in 2008, mid-2015 (the Bund sell-off), autumn 2019 – March 2020, and 2022. That is the main
weakness of historical VaR: it weights a calm day from 18 months ago the same as yesterday, so it reacts
slowly when volatility jumps — and later drops in a step when a large day leaves the window (visible in the
chart). The shorter 250-day window reacts faster but has too many misses overall; the 1,000-day window
is steadier but slower. Nothing was tuned to make a period pass.

### A data finding

The ECB publishes both the Svensson parameters and the spot rates they imply. EuroRisk compares the
two every day. Over all 68,244 published spot rates, every day matches within 0.01 bp — except
**23 June 2022** on the AAA curve, where the published parameters miss the ECB's own 30-year spot rate by
5.6 bp. Kept in, that day would create two false 30-year moves (about −13 bp, then +10 bp) in the P&L, the
backtest and 500 days of VaR scenarios. A data-quality rule (threshold 0.1 bp) drops it (D13). The list of
dropped dates is committed with the snapshot, so a build without the published spot rates drops it too.

## Design

```
ECB SDMX API ──> data/raw/<date>/*.csv + sha256 ──> SQLite (curve_params, ecb_rates)
                                                          │
            data-quality check vs ECB spot rates (D13) ───┤
                                                          ▼
   Svensson curve ─> monthly par portfolio ─> PV, DV01, key rates ─> historical VaR ─> backtests
                                                          │
                                   SQLite (valuations, key_rate_risk, risk_results, backtest_results)
                                                          ▼
                                                 Streamlit dashboard
```

| Module | Role |
|---|---|
| `ecb.py` | SDMX fetch with retries; raw file + sha256 for each download that brings new or changed values; otherwise nothing changes (idempotent); 404 = wrong key, an error |
| `db.py` | SQLite schema, upserts, the CSV snapshot |
| `quality.py` | rebuilt zero rates vs ECB-published spot rates; the exclusion list kept with the snapshot (D13) |
| `curve.py` | Svensson zero rates, discount factors, parallel / key-rate / scenario shifts |
| `dates.py` | TARGET calendar (Easter rule), date rolls, schedules, ACT/ACT ICMA, 30/360, ACT/360 |
| `instruments.py`, `pricing.py` | bond and swap, par coupon / par swap rate, dirty/clean/accrued |
| `risk.py` | equivalent cash flows; closed-form DV01 and key-rate DV01 |
| `portfolio.py` | monthly roll, daily valuation of held instruments |
| `var.py`, `build.py` | historical VaR by full revaluation; the full history as pure functions |
| `backtest.py` | Kupiec, Christoffersen, conditional coverage, per-period table |
| `pipeline.py` | CLI: `eurorisk update`, `build`, `all` |

### Method

- **Curve.** ECB Svensson model, continuous compounding, rates in percent, TAU in years:
  `z(t) = b0 + b1·f(t/τ1) + b2·(f(t/τ1) − e^(−t/τ1)) + b3·(f(t/τ2) − e^(−t/τ2))`, `f(x) = (1 − e^(−x))/x`.
  `DF(t) = exp(−z(t)·t)`, with t = ACT/365F from the valuation date.
- **Instruments.** Bonds: annual coupons, ACT/ACT ICMA, T+2 settlement, payment on the following TARGET
  day, issued at their par coupon. Swap: T+2 spot start, fixed leg annual 30/360, float leg semi-annual
  ACT/360 (6M), modified following, first float period fixed on the trade date, struck at its par rate.
- **Portfolio through time (D3).** On the last TARGET day of each month (or the next day with ECB data;
  the ECB published no curve on ten TARGET days, mostly 24 or 31 December) every position is replaced by a new par
  instrument at the same tenor: 2y, 5y, 10y bonds €10m each, 30y bond €5m, 10y swap €15m pay fixed (D4).
- **Risk.** In a single-curve model each instrument is a set of fixed equivalent cash flows (the swap's
  float leg telescopes to +N at the end of its fixed first period and −N at maturity), so
  `DV01 = 10⁻⁴ Σ a_j t_j DF_j` and key-rate DV01 uses triangular weights at 2/5/10/30 years that sum to
  one (D8). Key-rate duration = key-rate DV01 / PV × 10⁴, for bonds only.
- **VaR (D5–D7, D9).** Scenarios are the last 500 absolute daily changes of zero rates on a 17-point
  tenor grid (3m–30y) that end on or before the VaR date, interpolated to each cash-flow maturity and
  added to today's curve. Full revaluation. Each scenario ages the book one TARGET day, like the realised
  P&L it is tested against. VaR = minus the 5th worst of 500 scenario P&Ls.
- **Backtests.** Kupiec: `LR = −2 ln[(1−p)^(n−x) p^x] + 2 ln[(1−x/n)^(n−x) (x/n)^x] ~ χ²(1)`.
  Christoffersen independence: likelihood ratio of a first-order Markov chain of exceedances against
  independence, `~ χ²(1)`. Conditional coverage = their sum, `~ χ²(2)`. 5% level.

## Tests

`make test` runs 119 tests offline (a 5-date ECB fixture and seeded synthetic histories). The five
required by the brief:

| Requirement | Test |
|---|---|
| A bond with coupon = its par yield prices at 100 | `test_pricing.py::test_bond_at_par_yield_prices_at_100` (+ all fixture dates, both curves) |
| A swap at its par rate is worth 0 at inception | `test_pricing.py::test_swap_at_par_rate_is_worth_zero_at_inception` |
| Analytical DV01 = finite-difference bump | `test_risk.py::test_analytic_dv01_matches_finite_difference` (±1 bp, rel. 1e-4, new and aged) |
| Curve reproduces ECB spot rates | `test_curve.py::test_curve_reproduces_ecb_spot_rates` (5 dates × 2 curves × 7 tenors, 1e-6 pp) |
| VaR uses only data before each date | `test_var.py::test_var_uses_no_data_after_its_date` (rewrites every curve after t; VaR(t) unchanged) |

Others cover the TARGET calendar, day counts, key rates summing to DV01, the idempotent update (with a
fake ECB that honours `startPeriod`), retries and 404s, the data-quality rule online and offline, the roll
over missing ECB days, cash paid between dates, the sign and size of P&L for a +1 bp move, Kupiec against
scipy's binomial likelihood ratio, Christoffersen edge cases, unsupported config values, and a dashboard
smoke test. The par-bond test is partly algebraic (the par coupon and the price share the schedule code);
the hand-computed coupon and accrued-interest tests check that code independently.

## Assumptions and limitations

- **Government curve, not OIS.** Discounting uses the ECB AAA government curve, not €STR. Government
  yields differ from €STR swap rates by a spread that moves over time (convenience value, supply,
  collateral demand), so this is a bond-market discount curve, not the market's risk-free curve.
- **Single curve.** Swap forwards come from the same curve; there is no EURIBOR–€STR basis, so the swap
  is a rates instrument here, not a basis or spread position.
- **No credit spreads** and no country choice: the bonds are generic AAA bonds. The set of AAA countries
  changes over time, which can move the curve without any market move.
- **No convexity adjustments** (none are needed for these linear instruments under one curve), no bid/ask,
  no transaction costs, no funding, no repo.
- **Synthetic positions,** re-struck at par monthly; the P&L of the roll itself is not modelled.
- **Historical VaR** assumes the last 500 days describe tomorrow; it has no stressed window and gives no
  information beyond the 99% quantile (no expected shortfall).
- **ECB par yields** (`PY_*`) could not be reproduced closer than about 0.75 bp with the formula in the
  ECB technical notes; they are not used.
- Eleven realised P&L values span two TARGET days because the next TARGET day has no usable curve (ten ECB
  gaps and the D13 date); the VaR they are tested against is still one day. None is an exceedance.

## What I'd add with real desk data

- **Multi-curve:** €STR discounting with EURIBOR projection curves bootstrapped from market quotes, and
  key rates on par instruments the desk actually hedges with.
- **Real positions** with actual cash flows, fixings and trade history, and **P&L explain** that splits
  each day into carry, curve, basis and new trades.
- **Expected shortfall** and a stressed-period window next to the VaR, with volatility scaling
  (filtered historical simulation) to answer the clustering the backtest found.
- Liquidity horizons per instrument, bid/ask, and intraday data for the days that matter.

## Data source

Source: **European Central Bank**, ECB Data Portal, dataset `YC` (euro area yield curves),
series `YC.B.U2.EUR.4F.{G_N_A,G_N_C}.SV_C_YM.*`. ECB statistics may be reused provided the ECB is cited as
the source ([ECB copyright notice](https://www.ecb.europa.eu/services/disclaimer/html/index.en.html)).
**Changes made by EuroRisk:** zero rates, prices, risk figures and VaR are computed from the ECB's Svensson
parameters; one AAA date (2022-06-23) is excluded by the data-quality rule. The committed snapshot holds the
parameters as published, and `quality_exclusions.csv` lists the excluded date with its error.

## License

Code: MIT, see [LICENSE](LICENSE). ECB data: see Data source.
