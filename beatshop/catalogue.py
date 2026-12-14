"""Service Catalogue (base `catalogue_db`) : commandes du producteur sur l'agrégat Beat.

Chaque commande écrit l'agrégat et son événement dans le même document
(outbox embarquée), en une seule opération atomique.
"""
from __future__ import annotations

from .commun import (
    TYPES_LICENCE,
    BeatIndisponible,
    BeatIntrouvable,
    ConflitDeVersion,
    TypeLicenceInconnu,
    maintenant,
    nouvel_evenement,
    prochain_id,
)


def _verifier_prix(type_licence: str, prix) -> None:
    if type_licence not in TYPES_LICENCE:
        raise TypeLicenceInconnu(type_licence)
    if not isinstance(prix, (int, float)) or prix <= 0:
        raise ValueError(f"prix invalide : {prix!r}")


def publier_beat(db, titre: str, bpm: int, style: str, prix: dict) -> dict:
    """Commande PublierBeat."""
    if set(prix) != set(TYPES_LICENCE):
        raise TypeLicenceInconnu(f"il faut un prix pour {', '.join(TYPES_LICENCE)}")
    for type_licence, montant in prix.items():
        _verifier_prix(type_licence, montant)

    id_beat = prochain_id(db, "beat", "BEAT")
    evenement = nouvel_evenement(
        "BeatPublie", "catalogue", "vente", id_beat,
        donnee_modifiee="beat",
        nouvelle_valeur={"idBeat": id_beat, "titre": titre, "prix": dict(prix)},
        version_beat=1,
    )
    beat = {
        "_id": id_beat,
        "idBeat": id_beat,
        "titre": titre,
        "bpm": bpm,
        "style": style,
        "prix": dict(prix),
        "statut": "DISPONIBLE",
        "version": 1,
        "datePublication": maintenant(),
        "outbox": [evenement],
    }
    db.beats.insert_one(beat)  # agrégat + événement : une seule écriture atomique
    return beat


def _modifier(db, id_beat: str, champs: dict, fabriquer_evenement) -> dict:
    beat = db.beats.find_one({"_id": id_beat})
    if beat is None:
        raise BeatIntrouvable(id_beat)
    if beat["statut"] != "DISPONIBLE":
        raise BeatIndisponible(id_beat)

    nouvelle_version = beat["version"] + 1
    evenement = fabriquer_evenement(nouvelle_version)
    resultat = db.beats.update_one(
        {"_id": id_beat, "version": beat["version"]},  # verrou optimiste
        {"$set": {**champs, "version": nouvelle_version}, "$push": {"outbox": evenement}},
    )
    if resultat.matched_count == 0:
        raise ConflitDeVersion(id_beat)
    return evenement


def modifier_prix_beat(db, id_beat: str, type_licence: str, nouveau_prix) -> dict:
    """Commande ModifierPrixBeat. Renvoie l'événement PrixBeatModifie mis dans l'outbox."""
    _verifier_prix(type_licence, nouveau_prix)
    champ = f"prix.{type_licence}"
    return _modifier(
        db, id_beat, {champ: nouveau_prix},
        lambda version: nouvel_evenement(
            "PrixBeatModifie", "catalogue", "vente", id_beat,
            donnee_modifiee=champ, nouvelle_valeur=nouveau_prix, version_beat=version,
        ),
    )


def retirer_beat(db, id_beat: str) -> dict:
    """Commande RetirerBeat. Renvoie l'événement BeatRetire mis dans l'outbox."""
    return _modifier(
        db, id_beat, {"statut": "RETIRE"},
        lambda version: nouvel_evenement(
            "BeatRetire", "catalogue", "vente", id_beat,
            donnee_modifiee="disponible", nouvelle_valeur=False, version_beat=version,
        ),
    )


def trouver_beat(db, id_beat: str) -> dict | None:
    return db.beats.find_one({"_id": id_beat})
