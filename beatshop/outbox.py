"""Relais du pattern outbox.

Une commande écrit l'agrégat ET l'événement dans le même document MongoDB
(champ `outbox`). MongoDB garantit qu'une écriture sur un document est
atomique : soit les deux sont enregistrés, soit aucun.

Le relais lit ensuite les événements en attente, les publie dans Redis, puis
les retire de l'outbox. Si le relais tombe entre la publication et le
retrait, l'événement est publié une seconde fois au redémarrage : la
livraison est « au moins une fois », jamais « zéro fois ».
"""
from __future__ import annotations

from . import bus
from .commun import PanneSimulee


def en_attente(collection) -> list[dict]:
    evenements = []
    for doc in collection.find({"outbox.0": {"$exists": True}}, {"outbox": 1}):
        evenements.extend(doc["outbox"])
    return evenements


def relayer(collection, r, panne_apres_publication: bool = False) -> list[dict]:
    """Publie dans Redis tous les événements en attente dans l'outbox de `collection`."""
    publies = []
    for doc in collection.find({"outbox.0": {"$exists": True}}, {"outbox": 1}):
        for evenement in doc["outbox"]:
            bus.publier(r, evenement)
            if panne_apres_publication:
                raise PanneSimulee(
                    f"relais arrêté après la publication de {evenement['idEvenement']}, "
                    "avant son retrait de l'outbox"
                )
            collection.update_one(
                {"_id": doc["_id"]},
                {"$pull": {"outbox": {"idEvenement": evenement["idEvenement"]}}},
            )
            publies.append(evenement)
    return publies
