from __future__ import annotations

from pathlib import Path

import pytest

from event_radar.entities import EntityLinker
from event_radar.market import MarketConfig, load_market

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "tests" / "fixtures"


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture(scope="session")
def obesity() -> MarketConfig:
    return load_market(REPO / "markets" / "obesity.yaml")


@pytest.fixture(scope="session")
def alzheimers() -> MarketConfig:
    return load_market(REPO / "markets" / "alzheimers.yaml")


@pytest.fixture(scope="session")
def linker(obesity: MarketConfig) -> EntityLinker:
    return EntityLinker(obesity)
