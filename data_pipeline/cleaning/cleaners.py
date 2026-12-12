"""Cleaning: whitespace/case standardisation, de-duplication, type coercion and quarantine.

Nothing is silently dropped: every removed row is either counted as an exact duplicate or
written to the quarantine with the rule that rejected it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from data_pipeline.specs import DatasetSpec

TRUE_VALUES = {"true", "t", "1", "yes", "y"}
FALSE_VALUES = {"false", "f", "0", "no", "n"}


@dataclass
class QuarantinedRows:
    dataset: str
    rule: str
    reason: str
    frame: pd.DataFrame


@dataclass
class CleanResult:
    dataset: str
    frame: pd.DataFrame
    rows_read: int
    duplicates_removed: int = 0
    values_standardised: int = 0
    missing_values_filled: int = 0
    quarantined: list[QuarantinedRows] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def rows_quarantined(self) -> int:
        return sum(len(q.frame) for q in self.quarantined)

    def quarantine(self, mask: pd.Series, rule: str, reason: str) -> None:
        mask = mask.fillna(False).astype(bool)
        if mask.any():
            self.quarantined.append(QuarantinedRows(self.dataset, rule, reason, self.frame.loc[mask].copy()))
            self.frame = self.frame.loc[~mask].copy()


def _strip_strings(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    for col in out.columns:
        if out[col].dtype == object or pd.api.types.is_string_dtype(out[col]):
            s = out[col].astype("string").str.strip()
            out[col] = s.mask(s == "", pd.NA).astype(object)
    return out


def _coerce(result: CleanResult, spec: DatasetSpec) -> None:
    """Coerce declared types; rows where a non-null value cannot be parsed are quarantined."""
    df = result.frame
    for col, kind in spec.columns.items():
        if col not in df.columns:
            df[col] = pd.NA
            result.notes.append(f"column '{col}' missing from source; filled with nulls")
            continue
        raw = df[col]
        if kind == "str":
            continue
        if kind in ("int", "float"):
            parsed = pd.to_numeric(raw, errors="coerce")
            if kind == "int":
                bad_int = parsed.notna() & (parsed != np.floor(parsed))
                parsed = parsed.mask(bad_int)
        elif kind == "date":
            parsed = pd.to_datetime(raw, errors="coerce", format="%Y-%m-%d")
        elif kind == "datetime":
            parsed = pd.to_datetime(raw, errors="coerce", format="mixed")
        elif kind == "bool":
            low = raw.astype("string").str.lower()
            parsed = pd.Series(
                np.where(low.isin(TRUE_VALUES), True, np.where(low.isin(FALSE_VALUES), False, None)),
                index=raw.index,
                dtype=object,
            )
            parsed = parsed.where(low.isin(TRUE_VALUES | FALSE_VALUES))
        else:  # pragma: no cover - spec error
            raise ValueError(f"Unknown type {kind}")
        unparseable = raw.notna() & pd.isna(parsed)
        df[col] = parsed
        result.frame = df
        result.quarantine(unparseable, f"type:{col}", f"value in '{col}' is not a valid {kind}")
        df = result.frame
    if kind_cols := [c for c, k in spec.columns.items() if k == "int"]:
        for col in kind_cols:
            df[col] = df[col].astype("Int64")
    result.frame = df


def clean_dataset(frame: pd.DataFrame, spec: DatasetSpec, context: dict[str, pd.DataFrame] | None = None) -> CleanResult:
    result = CleanResult(spec.name, _strip_strings(frame), rows_read=len(frame))
    before = len(result.frame)
    result.frame = result.frame.drop_duplicates()
    result.duplicates_removed = before - len(result.frame)

    # dataset-specific standardisation ------------------------------------------------
    if spec.name == "customers":
        _standardise_customers(result, (context or {}).get("geography"))
    if spec.name in ("orders",):
        lowered = result.frame["status"].astype("string").str.lower()
        result.values_standardised += int((lowered != result.frame["status"]).fillna(False).sum())
        result.frame["status"] = lowered.astype(object)
    if spec.name == "geography":
        result.frame["country_code"] = result.frame["country_code"].astype("string").str.upper().astype(object)

    # required fields ------------------------------------------------------------------
    missing_required = result.frame[list(spec.required)].isna().any(axis=1)
    result.quarantine(missing_required, "required_missing", f"missing required field(s): {', '.join(spec.required)}")

    _coerce(result, spec)

    # primary-key duplicates that are not exact duplicates -----------------------------
    dup_pk = result.frame.duplicated(subset=list(spec.primary_key), keep="first")
    result.quarantine(dup_pk, "duplicate_key", f"duplicate primary key {spec.primary_key} with conflicting values")

    result.frame = result.frame[list(spec.columns)].reset_index(drop=True)
    return result


def _standardise_customers(result: CleanResult, geography: pd.DataFrame | None) -> None:
    df = result.frame
    if "country_name" in df.columns and "country_code" not in df.columns:
        if geography is None:
            raise ValueError("geography reference data is required to standardise customer countries")
        lookup = {str(n).strip().lower(): c for n, c in zip(geography.country_name, geography.country_code, strict=True)}
        normalised = df["country_name"].astype("string").str.strip().str.lower()
        exact = df["country_name"].isin(set(geography.country_name))
        df["country_code"] = normalised.map(lookup).astype(object)
        result.values_standardised += int((~exact & df["country_code"].notna()).sum())
        unknown = df["country_name"].notna() & df["country_code"].isna()
        result.frame = df.drop(columns=["country_name"])
        result.quarantine(unknown, "unknown_country", "country name does not match the geography reference")
        df = result.frame
    missing_segment = df["segment"].isna()
    df.loc[missing_segment, "segment"] = "Unknown"
    result.missing_values_filled += int(missing_segment.sum())
    if missing_segment.any():
        result.notes.append(f"{int(missing_segment.sum())} missing customer segments set to 'Unknown'")
    result.frame = df
