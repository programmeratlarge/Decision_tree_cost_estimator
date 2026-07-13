"""Scaffolding smoke test: the package imports and exposes a version."""

import genomics_cost_estimator


def test_package_imports_with_version():
    assert genomics_cost_estimator.__version__ == "0.1.0"
