"""Deterministic synthetic enterprise data generator.

Simulates about four years of operations, ending at a configurable reference date, for a fictional multinational omnichannel retailer
("Northwind-style" scale, but all names fictional). The simulation is causal rather than
purely random: marketing spend drives customer acquisition with diminishing returns,
customers have latent engagement and lifetimes (so churn is a real, observable process),
seasonality is category-specific, deliveries depend on geography, and inventory is
replenished with supplier lead times.

A handful of business events are deliberately injected (see ``SCENARIO_EVENT_TEMPLATES``) so that
anomaly detection and root-cause analysis can be validated against a known truth. A
small, counted number of data-quality defects is injected into the raw extracts so the
cleaning and validation layer has real work to do.

Everything is driven by a single seed: the same seed and scale produce identical files.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from data_pipeline.generation import reference as ref

log = logging.getLogger(__name__)

# Event windows are month-day templates. They are placed in the last complete event year of
# the history (see ``event_year``), so the injected ground truth moves with the reference date.
SCENARIO_EVENT_TEMPLATES = [
    {
        "id": "EU_ELECTRONICS_DISRUPTION",
        "type": "demand_shock",
        "start": "03-10",
        "end": "04-13",
        "description": "Simulated distribution disruption: ~70% of Electronics order lines from Europe are lost.",
    },
    {
        "id": "HEADPHONES_DEFECT_RETURNS",
        "type": "returns_spike",
        "start": "06-10",
        "end": "08-20",
        "description": "Simulated manufacturing defect: return probability of one headphone SKU rises to ~32% (reason 'Defective').",
    },
    {
        "id": "SITE_OUTAGE",
        "type": "volume_drop",
        "start": "09-16",
        "end": "09-16",
        "description": "Simulated platform outage: order volume falls to ~30% of normal for one day.",
    },
    {
        "id": "NA_PAID_SOCIAL_EFFICIENCY_DROP",
        "type": "marketing_efficiency",
        "start": "07-01",
        "end": "09-30",
        "description": "Simulated ad-platform change: Paid Social acquisition efficiency in North America halves (spend unchanged).",
    },
    {
        "id": "APAC_CARRIER_DELAYS",
        "type": "fulfilment_delay",
        "start": "11-03",
        "end": "11-23",
        "description": "Simulated carrier disruption: Asia Pacific transit times increase by ~4 days.",
    },
    {
        "id": "SUPPLIER_LEAD_TIME_SHOCK",
        "type": "supply",
        "start": "03-01",
        "end": "05-31",
        "description": "Simulated supplier delay: lead time of supplier SUP001 doubles. Its on-hand stock is drawn down by roughly half with minor back-orders from May (the concurrent Europe demand drop limits stock-outs).",
    },
]


@dataclass
class GeneratorConfig:
    seed: int = 42
    scale: float = 1.0
    # Defaults reproduce the pinned reference timeline; the pipeline passes DATA_END_DATE
    # (or today's date) through ``GeneratorConfig.for_reference_date``.
    start_date: date = date(2023, 1, 1)
    end_date: date = date(2026, 12, 14)
    legacy_customers: int = 5000
    base_order_rate: float = 1 / 75
    inject_quality_issues: bool = True
    holidays_csv: Path | None = None

    @classmethod
    def for_reference_date(cls, end_date: date, history_years: int = 4, **kwargs) -> GeneratorConfig:
        """History of ``history_years`` calendar years ending at ``end_date`` (the last one partial)."""
        return cls(start_date=date(end_date.year - history_years + 1, 1, 1), end_date=end_date, **kwargs)

    @property
    def event_year(self) -> int:
        """Year that holds the injected events: the end year once it reaches December, else the year before."""
        return self.end_date.year if self.end_date >= date(self.end_date.year, 12, 1) else self.end_date.year - 1


def scenario_events(event_year: int) -> list[dict]:
    """Concrete, dated scenario events for one event year."""
    return [{**e, "start": f"{event_year}-{e['start']}", "end": f"{event_year}-{e['end']}"}
            for e in SCENARIO_EVENT_TEMPLATES]


@dataclass
class GenerationResult:
    tables: dict[str, pd.DataFrame]
    manifest: dict = field(default_factory=dict)


def _categorical(rng: np.random.Generator, probs: np.ndarray) -> np.ndarray:
    """Sample one category index per row from a row-wise probability matrix."""
    probs = probs / probs.sum(axis=1, keepdims=True)
    u = rng.random(probs.shape[0])[:, None]
    return np.minimum((np.cumsum(probs, axis=1) < u).sum(axis=1), probs.shape[1] - 1)


class SyntheticEnterpriseGenerator:
    def __init__(self, config: GeneratorConfig | None = None):
        self.cfg = config or GeneratorConfig()
        self.rng = np.random.default_rng(self.cfg.seed)
        self.days = pd.date_range(self.cfg.start_date, self.cfg.end_date, freq="D")
        self.n_days = len(self.days)
        self.geo = pd.DataFrame(
            ref.GEOGRAPHY,
            columns=["country_code", "country_name", "region", "weight", "promised_days", "transit_mean"],
        )
        self.geo["weight"] = self.geo["weight"] / self.geo["weight"].sum()
        self.region_weight = self.geo.groupby("region")["weight"].sum().reindex(ref.REGIONS).to_numpy()
        self.injected: dict[str, int] = {}
        self.events = scenario_events(self.cfg.event_year)

    # ------------------------------------------------------------------ helpers
    def _day_index(self, iso: str) -> int:
        return int((pd.Timestamp(iso) - self.days[0]).days)

    def _event(self, event_id: str) -> dict:
        return next(e for e in self.events if e["id"] == event_id)

    def _in_window(self, day_idx: np.ndarray, event_id: str) -> np.ndarray:
        ev = self._event(event_id)
        return (day_idx >= self._day_index(ev["start"])) & (day_idx <= self._day_index(ev["end"]))

    def _seasonality(self) -> np.ndarray:
        """Overall daily demand multiplier (weekly, monthly, retail peaks, holidays)."""
        months = self.days.month.to_numpy()
        shares = np.array([v[0] for v in ref.CATEGORIES.values()])
        monthly = np.array([v[4] for v in ref.CATEGORIES.values()])  # cats x 12
        month_factor = (shares[:, None] * monthly).sum(axis=0) / shares.sum()
        season = month_factor[months - 1]
        weekday = np.array([1.0, 0.97, 0.98, 1.0, 1.05, 1.12, 1.08])[self.days.dayofweek.to_numpy()]
        season = season * weekday
        for year in sorted(set(self.days.year)):
            nov = pd.date_range(f"{year}-11-01", f"{year}-11-30")
            black_friday = nov[(nov.dayofweek == 4)][3]
            for offset, mult in [(0, 2.3), (1, 1.6), (2, 1.5), (3, 1.9), (-1, 0.9), (4, 1.3), (5, 1.2)]:
                d = black_friday + pd.Timedelta(days=offset)
                if d in self.days:
                    season[self.days.get_loc(d)] *= mult
            for md, mult in [("12-24", 0.65), ("12-25", 0.45), ("12-26", 0.8), ("01-01", 0.5)]:
                d = pd.Timestamp(f"{year}-{md}")
                if d in self.days:
                    season[self.days.get_loc(d)] *= mult
        return season

    # ------------------------------------------------------------------ dimensions
    def _suppliers(self) -> pd.DataFrame:
        rows = []
        for i, (name, country, lead_weeks) in enumerate(ref.SUPPLIER_NAMES):
            rows.append(
                {
                    "supplier_id": f"SUP{i + 1:03d}",
                    "supplier_name": name,
                    "supplier_country_code": country,
                    "standard_lead_time_days": lead_weeks * 7,
                    "reliability_score": round(float(self.rng.uniform(0.82, 0.99)), 3),
                }
            )
        return pd.DataFrame(rows)

    def _products(self, suppliers: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        rows, history = [], []
        pid = 0
        years = sorted(set(self.days.year))
        for cat, (_share, (pmin, pmax), margin, ret_rate, _season) in ref.CATEGORIES.items():
            for noun in ref.PRODUCT_NOUNS[cat]:
                variants = 1 if self.rng.random() < 0.6 else 2
                for v in range(variants):
                    pid += 1
                    brand = ref.BRANDS[int(self.rng.integers(len(ref.BRANDS)))]
                    name = f"{brand} {noun}" + (" Pro" if v == 1 else "")
                    base_price = float(np.exp(self.rng.uniform(np.log(pmin), np.log(pmax))))
                    if v == 1:
                        base_price *= 1.35
                    prod_margin = float(np.clip(margin + self.rng.normal(0, 0.05), 0.08, 0.8))
                    supplier_idx = int(self.rng.choice(ref.CATEGORY_SUPPLIERS[cat]))
                    launched = self.rng.random() < 0.75
                    launch = (
                        pd.Timestamp("2019-01-01") + pd.Timedelta(days=int(self.rng.integers(0, 1000)))
                        if launched
                        else self.days[int(self.rng.integers(30, self.n_days - 120))]
                    )
                    rows.append(
                        {
                            "product_id": f"P{pid:04d}",
                            "sku": f"{cat[:3].upper()}-{pid:04d}-{'PR' if v else 'ST'}",
                            "product_name": name,
                            "category": cat,
                            "brand": brand,
                            "supplier_id": suppliers.iloc[supplier_idx]["supplier_id"],
                            "launch_date": launch.date().isoformat(),
                            "base_return_rate": ret_rate,
                            "_margin": prod_margin,
                            "_popularity": float(self.rng.pareto(1.6) + 0.2),
                        }
                    )
                    price, cost = base_price, base_price * (1 - prod_margin)
                    for i, year in enumerate(years):
                        if i > 0:
                            price *= float(self.rng.normal(1.03, 0.015))
                            cost *= float(self.rng.normal(1.035, 0.02))
                        history.append(
                            {
                                "product_id": f"P{pid:04d}",
                                "effective_from": f"{year}-01-01",
                                "effective_to": f"{year}-12-31" if year != years[-1] else "",
                                "list_price": round(np.floor(price) + 0.99, 2),
                                "unit_cost": round(cost, 2),
                            }
                        )
        products = pd.DataFrame(rows)
        return products, pd.DataFrame(history)

    # ------------------------------------------------------------------ marketing
    def _campaigns_and_spend(self) -> tuple[pd.DataFrame, pd.DataFrame, np.ndarray]:
        """Returns campaigns, daily campaign spend and a spend cube [day, region, channel]."""
        channels = list(ref.MARKETING_CHANNELS)
        years = sorted(set(self.days.year))
        campaigns, spend_rows = [], []
        cube = np.zeros((self.n_days, len(ref.REGIONS), len(channels)))
        q4_boost = np.where(self.days.month.to_numpy() >= 11, 1.3, 1.0)
        cid = 0
        for yi, year in enumerate(years):
            year_mask = self.days.year.to_numpy() == year
            day_idx = np.flatnonzero(year_mask)
            for ci, ch in enumerate(channels):
                daily_total = ref.MARKETING_CHANNELS[ch][2] * (1.12**yi)
                for ri, region in enumerate(ref.REGIONS):
                    cid += 1
                    base = daily_total * self.region_weight[ri] * 4
                    spend = base * q4_boost[day_idx] * self.rng.lognormal(0, 0.18, len(day_idx))
                    campaigns.append(
                        {
                            "campaign_id": f"CMP{cid:04d}",
                            "campaign_name": f"Always-on {ch} {region} {year}",
                            "marketing_channel": ch,
                            "target_region": region,
                            "objective": "Acquisition" if ch != "Email" else "Retention",
                            "start_date": self.days[day_idx[0]].date().isoformat(),
                            "end_date": self.days[day_idx[-1]].date().isoformat(),
                            "planned_budget": round(float(base * len(day_idx)), 2),
                            "campaign_type": "Always-on",
                        }
                    )
                    cube[day_idx, ri, ci] += spend
                    spend_rows.append((f"CMP{cid:04d}", day_idx, spend, ch))
            # bursts: seasonal and promotional campaigns
            bursts = [("Spring Sale", 3, 1), ("Summer Outdoor Push", 6, 10), ("Back to School", 8, 5),
                      ("Black Friday", 11, 15), ("Holiday Gifting", 12, 1)]
            for label, month, start_day in bursts:
                n_ch = 2 if label in ("Black Friday", "Holiday Gifting") else 1
                for ch in self.rng.choice(["Paid Search", "Paid Social", "Display", "Affiliate"], n_ch, replace=False):
                    ci = channels.index(ch)
                    region_choice = self.rng.random()
                    target = "Global" if region_choice < 0.5 else ref.REGIONS[int(self.rng.integers(4))]
                    start = pd.Timestamp(year=year, month=month, day=start_day)
                    length = int(self.rng.integers(14, 36))
                    idx = np.flatnonzero((self.days >= start) & (self.days < start + pd.Timedelta(days=length)))
                    if len(idx) == 0:
                        continue
                    cid += 1
                    daily = ref.MARKETING_CHANNELS[ch][2] * (1.12**yi) * float(self.rng.uniform(1.2, 2.4))
                    spend = daily * self.rng.lognormal(0, 0.15, len(idx))
                    regions = range(4) if target == "Global" else [ref.REGIONS.index(target)]
                    for ri in regions:
                        share = self.region_weight[ri] / sum(self.region_weight[r] for r in regions)
                        cube[idx, ri, ci] += spend * share
                    campaigns.append(
                        {
                            "campaign_id": f"CMP{cid:04d}",
                            "campaign_name": f"{label} {year} - {ch} - {target}",
                            "marketing_channel": ch,
                            "target_region": target,
                            "objective": "Acquisition",
                            "start_date": self.days[idx[0]].date().isoformat(),
                            "end_date": self.days[idx[-1]].date().isoformat(),
                            "planned_budget": round(float(daily * len(idx)), 2),
                            "campaign_type": "Seasonal burst",
                        }
                    )
                    spend_rows.append((f"CMP{cid:04d}", idx, spend, ch))
        frames = []
        for campaign_id, idx, spend, ch in spend_rows:
            cpm = {"Paid Search": 9.0, "Paid Social": 6.5, "Email": 0.8, "Display": 3.2, "Affiliate": 5.0}[ch]
            ctr = {"Paid Search": 0.035, "Paid Social": 0.012, "Email": 0.025, "Display": 0.004, "Affiliate": 0.015}[ch]
            impressions = np.round(spend / cpm * 1000 * self.rng.lognormal(0, 0.1, len(idx)))
            clicks = self.rng.binomial(impressions.astype(np.int64), ctr)
            frames.append(
                pd.DataFrame(
                    {
                        "campaign_id": campaign_id,
                        "spend_date": self.days[idx].strftime("%Y-%m-%d"),
                        "spend_usd": np.round(spend, 2),
                        "impressions": impressions.astype(np.int64),
                        "clicks": clicks,
                    }
                )
            )
        return pd.DataFrame(campaigns), pd.concat(frames, ignore_index=True), cube

    # ------------------------------------------------------------------ customers
    def _customers(self, campaigns: pd.DataFrame, cube: np.ndarray) -> pd.DataFrame:
        rng = self.rng
        channels = list(ref.MARKETING_CHANNELS)
        season = self._seasonality()
        years_since = (self.days - self.days[0]).days.to_numpy() / 365.25
        signup_day, signup_region, signup_channel = [], [], []
        # organic
        organic_names = list(ref.ORGANIC_CHANNELS)
        for oi, oname in enumerate(organic_names):
            base = [2.4, 1.4, 1.1][oi] * self.cfg.scale
            lam = base * (1.10**years_since)[:, None] * season[:, None] * self.region_weight[None, :]
            counts = rng.poisson(lam)
            d, r = np.nonzero(counts)
            reps = counts[d, r]
            signup_day.append(np.repeat(d, reps))
            signup_region.append(np.repeat(r, reps))
            signup_channel.append(np.full(reps.sum(), oname, dtype=object))
        # paid: diminishing returns on spend
        social_drop = self._in_window(np.arange(self.n_days), "NA_PAID_SOCIAL_EFFICIENCY_DROP")
        for ci, ch in enumerate(channels):
            eff = ref.MARKETING_CHANNELS[ch][0]
            lam = eff * np.power(cube[:, :, ci], 0.7) * self.cfg.scale
            if ch == "Paid Social":
                lam[social_drop, 0] *= 0.5
            counts = rng.poisson(lam)
            d, r = np.nonzero(counts)
            reps = counts[d, r]
            signup_day.append(np.repeat(d, reps))
            signup_region.append(np.repeat(r, reps))
            signup_channel.append(np.full(reps.sum(), ch, dtype=object))
        sd = np.concatenate(signup_day)
        sr = np.concatenate(signup_region)
        sc = np.concatenate(signup_channel)
        order = np.lexsort((sr, sd))
        sd, sr, sc = sd[order], sr[order], sc[order]
        n_legacy = int(self.cfg.legacy_customers * self.cfg.scale)
        legacy_day = -rng.integers(1, 3 * 365, n_legacy)
        legacy_region = _categorical(rng, np.tile(self.region_weight, (n_legacy, 1)))
        legacy_channel = rng.choice(organic_names + channels, n_legacy)

        day = np.concatenate([legacy_day, sd])
        region = np.concatenate([legacy_region, sr])
        acq = np.concatenate([legacy_channel, sc]).astype(object)
        n = len(day)
        # country within region
        country = np.empty(n, dtype=object)
        for ri, rname in enumerate(ref.REGIONS):
            mask = region == ri
            sub = self.geo[self.geo.region == rname]
            country[mask] = rng.choice(sub.country_code.to_numpy(), mask.sum(), p=(sub.weight / sub.weight.sum()).to_numpy())
        seg_names = list(ref.SEGMENTS)
        segment = np.array(seg_names, dtype=object)[
            _categorical(rng, np.tile([ref.SEGMENTS[s][0] for s in seg_names], (n, 1)))
        ]
        engagement = rng.lognormal(0, 0.55, n)
        life_factor = np.array([ref.SEGMENTS[s][3] for s in segment]) * np.array(
            [ref.MARKETING_CHANNELS[c][1] if c in ref.MARKETING_CHANNELS else ref.ORGANIC_CHANNELS[c] for c in acq]
        )
        lifetime = rng.exponential(560 * life_factor * np.sqrt(engagement))
        # campaign attribution for paid acquisitions: the campaign with the largest share that day
        camp = campaigns.assign(
            s=pd.to_datetime(campaigns.start_date), e=pd.to_datetime(campaigns.end_date)
        )
        campaign_id = np.full(n, "", dtype=object)
        paid_idx = np.flatnonzero(np.isin(acq, channels) & (day >= 0))
        for i in paid_idx:
            dts = self.days[day[i]]
            cands = camp[
                (camp.marketing_channel == acq[i])
                & (camp.s <= dts)
                & (camp.e >= dts)
                & ((camp.target_region == ref.REGIONS[region[i]]) | (camp.target_region == "Global"))
            ]
            if len(cands):
                weights = np.where(cands.campaign_type == "Seasonal burst", 1.5, 1.0)
                campaign_id[i] = cands.campaign_id.to_numpy()[rng.choice(len(cands), p=weights / weights.sum())]
        signup_dates = self.days[0] + pd.to_timedelta(day, unit="D")
        customers = pd.DataFrame(
            {
                "customer_id": [f"C{i + 1:06d}" for i in range(n)],
                "signup_date": signup_dates.strftime("%Y-%m-%d"),
                "country_code": country,
                "segment": segment,
                "acquisition_channel": acq,
                "acquisition_campaign_id": campaign_id,
                "email_opt_in": rng.random(n) < 0.62,
                "_day": day,
                "_region": region,
                "_engagement": engagement,
                "_churn_day": day + lifetime.astype(int) + (np.where(day < 0, rng.integers(60, 700, n), 0)),
            }
        )
        return customers

    # ------------------------------------------------------------------ orders
    def _orders(self, customers: pd.DataFrame) -> pd.DataFrame:
        rng = self.rng
        season = self._seasonality()
        cday = customers._day.to_numpy()
        churn = customers._churn_day.to_numpy()
        seg = customers.segment.to_numpy()
        seg_rate = np.array([ref.SEGMENTS[s][1] for s in seg])
        rate = self.cfg.base_order_rate * seg_rate * customers._engagement.to_numpy()
        never = rng.random(len(cday)) < 0.10
        first_day = np.where(cday >= 0, cday + rng.geometric(0.35, len(cday)) - 1, -1)
        first_day = np.where(never & (cday >= 0), 10**9, first_day)
        churn = np.maximum(churn, np.where(first_day < 10**9, first_day + 1, churn))
        country = customers.country_code.to_numpy()
        holidays = set()
        if self.cfg.holidays_csv and Path(self.cfg.holidays_csv).exists():
            hol = pd.read_csv(self.cfg.holidays_csv, dtype=str)
            hol = hol[hol.is_global.str.lower() == "true"]
            holidays = set(zip(hol.holiday_date, hol.country_code, strict=False))
        outage = self._day_index(self._event("SITE_OUTAGE")["start"])
        order_day, order_cust = [], []
        for d in range(self.n_days):
            active = (cday <= d) & (churn > d) & (first_day < d)
            # engagement decays during the final 120 days before churn (gives churn a behavioural signal)
            remaining = churn - d
            decay = np.clip(0.35 + 0.65 * remaining / 120.0, 0.35, 1.0)
            p = np.where(active, rate * decay * season[d], 0.0)
            if d == outage:
                p *= 0.3
            buyers = np.flatnonzero(rng.random(len(p)) < np.minimum(p, 0.6))
            firsts = np.flatnonzero(first_day == d)
            buyers = np.union1d(buyers, firsts)
            if holidays:
                ds = self.days[d].strftime("%Y-%m-%d")
                keep = np.array([(ds, country[b]) not in holidays or rng.random() < 0.8 for b in buyers], dtype=bool)
                buyers = buyers[keep] if len(buyers) else buyers
            order_day.append(np.full(len(buyers), d))
            order_cust.append(buyers)
        od = np.concatenate(order_day)
        oc = np.concatenate(order_cust)
        n = len(od)
        log.info("Simulated %d orders", n)
        seconds = (rng.beta(5, 3, n) * 86399).astype(int)
        ts = self.days[0] + pd.to_timedelta(od, unit="D") + pd.to_timedelta(seconds, unit="s")
        years_since = od / 365.25
        seg_o = seg[oc]
        # sales channel probabilities: mobile app share grows over time
        base = {
            "Consumer": [0.47, 0.22, 0.23, 0.08],
            "Small Business": [0.60, 0.10, 0.20, 0.10],
            "Corporate": [0.78, 0.04, 0.08, 0.10],
        }
        probs = np.array([base[s] for s in seg_o], dtype=float)
        shift = np.minimum(0.05 * years_since, 0.2) * probs[:, 0]
        probs[:, 0] -= shift
        probs[:, 1] += shift
        channel = np.array([c[0] for c in ref.SALES_CHANNELS])[_categorical(rng, probs)]
        bf_week = np.zeros(n, dtype=bool)
        for year in sorted(set(self.days.year)):
            nov = pd.date_range(f"{year}-11-01", f"{year}-11-30")
            bf = nov[nov.dayofweek == 4][3]
            bf_week |= (ts >= bf - pd.Timedelta(days=1)) & (ts < bf + pd.Timedelta(days=6))
        disc_prob = np.where(bf_week, 0.8, 0.22)
        has_disc = rng.random(n) < disc_prob
        disc = np.where(has_disc, rng.choice([5, 10, 15, 20, 25], n, p=[0.3, 0.3, 0.2, 0.12, 0.08]), 0)
        orders = pd.DataFrame(
            {
                "order_id": [f"O{i + 1:07d}" for i in range(n)],
                "customer_id": customers.customer_id.to_numpy()[oc],
                "order_ts": ts,
                "channel_code": channel,
                "discount_pct": disc,
                "_day": od,
                "_cust": oc,
            }
        )
        return orders

    def _order_items(self, orders: pd.DataFrame, customers: pd.DataFrame, products: pd.DataFrame,
                     price_hist: pd.DataFrame) -> pd.DataFrame:
        rng = self.rng
        seg = customers.segment.to_numpy()[orders._cust.to_numpy()]
        basket = np.array([ref.SEGMENTS[s][2] for s in seg])
        n_items = np.minimum(1 + rng.poisson(0.55 * np.sqrt(basket)), 6)
        oi = np.repeat(np.arange(len(orders)), n_items)
        day = orders._day.to_numpy()[oi]
        month = self.days[day].month.to_numpy()
        region = customers._region.to_numpy()[orders._cust.to_numpy()][oi]
        cats = list(ref.CATEGORIES)
        share = np.array([ref.CATEGORIES[c][0] for c in cats])
        monthly = np.array([ref.CATEGORIES[c][4] for c in cats]).T  # 12 x cats
        region_pref = np.ones((4, len(cats)))
        region_pref[2, cats.index("Electronics")] = 1.25
        region_pref[3, cats.index("Apparel")] = 1.2
        region_pref[1, cats.index("Books & Media")] = 1.15
        region_pref[0, cats.index("Sports & Outdoors")] = 1.15
        seg_i = seg[oi]
        b2b = np.isin(seg_i, ["Small Business", "Corporate"])
        probs = share[None, :] * monthly[month - 1] * region_pref[region]
        probs[b2b, cats.index("Office Supplies")] *= 3.0
        cat_idx = _categorical(rng, probs)
        # product choice within category among launched products (Zipf-like popularity)
        product_idx = np.empty(len(oi), dtype=int)
        launch = pd.to_datetime(products.launch_date).to_numpy()
        quarter = (self.days[day].year.to_numpy() - self.cfg.start_date.year) * 4 + (month - 1) // 3
        for c in range(len(cats)):
            cmask_products = np.flatnonzero(products.category.to_numpy() == cats[c])
            for q in np.unique(quarter[cat_idx == c]):
                rows = np.flatnonzero((cat_idx == c) & (quarter == q))
                q_start = pd.Timestamp(self.cfg.start_date) + pd.DateOffset(months=int(q) * 3)
                avail = cmask_products[launch[cmask_products] <= np.datetime64(q_start + pd.DateOffset(months=1))]
                if len(avail) == 0:
                    avail = cmask_products
                w = products._popularity.to_numpy()[avail]
                product_idx[rows] = avail[rng.choice(len(avail), len(rows), p=w / w.sum())]
        qty = 1 + rng.poisson(0.18, len(oi))
        office = cat_idx == cats.index("Office Supplies")
        qty = np.where(b2b & office, 1 + rng.poisson(3.0, len(oi)), qty)
        qty = np.where(seg_i == "Corporate", qty + rng.poisson(0.8, len(oi)), qty)
        qty = np.minimum(qty, 25)
        items = pd.DataFrame(
            {
                "order_id": orders.order_id.to_numpy()[oi],
                "product_id": products.product_id.to_numpy()[product_idx],
                "quantity": qty,
                "_order_idx": oi,
                "_day": day,
                "_region": region,
                "_category": np.array(cats)[cat_idx],
            }
        )
        # scenario: Europe electronics disruption -> most of those lines never happen
        eu = (items._region == ref.REGIONS.index("Europe")) & (items._category == "Electronics")
        window = self._in_window(items._day.to_numpy(), "EU_ELECTRONICS_DISRUPTION")
        drop = eu.to_numpy() & window & (rng.random(len(items)) < 0.7)
        items = items[~drop].copy()
        # same product twice in one order -> merge lines
        items = (
            items.groupby(["order_id", "product_id"], as_index=False, sort=False)
            .agg({"quantity": "sum", "_order_idx": "first", "_day": "first", "_region": "first", "_category": "first"})
        )
        # prices from yearly price history
        year = self.days[items._day.to_numpy()].year.astype(str)
        ph = price_hist.assign(year=price_hist.effective_from.str[:4])
        items["_year"] = np.asarray(year)
        items = items.merge(ph[["product_id", "year", "list_price", "unit_cost"]], left_on=["product_id", "_year"],
                            right_on=["product_id", "year"], how="left").drop(columns=["year", "_year"])
        disc = orders.discount_pct.to_numpy()[items._order_idx.to_numpy()]
        items["unit_list_price"] = items.list_price
        items["unit_price"] = np.round(items.list_price * (1 - disc / 100.0), 2)
        items = items.drop(columns=["list_price"])
        items = items.sort_values(["_order_idx", "product_id"]).reset_index(drop=True)
        items.insert(0, "order_item_id", [f"OI{i + 1:08d}" for i in range(len(items))])
        return items

    def _fulfilment(self, orders: pd.DataFrame, items: pd.DataFrame, customers: pd.DataFrame) -> pd.DataFrame:
        rng = self.rng
        orders = orders[orders.order_id.isin(set(items.order_id))].copy().reset_index(drop=True)
        n = len(orders)
        end = pd.Timestamp(self.cfg.end_date) + pd.Timedelta(hours=23, minutes=59)
        cust = customers.set_index("customer_id")
        country = cust.country_code.reindex(orders.customer_id).to_numpy()
        geo = self.geo.set_index("country_code")
        transit_mean = geo.transit_mean.reindex(country).to_numpy()
        promised = geo.promised_days.reindex(country).to_numpy()
        region = geo.region.reindex(country).to_numpy()
        status = np.where(rng.random(n) < 0.022, "cancelled", "completed").astype(object)
        ship_lag = rng.poisson(0.9, n)
        transit = np.maximum(1, np.round(rng.normal(transit_mean, 1.3))).astype(int)
        apac = (region == "Asia Pacific") & self._in_window(orders._day.to_numpy(), "APAC_CARRIER_DELAYS")
        transit = transit + np.where(apac, rng.poisson(4, n), 0)
        order_date = orders.order_ts.dt.normalize()
        ship = order_date + pd.to_timedelta(ship_lag, unit="D")
        delivered = ship + pd.to_timedelta(transit, unit="D")
        processing = (status == "completed") & (ship > end)
        shipped = (status == "completed") & ~processing & (delivered > end)
        status[processing] = "processing"
        status[shipped] = "shipped"
        orders["status"] = status
        orders["ship_date"] = ship.dt.strftime("%Y-%m-%d").where(~((status == "cancelled") | processing), "")
        orders["delivered_date"] = delivered.dt.strftime("%Y-%m-%d").where(status == "completed", "")
        orders["promised_delivery_date"] = (order_date + pd.to_timedelta(promised, unit="D")).dt.strftime("%Y-%m-%d")
        totals = items.assign(v=items.unit_price * items.quantity).groupby("order_id").v.sum()
        net = totals.reindex(orders.order_id).to_numpy()
        seg = cust.segment.reindex(orders.customer_id).to_numpy()
        orders["shipping_fee"] = np.where((net >= 75) | (seg == "Corporate"), 0.0, 6.99)
        orders["order_ts"] = orders.order_ts.dt.strftime("%Y-%m-%d %H:%M:%S")
        return orders

    def _payments(self, orders: pd.DataFrame, items: pd.DataFrame, customers: pd.DataFrame) -> pd.DataFrame:
        rng = self.rng
        totals = items.assign(v=items.unit_price * items.quantity).groupby("order_id").v.sum()
        amount = np.round(totals.reindex(orders.order_id).to_numpy() + orders.shipping_fee.to_numpy(), 2)
        cust = customers.set_index("customer_id")
        seg = cust.segment.reindex(orders.customer_id).to_numpy()
        region = cust._region.reindex(orders.customer_id).to_numpy()
        n = len(orders)
        base = np.tile([0.42, 0.18, 0.20, 0.05, 0.12, 0.03], (n, 1))
        base[region == 1, 4] += 0.08  # BNPL more common in Europe
        base[seg == "Corporate"] = [0.35, 0.0, 0.03, 0.62, 0.0, 0.0]
        method = np.array(ref.PAYMENT_METHODS)[_categorical(rng, base)]
        status = np.where(orders.status.to_numpy() == "cancelled", "voided", "captured")
        pay_date = orders.order_ts.str[:10].to_numpy()
        rows = {
            "order_id": orders.order_id.to_numpy(),
            "payment_date": pay_date,
            "payment_method": method,
            "amount_usd": amount,
            "payment_status": status,
        }
        df = pd.DataFrame(rows)
        # split payments: gift card covers part of the order
        split = (rng.random(n) < 0.03) & (amount > 40) & (method != "Gift Card")
        gift = np.round(np.minimum(amount * rng.uniform(0.2, 0.6, n), 100), 2)
        df.loc[split, "amount_usd"] = np.round(amount[split] - gift[split], 2)
        extra = pd.DataFrame({**{k: v[split] for k, v in rows.items()}})
        extra["payment_method"] = "Gift Card"
        extra["amount_usd"] = gift[split]
        # failed first attempts
        failed = rng.random(n) < 0.015
        fails = pd.DataFrame({**{k: v[failed] for k, v in rows.items()}})
        fails["payment_status"] = "failed"
        df = pd.concat([fails, df, extra], ignore_index=True).sort_values(["order_id", "payment_status"], kind="stable")
        df.insert(0, "payment_id", [f"PAY{i + 1:08d}" for i in range(len(df))])
        return df.reset_index(drop=True)

    def _returns(self, orders: pd.DataFrame, items: pd.DataFrame, products: pd.DataFrame,
                 customers: pd.DataFrame) -> pd.DataFrame:
        rng = self.rng
        o = orders.set_index("order_id")
        it = items[items.order_id.isin(o.index[o.status == "completed"])].copy()
        delivered = pd.to_datetime(o.delivered_date.reindex(it.order_id).to_numpy())
        disc = o.discount_pct.reindex(it.order_id).to_numpy() / 100
        seg = customers.set_index("customer_id").segment.reindex(o.customer_id.reindex(it.order_id)).to_numpy()
        prod = products.set_index("product_id")
        base_rate = prod.base_return_rate.reindex(it.product_id).to_numpy()
        p = base_rate * (1 + 1.5 * disc) * np.where(seg == "Corporate", 0.5, 1.0)
        headphones = products[products.product_name.str.contains("Noise-Cancelling Headphones")].product_id.iloc[0]
        defect = (it.product_id.to_numpy() == headphones) & self._in_window(it._day.to_numpy(), "HEADPHONES_DEFECT_RETURNS")
        p = np.where(defect, 0.32, p)
        is_ret = rng.random(len(it)) < p
        r = it[is_ret].copy()
        defect_r = defect[is_ret]
        cat = r._category.to_numpy()
        reasons = np.array(ref.RETURN_REASONS)
        probs = np.tile([0.15, 0.12, 0.05, 0.2, 0.38, 0.10], (len(r), 1))
        probs[cat == "Apparel"] = [0.05, 0.05, 0.55, 0.12, 0.2, 0.03]
        reason = reasons[_categorical(rng, probs)]
        reason[defect_r] = "Defective"
        ret_date = pd.to_datetime(delivered[is_ret]) + pd.to_timedelta(rng.integers(2, 29, len(r)), unit="D")
        qty = np.where(r.quantity > 1, rng.integers(1, r.quantity + 1), 1)
        out = pd.DataFrame(
            {
                "order_item_id": r.order_item_id.to_numpy(),
                "order_id": r.order_id.to_numpy(),
                "product_id": r.product_id.to_numpy(),
                "return_date": ret_date.strftime("%Y-%m-%d"),
                "quantity_returned": qty,
                "refund_amount_usd": np.round(qty * r.unit_price.to_numpy(), 2),
                "return_reason": reason,
                "restocked": ~np.isin(reason, ["Defective", "Damaged in Transit"]),
            }
        )
        out = out[pd.to_datetime(out.return_date) <= pd.Timestamp(self.cfg.end_date)]
        out = out.sort_values(["return_date", "order_item_id"]).reset_index(drop=True)
        out.insert(0, "return_id", [f"RET{i + 1:07d}" for i in range(len(out))])
        return out

    def _inventory(self, items: pd.DataFrame, orders: pd.DataFrame, products: pd.DataFrame,
                   suppliers: pd.DataFrame) -> pd.DataFrame:
        rng = self.rng
        valid = items[items.order_id.isin(orders.order_id[orders.status != "cancelled"])]
        week_start = (self.days[valid._day.to_numpy()] - pd.to_timedelta(self.days[valid._day.to_numpy()].dayofweek, unit="D"))
        weeks = pd.date_range(self.days[0] - pd.Timedelta(days=self.days[0].dayofweek), self.days[-1], freq="7D")
        demand = (
            valid.assign(week=week_start).groupby(["product_id", "week"]).quantity.sum()
            .unstack(fill_value=0).reindex(columns=weeks, fill_value=0)
            .reindex(products.product_id, fill_value=0)
        )
        lead = suppliers.set_index("supplier_id").standard_lead_time_days
        shock = self._event("SUPPLIER_LEAD_TIME_SHOCK")
        shock_start, shock_end = pd.Timestamp(shock["start"]), pd.Timestamp(shock["end"])
        rows = []
        for pid, sup in zip(products.product_id, products.supplier_id, strict=True):
            d = demand.loc[pid].to_numpy()
            avg0 = max(d[:8].mean(), 1.0)
            on_hand = float(np.ceil(avg0 * 8))
            pipeline: list[tuple[int, float]] = []
            for w, wk in enumerate(weeks):
                trailing = max(d[max(0, w - 8):w].mean() if w else avg0, 0.5)
                lt_weeks = int(np.ceil(lead[sup] / 7))
                if sup == "SUP001" and shock_start <= wk <= shock_end:
                    lt_weeks *= 2
                received = sum(q for (arr, q) in pipeline if arr == w)
                pipeline = [(a, q) for (a, q) in pipeline if a != w]
                opening = on_hand
                available = opening + received
                sold = float(d[w])
                backorder = max(0.0, sold - available)
                closing = max(0.0, available - sold)
                reorder_point = np.ceil(trailing * (lt_weeks + 2))
                on_order = sum(q for _, q in pipeline)
                if closing + on_order < reorder_point:
                    qty = float(np.ceil(max(trailing * 8, 10) * rng.uniform(0.9, 1.1)))
                    delay = lt_weeks + (1 if rng.random() > 0.9 else 0)
                    pipeline.append((w + max(delay, 1), qty))
                    on_order += qty
                on_hand = closing
                rows.append(
                    (
                        (wk + pd.Timedelta(days=6)).strftime("%Y-%m-%d"),
                        pid,
                        int(opening),
                        int(received),
                        int(sold),
                        int(backorder),
                        int(closing),
                        int(reorder_point),
                        int(on_order),
                    )
                )
        inv = pd.DataFrame(
            rows,
            columns=["snapshot_date", "product_id", "opening_units", "units_received", "units_demanded",
                     "units_backordered", "closing_units", "reorder_point", "units_on_order"],
        )
        return inv[pd.to_datetime(inv.snapshot_date) <= pd.Timestamp(self.cfg.end_date) + pd.Timedelta(days=6)]

    # ------------------------------------------------------------------ quality defects
    def _inject_quality_issues(self, t: dict[str, pd.DataFrame]) -> None:
        rng = self.rng
        cust = t["customers"]
        n = len(cust)
        idx = rng.choice(n, int(n * 0.02), replace=False)
        variants = [str.upper, str.lower, lambda s: f"  {s} "]
        names = cust.country_name.to_numpy().astype(object)
        for i in idx:
            names[i] = variants[int(rng.integers(3))](names[i])
        cust["country_name"] = names
        self.injected["customers_country_name_variants"] = len(idx)
        miss = rng.choice(n, int(n * 0.006), replace=False)
        cust.loc[cust.index[miss], "segment"] = ""
        self.injected["customers_missing_segment"] = len(miss)

        orders = t["orders"]
        bad = rng.choice(len(orders), max(1, int(len(orders) * 0.0003)), replace=False)
        orders.loc[orders.index[bad], "order_ts"] = "2024-02-30 10:00:00"
        self.injected["orders_invalid_timestamp"] = len(bad)
        bad_orders = set(orders.order_id.iloc[bad])
        self.injected["order_items_orphaned_by_invalid_orders"] = int(t["order_items"].order_id.isin(bad_orders).sum())
        self.injected["payments_orphaned_by_invalid_orders"] = int(t["payments"].order_id.isin(bad_orders).sum())
        self.injected["returns_orphaned_by_invalid_orders"] = int(t["returns"].order_id.isin(bad_orders).sum())
        dup = rng.choice(len(orders), int(len(orders) * 0.004), replace=False)
        t["orders"] = pd.concat([orders, orders.iloc[dup]], ignore_index=True)
        self.injected["orders_exact_duplicates"] = len(dup)

        items = t["order_items"]
        valid_items = np.flatnonzero(~items.order_id.isin(bad_orders).to_numpy())
        returned = set(t["returns"].order_item_id)
        candidates = np.array([i for i in valid_items if items.order_item_id.iat[i] not in returned])
        pick = rng.choice(candidates, max(2, int(len(items) * 0.0006)), replace=False)
        neg, nul = pick[: len(pick) // 2], pick[len(pick) // 2:]
        items["quantity"] = items.quantity.astype(object)
        items["unit_price"] = items.unit_price.astype(object)
        items.loc[items.index[neg], "quantity"] = -1
        items.loc[items.index[nul], "unit_price"] = ""
        self.injected["order_items_negative_quantity"] = len(neg)
        self.injected["order_items_missing_unit_price"] = len(nul)

        ret = t["returns"]
        o_dates = orders.set_index("order_id").order_ts.str[:10]
        valid_ret = np.flatnonzero(~ret.order_id.isin(bad_orders).to_numpy())
        bad_r = rng.choice(valid_ret, max(1, int(len(ret) * 0.0008)), replace=False)
        before = pd.to_datetime(o_dates.reindex(ret.order_id.iloc[bad_r]).to_numpy()) - pd.Timedelta(days=5)
        ret.loc[ret.index[bad_r], "return_date"] = before.strftime("%Y-%m-%d")
        self.injected["returns_date_before_order"] = len(bad_r)

    # ------------------------------------------------------------------ public API
    def generate(self) -> GenerationResult:
        log.info("Generating synthetic enterprise data (seed=%s, scale=%s)", self.cfg.seed, self.cfg.scale)
        suppliers = self._suppliers()
        products, price_hist = self._products(suppliers)
        campaigns, spend, cube = self._campaigns_and_spend()
        customers = self._customers(campaigns, cube)
        orders = self._orders(customers)
        items = self._order_items(orders, customers, products, price_hist)
        orders = self._fulfilment(orders, items, customers)
        payments = self._payments(orders, items, customers)
        returns = self._returns(orders, items, products, customers)
        inventory = self._inventory(items, orders, products, suppliers)

        geography = self.geo.rename(columns={"promised_days": "standard_delivery_days"})[
            ["country_code", "country_name", "region", "standard_delivery_days"]
        ]
        channels = pd.DataFrame(ref.SALES_CHANNELS, columns=["channel_code", "channel_name", "channel_type", "description"])
        cust_out = customers.merge(geography[["country_code", "country_name"]], on="country_code", how="left")[
            ["customer_id", "signup_date", "country_name", "segment", "acquisition_channel",
             "acquisition_campaign_id", "email_opt_in"]
        ]
        tables = {
            "geography": geography,
            "sales_channels": channels,
            "suppliers": suppliers,
            "products": products.drop(columns=["_margin", "_popularity"]),
            "product_price_history": price_hist,
            "campaigns": campaigns,
            "marketing_spend": spend,
            "customers": cust_out,
            "orders": orders[["order_id", "customer_id", "order_ts", "channel_code", "status", "discount_pct",
                              "shipping_fee", "ship_date", "delivered_date", "promised_delivery_date"]].copy(),
            "order_items": items[["order_item_id", "order_id", "product_id", "quantity", "unit_list_price",
                                  "unit_price", "unit_cost"]].copy(),
            "payments": payments,
            "returns": returns,
            "inventory_snapshots": inventory,
        }
        if self.cfg.inject_quality_issues:
            self._inject_quality_issues(tables)
        manifest = {
            "generator": "SyntheticEnterpriseGenerator",
            "data_classification": "SYNTHETIC - simulated records, not real company data",
            "config": {k: (str(v) if isinstance(v, date | Path) else v) for k, v in asdict(self.cfg).items()},
            "row_counts": {k: len(v) for k, v in tables.items()},
            "scenario_events": self.events,
            "event_year": self.cfg.event_year,
            "injected_quality_issues": self.injected,
        }
        return GenerationResult(tables, manifest)


def write_dataset(result: GenerationResult, out_dir: Path) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, frame in result.tables.items():
        frame.to_csv(out_dir / f"{name}.csv", index=False)
    (out_dir / "generation_manifest.json").write_text(json.dumps(result.manifest, indent=2, default=str))
    return out_dir
