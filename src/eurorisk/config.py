"""Load and validate config.toml into frozen dataclasses.

One config file drives every command. Paths in the file are relative to the repo root.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "config.toml"


@dataclass(frozen=True)
class EcbConfig:
    base_url: str
    key_prefix: str
    model: str
    curves: tuple[str, ...]
    params: tuple[str, ...]
    spot_tenors_y: tuple[int, ...]
    par_tenors_y: tuple[int, ...]
    start_date: date
    overlap_days: int
    timeout_s: int
    retries: int


@dataclass(frozen=True)
class Conventions:
    calendar: str
    business_day_rule: str
    settlement_days: int
    bond_coupon_freq: int
    bond_day_count: str
    bond_pay_rule: str
    swap_fixed_freq: int
    swap_fixed_day_count: str
    swap_float_freq: int
    swap_float_day_count: str


@dataclass(frozen=True)
class PositionSpec:
    id: str
    kind: str  # "bond" | "swap"
    tenor_y: int
    notional: float
    direction: str = "long"  # bonds: "long"; swaps: "pay_fixed" | "receive_fixed"


@dataclass(frozen=True)
class Period:
    name: str
    start: date
    end: date


@dataclass(frozen=True)
class Config:
    seed: int
    raw_dir: Path
    snapshot_dir: Path
    db: Path
    ecb: EcbConfig
    pricing_curve: str
    max_spot_error_bp: float
    conventions: Conventions
    roll: str
    positions: tuple[PositionSpec, ...]
    key_tenors_y: tuple[float, ...]
    confidence: float
    window: int
    sensitivity_windows: tuple[int, ...]
    scenario_grid_y: tuple[float, ...]
    carry: bool
    alpha: float
    periods: tuple[Period, ...]

    @property
    def all_windows(self) -> tuple[int, ...]:
        return (self.window, *self.sensitivity_windows)


def _date(x: str | date) -> date:
    return x if isinstance(x, date) else date.fromisoformat(x)


def load_config(path: Path | str = DEFAULT_CONFIG) -> Config:
    path = Path(path)
    raw = tomllib.loads(path.read_text())
    root = path.resolve().parent

    e = raw["ecb"]
    ecb = EcbConfig(
        base_url=e["base_url"],
        key_prefix=e["key_prefix"],
        model=e["model"],
        curves=tuple(e["curves"]),
        params=tuple(e["params"]),
        spot_tenors_y=tuple(e["spot_tenors_y"]),
        par_tenors_y=tuple(e["par_tenors_y"]),
        start_date=_date(e["start_date"]),
        overlap_days=int(e["overlap_days"]),
        timeout_s=int(e["timeout_s"]),
        retries=int(e["retries"]),
    )
    conv = Conventions(**raw["conventions"])
    positions = tuple(PositionSpec(**p) for p in raw["portfolio"]["positions"])
    periods = tuple(
        Period(p["name"], _date(p["start"]), _date(p["end"])) for p in raw["backtest"]["periods"]
    )

    cfg = Config(
        seed=int(raw["run"]["seed"]),
        raw_dir=root / raw["paths"]["raw_dir"],
        snapshot_dir=root / raw["paths"]["snapshot_dir"],
        db=root / raw["paths"]["db"],
        ecb=ecb,
        pricing_curve=raw["curve"]["pricing_curve"],
        max_spot_error_bp=float(raw["quality"]["max_spot_error_bp"]),
        conventions=conv,
        roll=raw["portfolio"]["roll"],
        positions=positions,
        key_tenors_y=tuple(float(k) for k in raw["risk"]["key_tenors_y"]),
        confidence=float(raw["var"]["confidence"]),
        window=int(raw["var"]["window"]),
        sensitivity_windows=tuple(int(w) for w in raw["var"]["sensitivity_windows"]),
        scenario_grid_y=tuple(float(g) for g in raw["var"]["scenario_grid_y"]),
        carry=bool(raw["var"]["carry"]),
        alpha=float(raw["backtest"]["alpha"]),
        periods=periods,
    )
    _validate(cfg)
    return cfg


SUPPORTED = {
    "calendar": {"TARGET"},
    "business_day_rule": {"following", "modified_following", "unadjusted"},
    "bond_pay_rule": {"following", "modified_following", "unadjusted"},
    "bond_day_count": {"ACT/ACT-ICMA"},
    "swap_fixed_day_count": {"30/360", "ACT/360", "ACT/365F"},
    "swap_float_day_count": {"30/360", "ACT/360", "ACT/365F"},
}


def _validate(cfg: Config) -> None:
    for field, allowed in SUPPORTED.items():
        value = getattr(cfg.conventions, field)
        if value not in allowed:
            msg = f"conventions.{field} = {value!r} is not implemented; use one of {sorted(allowed)}"
            raise ValueError(msg)
    for field in ("bond_coupon_freq", "swap_fixed_freq", "swap_float_freq"):
        if 12 % getattr(cfg.conventions, field):
            raise ValueError(f"conventions.{field} must divide 12")
    if not 0.0 < cfg.alpha < 0.5:
        raise ValueError("backtest.alpha must be in (0, 0.5)")
    if cfg.pricing_curve not in cfg.ecb.curves:
        raise ValueError(f"pricing_curve {cfg.pricing_curve!r} is not in ecb.curves")
    if cfg.roll not in ("monthly", "daily"):
        raise ValueError(f"portfolio.roll must be 'monthly' or 'daily', got {cfg.roll!r}")
    if not 0.5 < cfg.confidence < 1.0:
        raise ValueError("var.confidence must be in (0.5, 1)")
    if list(cfg.key_tenors_y) != sorted(cfg.key_tenors_y):
        raise ValueError("risk.key_tenors_y must be increasing")
    if list(cfg.scenario_grid_y) != sorted(cfg.scenario_grid_y):
        raise ValueError("var.scenario_grid_y must be increasing")
    if cfg.scenario_grid_y[-1] < max(p.tenor_y for p in cfg.positions):
        raise ValueError("var.scenario_grid_y must reach the longest position tenor")
    ids = [p.id for p in cfg.positions]
    if len(ids) != len(set(ids)):
        raise ValueError("portfolio position ids must be unique")
    for p in cfg.positions:
        if p.kind == "swap" and p.direction not in ("pay_fixed", "receive_fixed"):
            raise ValueError(f"{p.id}: swap direction must be pay_fixed or receive_fixed")
        if p.kind not in ("bond", "swap"):
            raise ValueError(f"{p.id}: kind must be bond or swap")
