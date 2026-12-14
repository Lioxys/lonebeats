"""Transport des événements entre services : files Redis `ready` / `processing`.

- `RPUSH ready`                 : le relais de l'outbox publie un événement.
- `LMOVE ready -> processing`   : le consommateur le prend sans le supprimer.
- `LREM processing`             : le consommateur l'acquitte une fois traité.

Si le consommateur tombe avant l'acquittement, l'événement reste dans
`processing`. Au redémarrage, il est remis dans `ready` et sera traité une
seconde fois : c'est pour cela que les consommateurs sont idempotents.
"""
from __future__ import annotations

import json
from typing import Callable

from .commun import PanneSimulee


def nom_file(emetteur: str, recepteur: str, etat: str) -> str:
    return f"evenements:{emetteur}:{recepteur}:{etat}"


def publier(r, evenement: dict) -> None:
    file_ready = nom_file(evenement["serviceEmetteur"], evenement["serviceRecepteur"], "ready")
    r.rpush(file_ready, json.dumps(evenement, ensure_ascii=False))


def recuperer_non_acquittes(r, emetteur: str, recepteur: str) -> int:
    """Remet dans `ready` (en tête, dans l'ordre) les événements pris mais jamais acquittés."""
    ready = nom_file(emetteur, recepteur, "ready")
    processing = nom_file(emetteur, recepteur, "processing")
    n = 0
    while r.lmove(processing, ready, "RIGHT", "LEFT") is not None:
        n += 1
    return n


def consommer(
    r,
    emetteur: str,
    recepteur: str,
    traiter: Callable[[dict], bool],
    panne_avant_acquittement: bool = False,
) -> list[tuple[dict, bool]]:
    """Traite tous les événements en attente.

    `traiter(evenement)` renvoie True si l'événement a modifié la base,
    False s'il a été ignoré (déjà traité). Renvoie la liste des résultats.
    """
    recuperer_non_acquittes(r, emetteur, recepteur)
    ready = nom_file(emetteur, recepteur, "ready")
    processing = nom_file(emetteur, recepteur, "processing")
    resultats = []
    while True:
        brut = r.lmove(ready, processing, "LEFT", "RIGHT")
        if brut is None:
            break
        evenement = json.loads(brut)
        applique = traiter(evenement)
        if panne_avant_acquittement:
            raise PanneSimulee(
                f"consommateur {recepteur} arrêté après avoir traité "
                f"{evenement['idEvenement']}, avant LREM"
            )
        r.lrem(processing, 1, brut)
        resultats.append((evenement, applique))
    return resultats


def contenu(r, emetteur: str, recepteur: str, etat: str) -> list[dict]:
    return [json.loads(x) for x in r.lrange(nom_file(emetteur, recepteur, etat), 0, -1)]
