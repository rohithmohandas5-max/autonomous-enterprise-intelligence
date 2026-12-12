import pandas as pd

from data_pipeline.cleaning.cleaners import clean_dataset
from data_pipeline.generation.synthetic import write_dataset
from data_pipeline.specs import LOAD_ORDER, SPECS
from data_pipeline.validation.referential import FOREIGN_KEYS, enforce_referential_integrity
from data_pipeline.validation.schemas import validate_rows

_CACHE: dict = {}


def _clean_all(dataset, tmp_dir):
    """Round-trips through CSV exactly like ingestion (all columns read as strings)."""
    if "results" in _CACHE:
        return _CACHE["results"]
    write_dataset(dataset, tmp_dir)
    results = {}
    for name in LOAD_ORDER:
        path = tmp_dir / f"{name}.csv"
        if not path.exists():
            continue
        raw = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
        res = clean_dataset(raw, SPECS[name], context={"geography": results.get("geography") and results["geography"].frame})
        validate_rows(res)
        results[name] = res
    enforce_referential_integrity(results)
    _CACHE["results"] = results
    return results


def test_cleaning_quarantines_injected_defects(small_dataset, tmp_path_factory):
    results = _clean_all(small_dataset, tmp_path_factory.mktemp('raw'))
    rules = {(q.dataset, q.rule) for r in results.values() for q in r.quarantined}
    assert results["orders"].duplicates_removed > 0
    assert any(ds == "order_items" for ds, _ in rules), rules
    items = results["order_items"].frame
    assert (items["quantity"] > 0).all()
    assert items["unit_price"].notna().all()


def test_primary_keys_unique_after_cleaning(small_dataset, tmp_path_factory):
    results = _clean_all(small_dataset, tmp_path_factory.mktemp('raw'))
    for name, res in results.items():
        pk = SPECS[name].primary_key
        assert not res.frame.duplicated(subset=list(pk)).any(), name


def test_referential_integrity_after_cleaning(small_dataset, tmp_path_factory):
    results = _clean_all(small_dataset, tmp_path_factory.mktemp('raw'))
    for fk in FOREIGN_KEYS:
        child, col, parent, pcol = fk[0], fk[1], fk[2], fk[3]
        if child not in results or parent not in results:
            continue
        values = results[child].frame[col].dropna()
        assert values.isin(results[parent].frame[pcol]).all(), f"{child}.{col} -> {parent}.{pcol}"


def test_country_names_standardised(small_dataset, tmp_path_factory):
    results = _clean_all(small_dataset, tmp_path_factory.mktemp('raw'))
    geo_codes = set(results["geography"].frame["country_code"])
    assert set(results["customers"].frame["country_code"]) <= geo_codes
