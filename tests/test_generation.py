import hashlib
from datetime import date

import pandas as pd

from data_pipeline.generation.synthetic import GeneratorConfig, SyntheticEnterpriseGenerator


def _digest(tables: dict[str, pd.DataFrame]) -> str:
    h = hashlib.sha256()
    for name in sorted(tables):
        h.update(name.encode())
        h.update(pd.util.hash_pandas_object(tables[name].astype(str), index=False).values.tobytes())
    return h.hexdigest()


def test_generation_is_deterministic(small_dataset):
    cfg = GeneratorConfig(seed=7, scale=0.05, start_date=date(2024, 1, 1), end_date=date(2024, 12, 31), legacy_customers=200)
    again = SyntheticEnterpriseGenerator(cfg).generate()
    assert _digest(small_dataset.tables) == _digest(again.tables)


def test_different_seed_changes_data(small_dataset):
    cfg = GeneratorConfig(seed=8, scale=0.05, start_date=date(2024, 1, 1), end_date=date(2024, 12, 31), legacy_customers=200)
    other = SyntheticEnterpriseGenerator(cfg).generate()
    assert _digest(small_dataset.tables) != _digest(other.tables)


def test_expected_tables_and_manifest(small_dataset):
    expected = {"customers", "orders", "order_items", "payments", "returns", "products", "marketing_spend",
                "inventory_snapshots", "campaigns", "suppliers", "geography", "sales_channels"}
    assert expected <= set(small_dataset.tables)
    assert small_dataset.manifest["data_classification"].startswith("SYNTHETIC")
    assert small_dataset.manifest["config"]["seed"] == 7
    assert len(small_dataset.tables["orders"]) > 500


def test_quality_issues_are_injected(small_dataset):
    orders = small_dataset.tables["orders"]
    items = small_dataset.tables["order_items"]
    assert orders.duplicated().any(), "exact duplicate orders should be injected"
    negatives = int((pd.to_numeric(items["quantity"], errors="coerce") < 0).sum())
    assert negatives == small_dataset.manifest["injected_quality_issues"]["order_items_negative_quantity"] > 0


def test_reference_date_sets_history_window_and_event_year():
    cfg = GeneratorConfig.for_reference_date(date(2026, 12, 14))
    assert (cfg.start_date, cfg.end_date, cfg.event_year) == (date(2023, 1, 1), date(2026, 12, 14), 2026)
    # before December the event year is the previous, complete year, so every event window is in the history
    mid = GeneratorConfig.for_reference_date(date(2027, 6, 30))
    assert mid.start_date == date(2024, 1, 1) and mid.event_year == 2026
    from data_pipeline.generation.synthetic import scenario_events

    for cfg_ in (cfg, mid):
        for ev in scenario_events(cfg_.event_year):
            assert cfg_.start_date <= date.fromisoformat(ev["start"]) <= date.fromisoformat(ev["end"]) <= cfg_.end_date


def test_events_are_injected_in_the_event_year():
    cfg = GeneratorConfig(seed=7, scale=0.05, start_date=date(2025, 1, 1), end_date=date(2025, 12, 31), legacy_customers=200)
    m = SyntheticEnterpriseGenerator(cfg).generate().manifest
    assert m["event_year"] == 2025
    assert all(e["start"].startswith("2025-") for e in m["scenario_events"])


def test_settings_accept_empty_or_pinned_end_date(monkeypatch):
    from app.core.config import Settings

    monkeypatch.setenv("POSTGRES_PASSWORD", "x")
    monkeypatch.setenv("READONLY_DB_PASSWORD", "y")
    monkeypatch.setenv("DATA_END_DATE", "")
    assert Settings(_env_file=None).data_reference_date == date.today()
    monkeypatch.setenv("DATA_END_DATE", "2026-12-14")
    assert Settings(_env_file=None).data_reference_date == date(2026, 12, 14)
