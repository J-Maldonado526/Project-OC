import glob
import os
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def master():
    return yaml.safe_load((ROOT / "profile.example" / "master_resume.yaml").read_text())


@pytest.fixture
def answers():
    return yaml.safe_load((ROOT / "profile.example" / "answers.yaml").read_text())


def chromium_path():
    if os.environ.get("JOBBOT_CHROMIUM_PATH"):
        return os.environ["JOBBOT_CHROMIUM_PATH"]
    hits = glob.glob("/opt/pw-browsers/chromium-*/chrome-linux64/chrome")
    return hits[0] if hits else None
