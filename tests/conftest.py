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
