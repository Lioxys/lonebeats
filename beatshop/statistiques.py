"""Service Statistiques (base `stats_db`) : projection `ventesParBeat`.

Un `$inc` n'est pas idempotent : recevoir deux fois le même LicenceAchetee
compterait deux ventes. On garde donc dans le document la liste des
`idEvenement` déjà traités, et la mise à jour ne s'applique que si
l'événement n'y est pas encore. Le test et l'incrément se font dans la même
opération sur un seul document, donc de façon atomique.
"""
from __future__ import annotations


def initialiser(db) -> None:
    db.ventesParBeat.create_index([("chiffreAffaires", -1)])


def appliquer_licence_achetee(db, evenement: dict) -> bool:
    """Renvoie True si la vente a été comptée, False si l'événement était déjà traité."""
    valeur = evenement["nouvelleValeur"]
    id_beat = valeur["idBeat"]

    # 1. Le document existe (créé une seule fois, idempotent).
    db.ventesParBeat.update_one(
        {"_id": id_beat},
        {"$setOnInsert": {
            "idBeat": id_beat,
            "titre": valeur["titre"],
            "nombreVentes": 0,
            "chiffreAffaires": 0,
            "evenementsTraites": [],
        }},
        upsert=True,
    )
    # 2. On compte la vente seulement si cet événement n'a jamais été vu.
    resultat = db.ventesParBeat.update_one(
        {"_id": id_beat, "evenementsTraites": {"$ne": evenement["idEvenement"]}},
        {
            "$inc": {"nombreVentes": 1, "chiffreAffaires": valeur["prixPaye"]},
            "$push": {"evenementsTraites": evenement["idEvenement"]},
        },
    )
    return resultat.modified_count == 1


def classement(db, limite: int = 10) -> list[dict]:
    """Requête de l'étape 6 : beats les plus rentables."""
    curseur = db.ventesParBeat.find({}, {"_id": 0, "evenementsTraites": 0})
    return list(curseur.sort("chiffreAffaires", -1).limit(limite))
