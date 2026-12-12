"""Source connectors: CSV files, a public REST API and PostgreSQL.

Every connector returns a :class:`SourceExtract` so the downstream cleaning and
validation steps do not care where the data came from.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

log = logging.getLogger(__name__)


@dataclass
class SourceExtract:
    dataset: str
    frame: pd.DataFrame
    source_type: str  # csv | api | postgres
    source_uri: str
    extracted_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    checksum: str | None = None
    source_modified_at: datetime | None = None
    notes: list[str] = field(default_factory=list)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class CsvConnector:
    """Reads CSV files as strings so that type coercion happens in one audited place."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def extract(self, dataset: str, filename: str | None = None) -> SourceExtract:
        path = self.directory / (filename or f"{dataset}.csv")
        if not path.exists():
            raise FileNotFoundError(f"Source file for dataset '{dataset}' not found: {path}")
        frame = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
        return SourceExtract(
            dataset=dataset,
            frame=frame,
            source_type="csv",
            source_uri=str(path.as_posix()),
            checksum=_sha256(path),
            source_modified_at=datetime.fromtimestamp(path.stat().st_mtime, tz=UTC),
        )


class PublicHolidayApiConnector:
    """Public holidays from the Nager.Date API (https://date.nager.at, MIT-licensed project).

    Falls back to a previously captured snapshot (committed with provenance) when the API
    is unreachable, and says so in the extract notes, so the pipeline never depends on
    network access.
    """

    BASE_URL = "https://date.nager.at/api/v3/PublicHolidays/{year}/{country}"

    def __init__(self, fallback_csv: Path, timeout: float = 10.0, client: httpx.Client | None = None):
        self.fallback_csv = Path(fallback_csv)
        self.timeout = timeout
        self._client = client

    def fetch(self, countries: Iterable[str], years: Iterable[int]) -> pd.DataFrame:
        client = self._client or httpx.Client(timeout=self.timeout, headers={"User-Agent": "aeip-pipeline"})
        rows: list[dict] = []
        try:
            for year in years:
                for country in countries:
                    resp = client.get(self.BASE_URL.format(year=year, country=country))
                    resp.raise_for_status()
                    if resp.status_code == 204 or not resp.content:
                        log.warning("No holiday data published for %s %s", country, year)
                        continue
                    for item in resp.json():
                        rows.append(
                            {
                                "holiday_date": item["date"],
                                "country_code": item["countryCode"],
                                "local_name": item.get("localName"),
                                "holiday_name": item.get("name"),
                                "is_global": item.get("global", True),
                                "holiday_types": ",".join(item.get("types") or []),
                            }
                        )
                    time.sleep(0.05)
        finally:
            if self._client is None:
                client.close()
        return pd.DataFrame(rows)

    def extract(self, countries: Iterable[str], years: Iterable[int], use_api: bool = True) -> SourceExtract:
        countries, years = list(countries), list(years)
        if use_api:
            try:
                frame = self.fetch(countries, years).astype(str)
                return SourceExtract("public_holidays", frame, "api", self.BASE_URL)
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                log.warning("Holiday API unavailable (%s); using captured snapshot", exc)
                note = f"API unavailable ({type(exc).__name__}); used captured snapshot"
        else:
            note = "API disabled by configuration; used captured snapshot"
        extract = CsvConnector(self.fallback_csv.parent).extract("public_holidays", self.fallback_csv.name)
        extract.notes.append(note)
        return extract


class PostgresConnector:
    """Extracts a table or a read-only query from another PostgreSQL database."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def extract(self, dataset: str, query: str, params: dict | None = None) -> SourceExtract:
        stripped = query.strip().lower()
        if not (stripped.startswith("select") or stripped.startswith("with")):
            raise ValueError("PostgresConnector only accepts SELECT queries")
        with self.engine.connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            frame = pd.read_sql_query(text(query), conn, params=params or {})
        return SourceExtract(dataset, frame.astype("string").astype(object), "postgres", str(self.engine.url.render_as_string(hide_password=True)))
