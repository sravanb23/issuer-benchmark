"""Smoke test: the package imports and exposes a version string."""


def test_package_imports() -> None:
    import issuer_benchmark

    assert isinstance(issuer_benchmark.__version__, str)
    assert issuer_benchmark.__version__
