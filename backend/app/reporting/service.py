"""Automated reports (PDF and CSV). Every figure is queried from the warehouse at generation time."""

from __future__ import annotations

import csv
import decimal
import io
import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.analytics.filters import AnalyticsFilters
from app.analytics.kpi_engine import KPI_REGISTRY, compute_kpis
from app.core.config import Settings
from app.services import analytics_service as svc

if TYPE_CHECKING:
    import matplotlib.pyplot as plt


def _pyplot():
    """matplotlib is loaded on the first PDF chart, not at start-up (memory and cold start on small hosts)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as pyplot

    return pyplot

log = logging.getLogger(__name__)

REPORT_TYPES = {
    "executive": "Executive summary",
    "monthly_sales": "Monthly sales report",
    "retention": "Customer retention report",
    "forecast": "Forecast report",
    "data_quality": "Data quality report",
    "anomaly": "Anomaly report",
}
SYNTHETIC_NOTICE = ("Data notice: business records in this report are SYNTHETIC (simulated for demonstration). "
                    "They do not describe a real company.")


@dataclass
class Table:
    title: str
    columns: list[str]
    rows: list[list]
    formats: dict[int, str] = field(default_factory=dict)  # col index -> money|pct|int|num


@dataclass
class Section:
    heading: str
    paragraphs: list[str] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    chart: Callable[[], plt.Figure] | None = None


@dataclass
class ReportContent:
    report_type: str
    title: str
    period_start: date | None
    period_end: date | None
    sections: list[Section]
    primary: Table
    summary: dict


# ------------------------------------------------------------------------------ formatting
def fmt(v, kind: str | None) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, decimal.Decimal):
        v = float(v)
    if isinstance(v, int | float):
        if kind == "money":
            return f"{v:,.0f}"
        if kind == "pct":
            return f"{v:.1%}"
        if kind == "int":
            return f"{v:,.0f}"
        if kind == "num":
            return f"{v:,.2f}"
        return f"{v:,.2f}" if isinstance(v, float) else f"{v:,}"
    return str(v)


def fmt_kpi(value, unit: str) -> str:
    return fmt(value, {"currency": "money", "percent": "pct", "count": "int"}.get(unit, "num"))


def _latin1(s: str) -> str:
    return (s.replace("–", "-").replace("—", "-").replace("’", "'").replace("≤", "<=")
            .replace("≥", ">=").replace("→", "->").encode("latin-1", "replace").decode("latin-1"))


def _line_chart(x, ys: dict[str, list], title: str, ylabel: str = "", bands: tuple | None = None):
    def make():
        fig, ax = _pyplot().subplots(figsize=(8, 3.2), dpi=110)
        if bands:
            ax.fill_between(bands[0], bands[1], bands[2], alpha=0.18, color="#2a6fdb", linewidth=0,
                            label=bands[3] if len(bands) > 3 else None)
        for name, y in ys.items():
            ax.plot(x if not isinstance(y, tuple) else y[0], y if not isinstance(y, tuple) else y[1],
                    label=name, linewidth=1.6)
        ax.set_title(title, fontsize=10, loc="left")
        ax.set_ylabel(ylabel, fontsize=8)
        ax.tick_params(labelsize=7)
        ax.grid(alpha=0.25)
        ax.spines[["top", "right"]].set_visible(False)
        if len(ys) > 1 or bands:
            ax.legend(fontsize=7, frameon=False)
        fig.tight_layout()
        return fig
    return make


def _bar_chart(labels, values, title: str):
    def make():
        fig, ax = _pyplot().subplots(figsize=(8, 3.0), dpi=110)
        colors = ["#2a6fdb" if v >= 0 else "#d9534f" for v in values]
        ax.barh(labels[::-1], values[::-1], color=colors[::-1])
        ax.set_title(title, fontsize=10, loc="left")
        ax.tick_params(labelsize=7)
        ax.grid(axis="x", alpha=0.25)
        ax.spines[["top", "right"]].set_visible(False)
        fig.tight_layout()
        return fig
    return make


# ------------------------------------------------------------------------------ report builders
def _kpi_table(engine: Engine, f: AnalyticsFilters, ids: list[str]) -> tuple[Table, dict]:
    res = compute_kpis(engine, f, ids)
    rows = []
    for k in res["kpis"]:
        cur, prev, yoy = k["value"], k.get("previous_value"), k.get("year_ago_value")
        rows.append([k["name"], fmt_kpi(cur, k["unit"]), fmt_kpi(prev, k["unit"]),
                     fmt(k["change"], "pct") if k["unit"] != "percent" else
                     (f"{k['change'] * 100:+.1f} pts" if k["change"] is not None else "n/a"),
                     fmt_kpi(yoy, k["unit"])])
    return Table("Key performance indicators", ["KPI", "Current", "Previous period", "Change", "Year ago"], rows), res


def build_executive(engine: Engine, f: AnalyticsFilters) -> ReportContent:
    ids = ["net_sales", "gross_margin", "orders", "average_order_value", "active_customers", "new_customers",
           "customer_retention_rate", "return_rate", "on_time_delivery_rate", "marketing_spend",
           "customer_acquisition_cost"]
    kt, res = _kpi_table(engine, f, ids)
    p = res["period"]
    ts = svc.timeseries(engine, AnalyticsFilters(regions=f.regions, categories=f.categories,
                                                 segments=f.segments, channels=f.channels), "net_sales", "month")
    pts = ts["points"][-24:]
    reg = svc.breakdown(engine, f, "region")
    cat = svc.breakdown(engine, f, "category")
    an = svc.anomalies(engine, "high")
    fc = svc.forecast(engine)
    by_id = {k["id"]: k for k in res["kpis"]}
    ns = by_id["net_sales"]
    paras = [f"Period {p['start']} to {p['end']} compared with {res['comparison_period']['start']} to "
             f"{res['comparison_period']['end']}."]
    if ns["value"] is not None and ns["change"] is not None:
        yoy = ns["value"] / ns["year_ago_value"] - 1 if ns["year_ago_value"] else None
        paras.append(f"Net sales were {fmt(ns['value'], 'money')} ({ns['change']:+.1%} vs previous period"
                     + (f", {yoy:+.1%} year over year" if yoy is not None else "") + ").")
    gm = by_id["gross_margin"]
    if gm["value"] is not None:
        paras.append(f"Gross margin was {gm['value']:.1%}; average order value {fmt(by_id['average_order_value']['value'], 'money')}.")
    if reg["rows"]:
        best = max(reg["rows"], key=lambda r: r["change"] if r["change"] is not None else -9)
        worst = min(reg["rows"], key=lambda r: r["change"] if r["change"] is not None else 9)
        if best["change"] is not None:
            paras.append(f"Fastest-growing region: {best['member']} ({best['change']:+.1%}); weakest: "
                         f"{worst['member']} ({worst['change']:+.1%}).")
    sections = [
        Section("Headline", paras, [kt]),
        Section("Net sales trend (monthly, last 24 months)", [
            "The last month may be partial." if ts["partial_last_period"] else ""],
            chart=_line_chart([x["period"] for x in pts], {"Net sales": [float(x["value"]) for x in pts]},
                              "Net sales by month")),
        Section("Regions and categories", [], [
            Table("Regions", ["Region", "Net sales", "Change", "Share", "Gross margin"],
                  [[r["member"], fmt(r["value"], "money"), fmt(r["change"], "pct"), fmt(r["share_of_net_sales"], "pct"),
                    fmt(r["gross_margin"], "pct")] for r in reg["rows"]]),
            Table("Categories", ["Category", "Net sales", "Change", "Share", "Gross margin"],
                  [[r["member"], fmt(r["value"], "money"), fmt(r["change"], "pct"), fmt(r["share_of_net_sales"], "pct"),
                    fmt(r["gross_margin"], "pct")] for r in cat["rows"]]),
        ]),
    ]
    if fc.get("available"):
        tot = sum(x["predicted"] for x in fc["forecast"])
        sections.append(Section("Outlook (prediction)", [
            f"The selected model ({fc['model']}) predicts net sales of {fmt(tot, 'money')} for "
            f"{fc['forecast'][0]['forecast_date']} to {fc['forecast'][-1]['forecast_date']}. "
            f"Backtest MAPE {fc['metrics'].get('mean_mape', 0):.1%}. This is a model prediction, not observed data."]))
    if an.get("available"):
        recent = an["anomalies"][:8]
        sections.append(Section("Notable anomalies (high and critical)", [an["note"]], [Table(
            "Anomalies", ["Metric", "Where", "Period", "Direction", "Severity"],
            [[a["metric"], f"{a['dimension']}={a['dimension_value']}", f"{a['period_start']}..{a['period_end']}",
              a["direction"], a["severity"]] for a in recent])]))
    return ReportContent("executive", REPORT_TYPES["executive"], p["start"], p["end"], sections, kt,
                         {"net_sales": ns["value"], "net_sales_change": ns["change"]})


def build_monthly_sales(engine: Engine, f: AnalyticsFilters) -> ReportContent:
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(text("""SELECT month_start, orders, active_customers, net_sales,
               gross_profit, gross_margin, average_order_value, refunds, new_customers, net_sales_mom_growth,
               net_sales_yoy_growth FROM analytics.mart_monthly_kpis ORDER BY month_start""")).mappings()]
    last = rows[-13:]
    t = Table("Monthly KPIs (last 13 months)",
              ["Month", "Orders", "Customers", "Net sales", "Gross margin", "AOV", "Refunds", "New customers", "MoM", "YoY"],
              [[r["month_start"], r["orders"], r["active_customers"], float(r["net_sales"]), float(r["gross_margin"]),
                float(r["average_order_value"]), float(r["refunds"]), r["new_customers"],
                None if r["net_sales_mom_growth"] is None else float(r["net_sales_mom_growth"]),
                None if r["net_sales_yoy_growth"] is None else float(r["net_sales_yoy_growth"])] for r in last],
              {1: "int", 2: "int", 3: "money", 4: "pct", 5: "money", 6: "money", 7: "int", 8: "pct", 9: "pct"})
    m = last[-1]
    end = m["month_start"]
    with engine.connect() as conn:
        max_d = conn.execute(text("SELECT MAX(order_date) FROM analytics.fact_orders")).scalar()
    month_f = AnalyticsFilters(start_date=end, end_date=max_d)
    cat = svc.breakdown(engine, month_f, "category")
    ch = svc.breakdown(engine, month_f, "channel")
    prod = svc.breakdown(engine, month_f, "product", limit=10)
    sections = [
        Section(f"Month: {end:%B %Y}", [
            f"Net sales {fmt(float(m['net_sales']), 'money')} from {m['orders']:,} orders "
            f"(MoM {fmt(m['net_sales_mom_growth'] and float(m['net_sales_mom_growth']), 'pct')}, "
            f"YoY {fmt(m['net_sales_yoy_growth'] and float(m['net_sales_yoy_growth']), 'pct')}).",
            "Comparisons in the tables below are against the immediately preceding period of equal length."],
            [t]),
        Section("Trend", [], chart=_line_chart([r["month_start"] for r in rows],
                                               {"Net sales": [float(r["net_sales"]) for r in rows],
                                                "Gross profit": [float(r["gross_profit"]) for r in rows]},
                                               "Net sales and gross profit by month")),
        Section("Mix", [], [
            Table("Categories", ["Category", "Net sales", "Change", "Share"],
                  [[r["member"], fmt(r["value"], "money"), fmt(r["change"], "pct"), fmt(r["share_of_net_sales"], "pct")]
                   for r in cat["rows"]]),
            Table("Sales channels", ["Channel", "Net sales", "Change", "Share"],
                  [[r["member"], fmt(r["value"], "money"), fmt(r["change"], "pct"), fmt(r["share_of_net_sales"], "pct")]
                   for r in ch["rows"]]),
            Table("Top products", ["Product", "Net sales", "Change", "Margin"],
                  [[r["member"], fmt(r["value"], "money"), fmt(r["change"], "pct"), fmt(r["gross_margin"], "pct")]
                   for r in prod["rows"]]),
        ]),
    ]
    return ReportContent("monthly_sales", REPORT_TYPES["monthly_sales"], end, max_d, sections, t,
                         {"month": end, "net_sales": float(m["net_sales"])})


def build_retention(engine: Engine, f: AnalyticsFilters) -> ReportContent:
    ids = ["active_customers", "new_customers", "returning_customers", "repeat_purchase_rate",
           "customer_retention_rate", "customer_churn_rate", "revenue_per_customer", "clv_12m"]
    kt, res = _kpi_table(engine, f, ids)
    co = svc.cohort_matrix(engine, 12)
    cells = co["cells"]
    cohorts = sorted({c["cohort_month"] for c in cells})[-12:]
    lookup = {(c["cohort_month"], c["months_since_first_order"]): c for c in cells}
    ct = Table("Cohort retention (share active N months after first purchase)",
               ["Cohort", "Size"] + [f"M{i}" for i in (1, 2, 3, 6, 9, 12)],
               [[c.strftime("%Y-%m"), (lookup.get((c, 0)) or {}).get("cohort_size")] +
                [None if (c, i) not in lookup else float(lookup[(c, i)]["retention_rate"]) for i in (1, 2, 3, 6, 9, 12)]
                for c in cohorts], {1: "int", **{i: "pct" for i in range(2, 8)}})
    ch = svc.churn_overview(engine, "high", 15)
    flows = svc.customer_flows(engine)[-24:]
    sections = [
        Section("Retention KPIs", [f"Period {res['period']['start']} to {res['period']['end']}."], [kt]),
        Section("Customer flows", [], chart=_line_chart(
            [r["month"] for r in flows], {"First-time": [r["first_time"] for r in flows],
                                           "Retained": [r["retained"] for r in flows],
                                           "Reactivated": [r["reactivated"] for r in flows]},
            "Active customers by type, monthly")),
        Section("Cohorts", ["Cohorts whose later months have not elapsed show n/a."], [ct]),
    ]
    if ch.get("available"):
        tiers = {t["risk_tier"]: t for t in ch["risk_tiers"]}
        sections.append(Section("Churn risk (model prediction)", [
            ch["label"] + ".",
            f"Model: {ch['model']} (test ROC-AUC {ch['test_metrics'].get('roc_auc', 0):.3f}). "
            + ", ".join(f"{k}: {v['customers']:,} customers" for k, v in sorted(tiers.items()))],
            [Table("Highest value at risk", ["Customer", "Segment", "Region", "Probability", "Revenue 365d"],
                   [[c["customer_id"], c["segment"], c["region"], fmt(c["churn_probability"], "pct"),
                     fmt(c["revenue_365d"], "money")] for c in ch["customers"]])]))
    return ReportContent("retention", REPORT_TYPES["retention"], res["period"]["start"], res["period"]["end"],
                         sections, ct, {"cohorts": len(cohorts)})


def build_forecast(engine: Engine, f: AnalyticsFilters) -> ReportContent:
    fc = svc.forecast(engine)
    if not fc.get("available"):
        raise ValueError(fc.get("message", "No forecast available"))
    cand = Table("Backtest comparison (3 rolling-origin folds x 90 days)",
                 ["Model", "Selected", "MAPE", "MAE", "RMSE", "Abs. total error", "80% coverage"],
                 [[c["model_name"], "yes" if c["is_selected"] else "", c["metrics"].get("mean_mape"),
                   c["metrics"].get("mean_mae"), c["metrics"].get("mean_rmse"), c["metrics"].get("mean_abs_total_error_pct"),
                   c["metrics"].get("coverage_80")] for c in fc["candidates"]],
                 {2: "pct", 3: "money", 4: "money", 5: "pct", 6: "pct"})
    monthly = Table("Forecast by month (prediction)", ["Month", "Predicted net sales", "Days"],
                    [[m["month"], m["predicted"], m["days"]] for m in fc["forecast_monthly"]], {1: "money", 2: "int"})
    hist = fc["history"][-120:]
    fpts = fc["forecast"]
    sections = [
        Section("Method", [
            f"Selected model: {fc['model']}. {fc['notes'] or ''}",
            "Models are compared on rolling-origin backtests (no random splits). Intervals are empirical.",
            fc["label"] + "."], [cand]),
        Section("Forecast", [], [monthly], chart=_line_chart(
            [h["date"] for h in hist], {"Actual (daily)": [float(h["actual"]) for h in hist],
                                        "Forecast": ([p["forecast_date"] for p in fpts], [p["predicted"] for p in fpts])},
            "Daily net sales: last 120 days and 90-day forecast",
            bands=([p["forecast_date"] for p in fpts], [p["lower_80"] for p in fpts], [p["upper_80"] for p in fpts],
                   "80% interval"))),
    ]
    return ReportContent("forecast", REPORT_TYPES["forecast"], fpts[0]["forecast_date"], fpts[-1]["forecast_date"],
                         sections, monthly, {"model": fc["model"], "total": sum(p["predicted"] for p in fpts)})


def build_data_quality(engine: Engine, f: AnalyticsFilters) -> ReportContent:
    dq = svc.data_quality_summary(engine)
    if not dq["latest_run"]:
        raise ValueError("No data quality results yet")
    res = Table("Check results", ["Check", "Dimension", "Dataset", "Status", "Observed", "Threshold", "Failing rows"],
                [[r["check_name"], r["dimension"], r["dataset"], r["status"], r["observed_value"], r["threshold"],
                  r["failing_rows"]] for r in dq["results"]], {4: "num", 5: "num", 6: "int"})
    ds = Table("Dataset loads", ["Dataset", "Read", "Loaded", "Quarantined", "Duplicates", "Standardised", "Filled"],
               [[d["dataset"], d["rows_read"], d["rows_loaded"], d["rows_quarantined"], d["duplicates_removed"],
                 d["values_standardised"], d["missing_values_filled"]] for d in dq["datasets"]],
               {i: "int" for i in range(1, 7)})
    counts = {s: sum(1 for r in dq["results"] if r["status"] == s) for s in ("pass", "warn", "fail")}
    sections = [
        Section("Summary", [f"Pipeline run {dq['latest_run']['run_id']} ({dq['latest_run']['status']}, "
                            f"{dq['latest_run']['started_at']:%Y-%m-%d %H:%M} UTC): {counts['pass']} passed, "
                            f"{counts['warn']} warnings, {counts['fail']} failed."], [ds]),
        Section("Checks", ["Warnings and failures are listed first."], [res]),
        Section("Quarantine", ["Rows that failed validation are excluded from the warehouse and kept for review."],
                [Table("Quarantined rows by rule", ["Dataset", "Rule", "Reason", "Rows (sampled)"],
                       [[q["dataset"], q["rule"], q["reason"], q["sampled_rows"]] for q in dq["quarantine"]], {3: "int"})]),
    ]
    return ReportContent("data_quality", REPORT_TYPES["data_quality"], None, None, sections, res, counts)


def build_anomaly(engine: Engine, f: AnalyticsFilters) -> ReportContent:
    an = svc.anomalies(engine, "medium")
    if not an.get("available"):
        raise ValueError(an.get("message", "No anomalies available"))
    t = Table("Anomalies (medium and above)",
              ["Metric", "Dimension", "Value", "Start", "End", "Observed", "Expected", "Score", "Severity"],
              [[a["metric"], a["dimension"], a["dimension_value"], a["period_start"], a["period_end"], a["observed"],
                a["expected"], a["score"], a["severity"]] for a in an["anomalies"]], {5: "num", 6: "num", 7: "num"})
    detail = []
    for a in sorted(an["anomalies"], key=lambda x: -abs(x["score"]))[:10]:
        detail.append(f"{a['severity'].upper()} {a['direction']} in {a['metric']} ({a['dimension']}={a['dimension_value']}, "
                      f"{a['period_start']}..{a['period_end']}): observed {fmt(a['observed'], 'num')} vs expected "
                      f"{fmt(a['expected'], 'num')}. Possible explanations (hypotheses): "
                      + ("; ".join(a["possible_explanations"]) or "none found"))
    sections = [Section("Method", [an["note"], "Seasonality (weekday, annual, holidays, Black Friday) is modelled "
                                   "before scoring residuals, so routine peaks are not flagged."]),
                Section("Most significant", detail),
                Section("All", [], [t])]
    return ReportContent("anomaly", REPORT_TYPES["anomaly"], None, None, sections, t,
                         {c["severity"]: c["n"] for c in an["counts"]})


BUILDERS = {"executive": build_executive, "monthly_sales": build_monthly_sales, "retention": build_retention,
            "forecast": build_forecast, "data_quality": build_data_quality, "anomaly": build_anomaly}


# ------------------------------------------------------------------------------ renderers
def _pdf_class():
    """The FPDF subclass, built on first use: fpdf (and the numpy it pulls in) stays out of start-up."""
    global _PDF_CLASS
    if _PDF_CLASS is None:
        from fpdf import FPDF

        class _Pdf(FPDF):
            def __init__(self, title: str):
                super().__init__(orientation="P", unit="mm", format="A4")
                self.report_title = title
                self.set_auto_page_break(True, margin=16)
                self.set_margins(14, 14, 14)

            def multi_cell(self, w, h=None, text="", *args, **kwargs):
                kwargs.setdefault("new_x", "LMARGIN")
                kwargs.setdefault("new_y", "NEXT")
                return super().multi_cell(w, h, text, *args, **kwargs)

            def header(self):
                self.set_font("Helvetica", "B", 9)
                self.set_text_color(90, 90, 90)
                self.cell(0, 6, _latin1(f"Autonomous Enterprise Intelligence Platform | {self.report_title}"), align="L")
                self.ln(8)
                self.set_text_color(0, 0, 0)

            def footer(self):
                self.set_y(-12)
                self.set_font("Helvetica", "", 7)
                self.set_text_color(120, 120, 120)
                self.cell(0, 5, _latin1(f"Synthetic demonstration data | page {self.page_no()}"), align="C")

        _PDF_CLASS = _Pdf
    return _PDF_CLASS


_PDF_CLASS = None


def render_pdf(c: ReportContent) -> bytes:
    pdf = _pdf_class()(c.title)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.multi_cell(0, 9, _latin1(c.title))
    pdf.set_font("Helvetica", "", 9)
    period = f"Period: {c.period_start} to {c.period_end}. " if c.period_start else ""
    pdf.multi_cell(0, 5, _latin1(f"{period}Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC."))
    pdf.set_fill_color(255, 244, 214)
    pdf.set_font("Helvetica", "I", 8)
    pdf.multi_cell(0, 5, _latin1(SYNTHETIC_NOTICE), fill=True)
    pdf.ln(2)
    for s in c.sections:
        pdf.set_font("Helvetica", "B", 12)
        pdf.ln(2)
        pdf.multi_cell(0, 7, _latin1(s.heading))
        pdf.set_font("Helvetica", "", 9)
        for p in s.paragraphs:
            if p:
                pdf.multi_cell(0, 4.8, _latin1(p))
                pdf.ln(1)
        if s.chart:
            fig = s.chart()
            buf = io.BytesIO()
            try:
                fig.savefig(buf, format="png")
            finally:
                _pyplot().close(fig)
            buf.seek(0)
            pdf.image(buf, w=pdf.epw)
        for t in s.tables:
            _pdf_table(pdf, t)
    return bytes(pdf.output())


def _pdf_table(pdf, t: Table) -> None:
    pdf.set_font("Helvetica", "B", 9)
    pdf.ln(1)
    pdf.multi_cell(0, 5, _latin1(t.title))
    if not t.rows:
        pdf.set_font("Helvetica", "I", 8)
        pdf.multi_cell(0, 5, "No rows.")
        return
    pdf.set_font("Helvetica", "", 7)
    with pdf.table(first_row_as_headings=True, line_height=4.2, text_align="LEFT",
                   borders_layout="HORIZONTAL_LINES") as table:
        hdr = table.row()
        for col in t.columns:
            hdr.cell(_latin1(col))
        for r in t.rows[:60]:
            row = table.row()
            for i, v in enumerate(r):
                row.cell(_latin1(fmt(v, t.formats.get(i)) if not isinstance(v, str) else v[:80]))
    if len(t.rows) > 60:
        pdf.set_font("Helvetica", "I", 7)
        pdf.multi_cell(0, 4, f"{len(t.rows) - 60} more rows in the CSV export.")
    pdf.ln(2)


def render_csv(t: Table) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(t.columns)
    for r in t.rows:
        w.writerow(["" if v is None else v for v in r])
    return buf.getvalue().encode("utf-8")


# ------------------------------------------------------------------------------ orchestration
_report_slot = threading.BoundedSemaphore(1)


class ReportCapacityError(RuntimeError):
    pass


def generate_report(engine: Engine, settings: Settings, report_type: str, file_format: str = "pdf",
                    filters: AnalyticsFilters | None = None) -> dict:
    if not _report_slot.acquire(blocking=False):
        raise ReportCapacityError("Another report is being generated. Try again shortly.")
    try:
        return _generate_report(engine, settings, report_type, file_format, filters)
    finally:
        _report_slot.release()


def _generate_report(engine: Engine, settings: Settings, report_type: str, file_format: str = "pdf",
                    filters: AnalyticsFilters | None = None) -> dict:
    if report_type not in BUILDERS:
        raise ValueError(f"Unknown report type '{report_type}'")
    if file_format not in ("pdf", "csv"):
        raise ValueError("file_format must be pdf or csv")
    content = BUILDERS[report_type](engine, filters or AnalyticsFilters())
    data = render_pdf(content) if file_format == "pdf" else render_csv(content.primary)
    report_id = uuid4()
    name = f"{report_type}_{datetime.now(UTC):%Y%m%dT%H%M%S}_{str(report_id)[:8]}.{file_format}"
    # The database copy is authoritative: hosted instances lose local files on every restart.
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(734202)"))
        count, used = conn.execute(text("""SELECT count(*),coalesce(sum(octet_length(content)),0)
            FROM ops.report_runs WHERE content IS NOT NULL""")).one()
        if count >= settings.report_max_count or used + len(data) > settings.report_storage_bytes:
            raise ReportCapacityError("Report storage limit reached. Archive existing reports first.")
        conn.execute(text("""INSERT INTO ops.report_runs (report_id, report_type, period_start, period_end, file_format,
            file_path, summary, content, size_bytes)
            VALUES (:id, :t, :ps, :pe, :ff, :fp, CAST(:s AS jsonb), :c, :n)"""),
            {"id": str(report_id), "t": report_type, "ps": content.period_start, "pe": content.period_end,
             "ff": file_format, "fp": name, "s": json.dumps(content.summary, default=str), "c": data, "n": len(data)})
    if settings.reports_write_files:
        out_dir: Path = settings.reports_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / name).write_bytes(data)
    return {"report_id": str(report_id), "report_type": report_type, "title": content.title, "file_format": file_format,
            "file_name": name, "size_bytes": len(data), "period_start": content.period_start,
            "period_end": content.period_end}


def report_file(settings: Settings, engine: Engine, report_id: UUID) -> tuple[str, str, bytes] | None:
    """(file name, format, bytes) of a report: from the database, or from REPORTS_DIR for older rows."""
    with engine.connect() as conn:
        row = conn.execute(text("SELECT file_path, file_format, content FROM ops.report_runs WHERE report_id = :i"),
                           {"i": str(report_id)}).first()
    if not row:
        return None
    name, fmt, content = row
    if content is not None:
        return Path(name).name, fmt, bytes(content)
    path = (settings.reports_dir / name).resolve()
    if settings.reports_dir.resolve() not in path.parents or not path.exists():
        return None
    return path.name, fmt, path.read_bytes()


def list_reports(engine: Engine, limit: int = 50) -> list[dict]:
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(text("""SELECT report_id, report_type, period_start, period_end, file_format,
            file_path AS file_name, size_bytes, generated_at, summary FROM ops.report_runs ORDER BY generated_at DESC LIMIT :l"""),
            {"l": limit}).mappings()]


def generate_scheduled_reports(engine: Engine, settings: Settings) -> dict:
    """Pipeline step: regenerate the standard report pack."""
    out = {}
    for rtype in ("executive", "monthly_sales", "data_quality", "anomaly", "forecast", "retention"):
        try:
            out[rtype] = generate_report(engine, settings, rtype, "pdf")["file_name"]
        except ValueError as exc:  # e.g. no model outputs yet
            out[rtype] = f"skipped: {exc}"
    return out


__all__ = ["KPI_REGISTRY", "REPORT_TYPES", "generate_report", "generate_scheduled_reports", "list_reports",
           "report_file"]
