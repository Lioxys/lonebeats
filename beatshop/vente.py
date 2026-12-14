"""Service Vente (base `vente_db`) : réplica des beats, agrégat Achat.

Idempotence côté Vente :
- réplica : un événement n'est appliqué que si sa `versionBeat` est plus
  récente que celle du réplica. Un doublon (ou un événement en retard) est
  ignoré ;
- commande AcheterLicence : la clé `idCommande`, choisie par le client et
  protégée par un index unique, empêche un double achat (double clic,
  nouvel essai après une coupure réseau).
"""
from __future__ import annotations

from pymongo.errors import DuplicateKeyError

from .commun import (
    BeatIndisponible,
    BeatIntrouvable,
    TypeLicenceInconnu,
    maintenant,
    nouvel_evenement,
    prochain_id,
)

# Champs du réplica qu'un événement du Catalogue a le droit de modifier.
CHAMPS_REPLICA = {"prix.BASIC", "prix.PREMIUM", "disponible"}


def initialiser(db) -> None:
    db.achats.create_index("idCommande", unique=True)
    db.achats.create_index([("idArtiste", 1), ("dateAchat", -1)])


# --- Réplica du beat (consommateur des événements du Catalogue) -------------

def appliquer_evenement_catalogue(db, evenement: dict) -> bool:
    """Met à jour le réplica. Renvoie True si appliqué, False si ignoré."""
    id_beat = evenement["idBeat"]
    version = evenement["versionBeat"]

    if evenement["evenement"] == "BeatPublie":
        valeur = evenement["nouvelleValeur"]
        resultat = db.replicaBeats.update_one(
            {"_id": id_beat},
            {"$setOnInsert": {
                "idBeat": id_beat,
                "titre": valeur["titre"],
                "prix": valeur["prix"],
                "disponible": True,
                "version": version,
            }},
            upsert=True,
        )
        return resultat.upserted_id is not None

    champ = evenement["donneeModifiee"]
    if champ not in CHAMPS_REPLICA:
        raise ValueError(f"donnée inconnue pour le réplica : {champ}")
    resultat = db.replicaBeats.update_one(
        {"_id": id_beat, "version": {"$lt": version}},
        {"$set": {champ: evenement["nouvelleValeur"], "version": version}},
    )
    return resultat.modified_count == 1


def replica(db, id_beat: str) -> dict | None:
    return db.replicaBeats.find_one({"_id": id_beat})


# --- Commandes de l'artiste --------------------------------------------------

def acheter_licence(db, id_commande: str, id_artiste: str, id_beat: str, type_licence: str):
    """Commande AcheterLicence. Renvoie (achat, cree).

    `cree` vaut False quand la même `idCommande` a déjà été traitée : on
    renvoie alors l'achat existant, sans créer de second achat ni de second
    événement.
    """
    deja = db.achats.find_one({"idCommande": id_commande})
    if deja is not None:
        return deja, False

    beat = db.replicaBeats.find_one({"_id": id_beat})
    if beat is None:
        raise BeatIntrouvable(id_beat)
    if not beat["disponible"]:
        raise BeatIndisponible(id_beat)
    if type_licence not in beat["prix"]:
        raise TypeLicenceInconnu(type_licence)

    prix_paye = beat["prix"][type_licence]
    id_achat = prochain_id(db, "achat", "ACH")
    evenement = nouvel_evenement(
        "LicenceAchetee", "vente", "statistiques", id_beat,
        donnee_modifiee="achat",
        nouvelle_valeur={
            "idAchat": id_achat,
            "idBeat": id_beat,
            "titre": beat["titre"],
            "typeLicence": type_licence,
            "prixPaye": prix_paye,
        },
    )
    achat = {
        "_id": id_achat,
        "idAchat": id_achat,
        "idCommande": id_commande,
        "idArtiste": id_artiste,
        "beat": {"idBeat": id_beat, "titre": beat["titre"]},
        "typeLicence": type_licence,
        "prixPaye": prix_paye,
        "statut": "PAYE",
        "dateAchat": maintenant(),
        "outbox": [evenement],
    }
    try:
        db.achats.insert_one(achat)  # agrégat + événement : une seule écriture atomique
    except DuplicateKeyError:
        # Deux requêtes simultanées avec la même idCommande : l'index unique
        # n'en laisse passer qu'une, l'autre renvoie l'achat déjà créé.
        return db.achats.find_one({"idCommande": id_commande}), False
    return achat, True


def consulter_mes_achats(db, id_artiste: str) -> list[dict]:
    """Commande ConsulterMesAchats : du plus récent au plus ancien."""
    curseur = db.achats.find({"idArtiste": id_artiste}, {"_id": 0, "outbox": 0})
    return list(curseur.sort([("dateAchat", -1), ("idAchat", -1)]))
