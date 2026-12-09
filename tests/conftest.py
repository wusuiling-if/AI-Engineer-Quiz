"""Select throwaway storage before any test module imports application config."""
import os
import tempfile

_catalog = tempfile.TemporaryDirectory(prefix="keepstack-suite-")
os.environ["KEEPSTACK_DATA_DIR"] = _catalog.name
os.environ["KEEPSTACK_AI_ENABLED"] = "false"


def pytest_unconfigure(config):
    _catalog.cleanup()
