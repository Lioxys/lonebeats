"""Connexions : une base MongoDB par service et un serveur Redis pour les événements."""
from __future__ import annotations

import os
from dataclasses import dataclass

MONGO_URL = os.getenv("BEATSHOP_MONGO_URL", "mongodb://localhost:27018")
REDIS_URL = os.getenv("BEATSHOP_REDIS_URL", "redis://localhost:6380/0")

BASE_CATALOGUE = "catalogue_db"
BASE_VENTE = "vente_db"
BASE_STATS = "stats_db"


@dataclass
class BeatShop:
    """Les trois bases (une par service) et la connexion Redis."""

    catalogue: object  # pymongo Database
    vente: object
    stats: object
    redis: object  # redis.Redis (decode_responses=True)
    client_mongo: object = None


def connecter(mongo_url: str = MONGO_URL, redis_url: str = REDIS_URL) -> BeatShop:
    from pymongo import MongoClient
    import redis

    client = MongoClient(mongo_url, serverSelectionTimeoutMS=3000)
    client.admin.command("ping")
    r = redis.Redis.from_url(redis_url, decode_responses=True)
    r.ping()
    return construire(client, r)


def construire(client_mongo, client_redis) -> BeatShop:
    return BeatShop(
        catalogue=client_mongo[BASE_CATALOGUE],
        vente=client_mongo[BASE_VENTE],
        stats=client_mongo[BASE_STATS],
        redis=client_redis,
        client_mongo=client_mongo,
    )


def reinitialiser(app: BeatShop) -> None:
    """Vide les trois bases et les files d'événements (utilisé par la démo)."""
    for nom in (BASE_CATALOGUE, BASE_VENTE, BASE_STATS):
        app.client_mongo.drop_database(nom)
    cles = list(app.redis.scan_iter("evenements:*"))
    if cles:
        app.redis.delete(*cles)
