"""Éléments partagés : erreurs métier, horodatage, compteurs d'identifiants, événements."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from pymongo import ReturnDocument

TYPES_LICENCE = ("BASIC", "PREMIUM")
VERSION_SCHEMA = "v1"


class ErreurMetier(Exception):
    """Commande refusée par un service."""


class BeatIntrouvable(ErreurMetier):
    pass


class BeatIndisponible(ErreurMetier):
    pass


class TypeLicenceInconnu(ErreurMetier):
    pass


class ConflitDeVersion(ErreurMetier):
    """L'agrégat a été modifié entre la lecture et l'écriture (verrou optimiste)."""


class PanneSimulee(Exception):
    """Arrêt brutal volontaire, pour montrer ce que garantissent l'outbox et l'idempotence."""


def maintenant() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def prochain_id(db, nom: str, prefixe: str) -> str:
    """Compteur atomique stocké dans la base du service (ex. BEAT-1, BEAT-2...)."""
    doc = db.compteurs.find_one_and_update(
        {"_id": nom},
        {"$inc": {"valeur": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return f"{prefixe}-{doc['valeur']}"


def nouvel_evenement(
    nom: str,
    emetteur: str,
    recepteur: str,
    id_beat: str,
    donnee_modifiee: str,
    nouvelle_valeur,
    version_beat: int | None = None,
) -> dict:
    """Événement au format de l'étape 4 : émetteur, récepteur, donnée modifiée, nouvelle valeur.

    L'étape 7 ajoute `versionBeat` (version de l'agrégat après la modification),
    utilisée par le réplica pour rester idempotent.
    """
    evenement = {
        "evenement": nom,
        "version": VERSION_SCHEMA,
        "idEvenement": "EVT-" + uuid.uuid4().hex[:8].upper(),
        "serviceEmetteur": emetteur,
        "serviceRecepteur": recepteur,
        "idBeat": id_beat,
    }
    if version_beat is not None:
        evenement["versionBeat"] = version_beat
    evenement["donneeModifiee"] = donnee_modifiee
    evenement["nouvelleValeur"] = nouvelle_valeur
    evenement["dateEvenement"] = maintenant().isoformat()
    return evenement
