import pytest

from data_pipeline.generation.synthetic import GeneratorConfig, SyntheticEnterpriseGenerator


@pytest.fixture(scope="session")
def small_dataset():
    """A small but complete synthetic dataset (deterministic) for pipeline unit tests."""
    from datetime import date

    cfg = GeneratorConfig(seed=7, scale=0.05, start_date=date(2024, 1, 1), end_date=date(2024, 12, 31), legacy_customers=200)
    return SyntheticEnterpriseGenerator(cfg).generate()
