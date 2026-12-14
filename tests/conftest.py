import sys
from pathlib import Path

import fakeredis
import mongomock
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from beatshop import statistiques, vente  # noqa: E402
from beatshop.config import construire  # noqa: E402


@pytest.fixture
def app():
    """BeatShop en mémoire (mongomock + fakeredis) : aucun serveur nécessaire."""
    systeme = construire(mongomock.MongoClient(), fakeredis.FakeRedis(decode_responses=True))
    vente.initialiser(systeme.vente)
    statistiques.initialiser(systeme.stats)
    return systeme
