import json
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def facts_v2():
    return json.loads((FIX / "facts_v2.json").read_text())


@pytest.fixture
def facts_v3():
    return json.loads((FIX / "facts_v3.json").read_text())


@pytest.fixture(autouse=True)
def store_dir(tmp_path, monkeypatch):
    """Every test gets its own empty shared store."""
    from ngont.config import settings

    old = settings.store
    object.__setattr__(settings, "store", str(tmp_path / "shared"))
    yield tmp_path / "shared"
    object.__setattr__(settings, "store", old)
