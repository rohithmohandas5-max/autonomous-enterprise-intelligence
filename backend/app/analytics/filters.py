"""Common analytical filters translated into parameterised SQL (never string-interpolated values)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from pydantic import BaseModel, Field, model_validator


class AnalyticsFilters(BaseModel):
    start_date: date | None = None
    end_date: date | None = None
    regions: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    segments: list[str] = Field(default_factory=list)
    channels: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_range(self) -> AnalyticsFilters:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must be on or before end_date")
        for values in (self.regions, self.categories, self.segments, self.channels):
            if len(values) > 50 or any(len(v) > 80 for v in values):
                raise ValueError("filter lists are limited to 50 values of up to 80 characters")
        return self

    @property
    def active_dimensions(self) -> set[str]:
        return {name for name in ("regions", "categories", "segments", "channels") if getattr(self, name)}


@dataclass
class Period:
    start: date
    end: date

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def previous(self) -> Period:
        return Period(self.start - timedelta(days=self.days), self.start - timedelta(days=1))

    def year_ago(self) -> Period:
        def shift(d: date) -> date:
            try:
                return d.replace(year=d.year - 1)
            except ValueError:  # 29 Feb
                return d.replace(year=d.year - 1, day=28)

        return Period(shift(self.start), shift(self.end))


@dataclass
class SqlFilter:
    """Builds WHERE fragments for a table alias with the columns it supports."""

    clauses: list[str] = field(default_factory=list)
    params: dict = field(default_factory=dict)

    def sql(self, prefix: str = "AND") -> str:
        return "" if not self.clauses else f" {prefix} " + " AND ".join(self.clauses)

    def copy(self) -> SqlFilter:
        return replace(self, clauses=list(self.clauses), params=dict(self.params))


def build_filter(f: AnalyticsFilters, alias: str, *, date_col: str | None, period: Period | None,
                 region_col: str | None = "region", category_col: str | None = "category",
                 segment_col: str | None = "segment", channel_col: str | None = "channel_code",
                 category_via_sales: bool = False) -> SqlFilter:
    sf = SqlFilter()
    a = f"{alias}." if alias else ""
    if period and date_col:
        sf.clauses.append(f"{a}{date_col} BETWEEN :p_start AND :p_end")
        sf.params.update(p_start=period.start, p_end=period.end)
    if f.regions and region_col:
        sf.clauses.append(f"{a}{region_col} = ANY(:f_regions)")
        sf.params["f_regions"] = f.regions
    if f.segments and segment_col:
        sf.clauses.append(f"{a}{segment_col} = ANY(:f_segments)")
        sf.params["f_segments"] = f.segments
    if f.channels and channel_col:
        sf.clauses.append(f"{a}{channel_col} = ANY(:f_channels)")
        sf.params["f_channels"] = f.channels
    if f.categories:
        if category_col:
            sf.clauses.append(f"{a}{category_col} = ANY(:f_categories)")
            sf.params["f_categories"] = f.categories
        elif category_via_sales:
            sf.clauses.append(
                f"EXISTS (SELECT 1 FROM analytics.fact_sales fs WHERE fs.order_id = {a}order_id "
                "AND fs.category = ANY(:f_categories))"
            )
            sf.params["f_categories"] = f.categories
    return sf
