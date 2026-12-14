"""Démonstration de BeatShop de bout en bout (sert aux captures d'écran du rapport).

    docker compose up -d
    pip install -r requirements.txt
    python demo.py            # tout le scénario d'un coup
    python demo.py --pause    # s'arrête après chaque étape : une capture par étape

Attention : la démo vide les bases catalogue_db, vente_db, stats_db et les
files Redis evenements:* avant de commencer.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from beatshop import bus, catalogue, outbox, statistiques, vente
from beatshop.commun import ErreurMetier, PanneSimulee
from beatshop.config import MONGO_URL, REDIS_URL, connecter, reinitialiser

if os.name == "nt":
    os.system("")  # active les couleurs ANSI dans le terminal Windows

COULEURS = sys.stdout.isatty() and not os.getenv("NO_COLOR")


def _c(code: str, texte: str) -> str:
    return f"\033[{code}m{texte}\033[0m" if COULEURS else texte


def _scalaire(valeur) -> str:
    return json.dumps(valeur, ensure_ascii=False,
                      default=lambda o: o.isoformat() if hasattr(o, "isoformat") else str(o))


def _json(obj, niveau: int = 0) -> str:
    """JSON indenté, mais les petits objets (ex. les prix) tiennent sur une ligne."""
    marge = "  " * niveau
    simple = lambda v: not isinstance(v, (dict, list))  # noqa: E731
    if isinstance(obj, dict):
        if obj and len(obj) <= 3 and all(simple(v) for v in obj.values()):
            return "{ " + ", ".join(f"{_scalaire(k)}: {_scalaire(v)}" for k, v in obj.items()) + " }"
        lignes = [f"{marge}  {_scalaire(k)}: {_json(v, niveau + 1)}" for k, v in obj.items()]
        return "{\n" + ",\n".join(lignes) + f"\n{marge}}}"
    if isinstance(obj, list):
        if all(simple(v) for v in obj):
            return "[" + ", ".join(_scalaire(v) for v in obj) + "]"
        lignes = [f"{marge}  {_json(v, niveau + 1)}" for v in obj]
        return "[\n" + ",\n".join(lignes) + f"\n{marge}]"
    return _scalaire(obj)


class Ecran:
    def __init__(self, pause: bool):
        self.pause = pause
        self.numero = 0

    def etape(self, titre: str) -> None:
        if self.numero and self.pause:
            input(_c("90", "\n[Entrée] étape suivante..."))
        self.numero += 1
        entete = f"=== {self.numero}. {titre} "
        print("\n" + _c("1;36", entete + "=" * max(3, 78 - len(entete))))

    @staticmethod
    def commande(nom: str, **donnees) -> None:
        details = ", ".join(f"{k}={v!r}" for k, v in donnees.items())
        print(_c("1;33", f"> {nom}({details})"))

    @staticmethod
    def ok(texte: str) -> None:
        print(_c("32", "  OK     ") + texte)

    @staticmethod
    def ignore(texte: str) -> None:
        print(_c("35", "  IGNORÉ ") + texte)

    @staticmethod
    def refus(texte: str) -> None:
        print(_c("31", "  REFUS  ") + texte)

    @staticmethod
    def panne(texte) -> None:
        print(_c("1;31", f"  PANNE  {texte}"))

    @staticmethod
    def info(texte: str) -> None:
        print(_c("90", f"  # {texte}"))

    @staticmethod
    def document(source: str, doc) -> None:
        print(_c("1", f"  {source} :"))
        print("  " + _json(doc).replace("\n", "\n  "))


def resume(evt: dict) -> str:
    texte = f"{evt['evenement']:<15} {evt['idEvenement']}  {evt['idBeat']}"
    if "versionBeat" in evt:
        texte += f"  versionBeat={evt['versionBeat']}"
    if evt["donneeModifiee"] not in ("beat", "achat"):
        texte += f"  {evt['donneeModifiee']}={json.dumps(evt['nouvelleValeur'])}"
    elif evt["donneeModifiee"] == "achat":
        v = evt["nouvelleValeur"]
        texte += f"  {v['idAchat']} {v['typeLicence']} {v['prixPaye']} EUR"
    return texte


def afficher_files(e: Ecran, r, emetteur: str, recepteur: str) -> None:
    for etat in ("ready", "processing"):
        contenu = bus.contenu(r, emetteur, recepteur, etat)
        print(_c("1", f"  Redis {bus.nom_file(emetteur, recepteur, etat)} ({len(contenu)}) :"))
        for evt in contenu:
            print(f"    {resume(evt)}")


def afficher_resultats(e: Ecran, resultats, raison_ignore: str) -> None:
    for evt, applique in resultats:
        if applique:
            e.ok(f"appliqué  {resume(evt)}")
        else:
            e.ignore(f"{resume(evt)}  ({raison_ignore})")


def executer(app, pause: bool = False) -> None:
    e = Ecran(pause)
    vente.initialiser(app.vente)
    statistiques.initialiser(app.stats)

    def vers_replica(evt):
        return vente.appliquer_evenement_catalogue(app.vente, evt)

    def vers_stats(evt):
        return statistiques.appliquer_licence_achetee(app.stats, evt)

    # 1 ---------------------------------------------------------------------
    e.etape("Catalogue : le producteur publie deux beats")
    e.commande("PublierBeat", titre="Kingston Nights", bpm=92, style="reggae",
               prix={"BASIC": 30, "PREMIUM": 80})
    kingston = catalogue.publier_beat(app.catalogue, "Kingston Nights", 92, "reggae",
                                      {"BASIC": 30, "PREMIUM": 80})["_id"]
    e.commande("PublierBeat", titre="Midnight Drill", bpm=140, style="drill",
               prix={"BASIC": 40, "PREMIUM": 120})
    drill = catalogue.publier_beat(app.catalogue, "Midnight Drill", 140, "drill",
                                   {"BASIC": 40, "PREMIUM": 120})["_id"]
    e.document("catalogue_db.beats", catalogue.trouver_beat(app.catalogue, kingston))
    e.info("Pattern outbox : l'agrégat Beat et l'événement BeatPublie sont dans le même")
    e.info("document, écrits par un seul insert_one. MongoDB garantit que c'est atomique.")

    # 2 ---------------------------------------------------------------------
    e.etape("Outbox : le relais publie les événements du Catalogue dans Redis")
    for evt in outbox.relayer(app.catalogue.beats, app.redis):
        e.ok(f"RPUSH puis retrait de l'outbox  {resume(evt)}")
    afficher_files(e, app.redis, "catalogue", "vente")
    e.info(f"événements encore dans l'outbox du Catalogue : "
           f"{len(outbox.en_attente(app.catalogue.beats))}")

    # 3 ---------------------------------------------------------------------
    e.etape("Vente : le consommateur crée le réplica des beats")
    afficher_resultats(e, bus.consommer(app.redis, "catalogue", "vente", vers_replica), "")
    e.document("vente_db.replicaBeats", vente.replica(app.vente, kingston))
    afficher_files(e, app.redis, "catalogue", "vente")

    # 4 ---------------------------------------------------------------------
    e.etape("Panne du relais : événement publié deux fois, appliqué une seule fois")
    e.commande("ModifierPrixBeat", idBeat=kingston, typeLicence="PREMIUM", nouveauPrix=100)
    catalogue.modifier_prix_beat(app.catalogue, kingston, "PREMIUM", 100)
    try:
        outbox.relayer(app.catalogue.beats, app.redis, panne_apres_publication=True)
    except PanneSimulee as panne:
        e.panne(panne)
    e.info(f"l'événement est déjà dans Redis mais toujours dans l'outbox "
           f"({len(outbox.en_attente(app.catalogue.beats))} en attente)")
    e.info("redémarrage du relais :")
    for evt in outbox.relayer(app.catalogue.beats, app.redis):
        e.ok(f"RPUSH puis retrait de l'outbox  {resume(evt)}")
    afficher_files(e, app.redis, "catalogue", "vente")
    e.info("même idEvenement deux fois : livraison « au moins une fois »")
    afficher_resultats(e, bus.consommer(app.redis, "catalogue", "vente", vers_replica),
                       "versionBeat déjà appliquée au réplica")
    e.document("vente_db.replicaBeats", vente.replica(app.vente, kingston))

    # 5 ---------------------------------------------------------------------
    e.etape("Vente : achats, dont une commande envoyée deux fois (double clic)")
    commandes = [
        ("CMD-ART7-001", "ART-7", kingston, "PREMIUM"),
        ("CMD-ART7-001", "ART-7", kingston, "PREMIUM"),  # double clic : même idCommande
        ("CMD-ART9-001", "ART-9", kingston, "BASIC"),
        ("CMD-ART9-002", "ART-9", drill, "PREMIUM"),
    ]
    for id_commande, artiste, id_beat, licence in commandes:
        e.commande("AcheterLicence", idCommande=id_commande, idArtiste=artiste,
                   idBeat=id_beat, typeLicence=licence)
        achat, cree = vente.acheter_licence(app.vente, id_commande, artiste, id_beat, licence)
        if cree:
            e.ok(f"{achat['idAchat']} créé, prix payé {achat['prixPaye']} EUR "
                 f"(prix lu dans le réplica)")
        else:
            e.ignore(f"idCommande déjà traitée : on renvoie {achat['idAchat']}, aucun nouvel achat")
    e.info(f"achats en base : {app.vente.achats.count_documents({})} "
           f"pour {len(commandes)} commandes reçues")

    # 6 ---------------------------------------------------------------------
    e.etape("Vente : l'artiste consulte ses achats")
    e.commande("ConsulterMesAchats", idArtiste="ART-9")
    for achat in vente.consulter_mes_achats(app.vente, "ART-9"):
        print(f"    {achat['idAchat']}  {achat['beat']['titre']:<16} "
              f"{achat['typeLicence']:<8} {achat['prixPaye']:>4} EUR  {achat['statut']}")
    e.document("vente_db.achats (agrégat + outbox)", app.vente.achats.find_one({"idCommande": "CMD-ART7-001"}))

    # 7 ---------------------------------------------------------------------
    e.etape("Statistiques : panne du consommateur avant l'acquittement")
    for evt in outbox.relayer(app.vente.achats, app.redis):
        e.ok(f"RPUSH puis retrait de l'outbox  {resume(evt)}")
    try:
        bus.consommer(app.redis, "vente", "statistiques", vers_stats, panne_avant_acquittement=True)
    except PanneSimulee as panne:
        e.panne(panne)
    afficher_files(e, app.redis, "vente", "statistiques")
    e.info("redémarrage : l'événement non acquitté repasse de processing à ready, puis est retraité")
    afficher_resultats(e, bus.consommer(app.redis, "vente", "statistiques", vers_stats),
                       "idEvenement déjà dans evenementsTraites")

    # 8 ---------------------------------------------------------------------
    e.etape("Statistiques : classement des beats les plus rentables")
    e.commande("classement", limite=10)
    for rang, ligne in enumerate(statistiques.classement(app.stats), start=1):
        print(f"    {rang}. {ligne['titre']:<16} {ligne['nombreVentes']} vente(s)  "
              f"{ligne['chiffreAffaires']:>5} EUR")
    e.document("stats_db.ventesParBeat", app.stats.ventesParBeat.find_one({"_id": kingston}))
    e.info("3 ventes comptées malgré un événement traité deux fois")

    # 9 ---------------------------------------------------------------------
    e.etape("Catalogue : le producteur retire un beat, l'achat est ensuite refusé")
    e.commande("RetirerBeat", idBeat=drill)
    catalogue.retirer_beat(app.catalogue, drill)
    for evt in outbox.relayer(app.catalogue.beats, app.redis):
        e.ok(f"RPUSH puis retrait de l'outbox  {resume(evt)}")
    afficher_resultats(e, bus.consommer(app.redis, "catalogue", "vente", vers_replica), "")
    e.document("vente_db.replicaBeats", vente.replica(app.vente, drill))
    e.commande("AcheterLicence", idCommande="CMD-ART7-002", idArtiste="ART-7",
               idBeat=drill, typeLicence="BASIC")
    try:
        vente.acheter_licence(app.vente, "CMD-ART7-002", "ART-7", drill, "BASIC")
    except ErreurMetier as erreur:
        e.refus(f"{type(erreur).__name__} : {erreur}")

    # 10 --------------------------------------------------------------------
    e.etape("Bilan")
    print(f"    catalogue_db.beats         {app.catalogue.beats.count_documents({})} beats, "
          f"outbox en attente : {len(outbox.en_attente(app.catalogue.beats))}")
    print(f"    vente_db.replicaBeats      {app.vente.replicaBeats.count_documents({})} réplicas")
    print(f"    vente_db.achats            {app.vente.achats.count_documents({})} achats, "
          f"outbox en attente : {len(outbox.en_attente(app.vente.achats))}")
    print(f"    stats_db.ventesParBeat     {app.stats.ventesParBeat.count_documents({})} beats classés")
    for emetteur, recepteur in (("catalogue", "vente"), ("vente", "statistiques")):
        for etat in ("ready", "processing"):
            nom = bus.nom_file(emetteur, recepteur, etat)
            print(f"    Redis {nom:<40} {app.redis.llen(nom)} événement(s)")
    e.info("Vérifier à la main :")
    e.info('docker exec -it beatshop-mongo mongosh vente_db --eval "db.achats.find()"')
    e.info('docker exec -it beatshop-redis redis-cli KEYS "evenements:*"')


def main() -> int:
    parser = argparse.ArgumentParser(description="Démonstration BeatShop (outbox + idempotence)")
    parser.add_argument("--pause", action="store_true",
                        help="attendre Entrée entre les étapes (une capture d'écran par étape)")
    args = parser.parse_args()
    try:
        app = connecter()
    except Exception as erreur:  # serveur absent, mauvais port...
        print(f"Impossible de joindre MongoDB ({MONGO_URL}) ou Redis ({REDIS_URL}).")
        print(f"Lancer d'abord : docker compose up -d\nDétail : {erreur}")
        return 1
    print(_c("1", f"BeatShop : démonstration  (MongoDB {MONGO_URL}, Redis {REDIS_URL})"))
    reinitialiser(app)
    executer(app, pause=args.pause)
    return 0


if __name__ == "__main__":
    sys.exit(main())
