"""Tests du prototype : outbox, transport Redis et idempotence."""
import pytest

import demo
from beatshop import bus, catalogue, outbox, statistiques, vente
from beatshop.commun import BeatIndisponible, ConflitDeVersion, PanneSimulee

PRIX = {"BASIC": 30, "PREMIUM": 80}


def publier_et_repliquer(app, titre="Kingston Nights"):
    id_beat = catalogue.publier_beat(app.catalogue, titre, 92, "reggae", PRIX)["_id"]
    synchroniser_catalogue(app)
    return id_beat


def synchroniser_catalogue(app):
    outbox.relayer(app.catalogue.beats, app.redis)
    return bus.consommer(app.redis, "catalogue", "vente",
                         lambda e: vente.appliquer_evenement_catalogue(app.vente, e))


def synchroniser_vente(app):
    outbox.relayer(app.vente.achats, app.redis)
    return bus.consommer(app.redis, "vente", "statistiques",
                         lambda e: statistiques.appliquer_licence_achetee(app.stats, e))


# --- Outbox ------------------------------------------------------------------

def test_publier_ecrit_agregat_et_evenement_dans_le_meme_document(app):
    beat = catalogue.publier_beat(app.catalogue, "Kingston Nights", 92, "reggae", PRIX)
    stocke = app.catalogue.beats.find_one({"_id": beat["_id"]})
    assert stocke["statut"] == "DISPONIBLE" and stocke["version"] == 1
    assert [e["evenement"] for e in stocke["outbox"]] == ["BeatPublie"]
    assert stocke["outbox"][0]["versionBeat"] == 1


def test_le_relais_publie_dans_redis_et_vide_l_outbox(app):
    catalogue.publier_beat(app.catalogue, "A", 90, "trap", PRIX)
    catalogue.publier_beat(app.catalogue, "B", 90, "trap", PRIX)
    publies = outbox.relayer(app.catalogue.beats, app.redis)
    assert len(publies) == 2
    assert outbox.en_attente(app.catalogue.beats) == []
    assert len(bus.contenu(app.redis, "catalogue", "vente", "ready")) == 2


def test_modification_ajoute_un_evenement_et_incremente_la_version(app):
    id_beat = publier_et_repliquer(app)
    evt = catalogue.modifier_prix_beat(app.catalogue, id_beat, "PREMIUM", 100)
    beat = catalogue.trouver_beat(app.catalogue, id_beat)
    assert beat["prix"]["PREMIUM"] == 100 and beat["version"] == 2
    assert beat["outbox"] == [evt]
    assert evt["donneeModifiee"] == "prix.PREMIUM" and evt["nouvelleValeur"] == 100


def test_verrou_optimiste(app):
    id_beat = publier_et_repliquer(app)
    # Quelqu'un modifie le beat entre notre lecture et notre écriture.
    app.catalogue.beats.update_one({"_id": id_beat}, {"$set": {"version": 5}})
    original = app.catalogue.beats.find_one

    def lecture_perimee(filtre, *a, **k):
        doc = original(filtre, *a, **k)
        if doc is not None:
            doc["version"] = 1
        return doc

    app.catalogue.beats.find_one = lecture_perimee
    with pytest.raises(ConflitDeVersion):
        catalogue.modifier_prix_beat(app.catalogue, id_beat, "BASIC", 35)


# --- Idempotence du réplica (Vente) --------------------------------------------

def test_panne_du_relais_doublon_ignore_par_le_replica(app):
    id_beat = publier_et_repliquer(app)
    catalogue.modifier_prix_beat(app.catalogue, id_beat, "PREMIUM", 100)
    with pytest.raises(PanneSimulee):
        outbox.relayer(app.catalogue.beats, app.redis, panne_apres_publication=True)
    assert len(outbox.en_attente(app.catalogue.beats)) == 1

    resultats = synchroniser_catalogue(app)  # relais redémarré : publie une 2e fois
    assert [applique for _, applique in resultats] == [True, False]
    assert resultats[0][0]["idEvenement"] == resultats[1][0]["idEvenement"]
    replica = vente.replica(app.vente, id_beat)
    assert replica["prix"] == {"BASIC": 30, "PREMIUM": 100}
    assert replica["version"] == 2


def test_evenement_en_retard_ignore(app):
    id_beat = publier_et_repliquer(app)
    ancien = catalogue.modifier_prix_beat(app.catalogue, id_beat, "PREMIUM", 90)
    recent = catalogue.modifier_prix_beat(app.catalogue, id_beat, "PREMIUM", 110)
    assert vente.appliquer_evenement_catalogue(app.vente, recent) is True
    assert vente.appliquer_evenement_catalogue(app.vente, ancien) is False
    assert vente.replica(app.vente, id_beat)["prix"]["PREMIUM"] == 110


def test_beat_publie_recu_deux_fois(app):
    beat = catalogue.publier_beat(app.catalogue, "A", 90, "trap", PRIX)
    evt = beat["outbox"][0]
    assert vente.appliquer_evenement_catalogue(app.vente, evt) is True
    assert vente.appliquer_evenement_catalogue(app.vente, evt) is False
    assert app.vente.replicaBeats.count_documents({}) == 1


# --- Idempotence de la commande AcheterLicence -------------------------------

def test_achat_idempotent_avec_la_meme_id_commande(app):
    id_beat = publier_et_repliquer(app)
    premier, cree1 = vente.acheter_licence(app.vente, "CMD-1", "ART-7", id_beat, "PREMIUM")
    second, cree2 = vente.acheter_licence(app.vente, "CMD-1", "ART-7", id_beat, "PREMIUM")
    assert (cree1, cree2) == (True, False)
    assert premier["idAchat"] == second["idAchat"]
    assert app.vente.achats.count_documents({}) == 1
    assert len(outbox.en_attente(app.vente.achats)) == 1


def test_le_prix_paye_vient_du_replica_et_reste_fige(app):
    id_beat = publier_et_repliquer(app)
    achat, _ = vente.acheter_licence(app.vente, "CMD-1", "ART-7", id_beat, "PREMIUM")
    catalogue.modifier_prix_beat(app.catalogue, id_beat, "PREMIUM", 150)
    synchroniser_catalogue(app)
    assert app.vente.achats.find_one({"_id": achat["_id"]})["prixPaye"] == 80
    nouveau, _ = vente.acheter_licence(app.vente, "CMD-2", "ART-9", id_beat, "PREMIUM")
    assert nouveau["prixPaye"] == 150


def test_achat_refuse_si_beat_retire(app):
    id_beat = publier_et_repliquer(app)
    catalogue.retirer_beat(app.catalogue, id_beat)
    synchroniser_catalogue(app)
    assert vente.replica(app.vente, id_beat)["disponible"] is False
    with pytest.raises(BeatIndisponible):
        vente.acheter_licence(app.vente, "CMD-1", "ART-7", id_beat, "BASIC")


def test_consulter_mes_achats(app):
    a = publier_et_repliquer(app, "A")
    b = publier_et_repliquer(app, "B")
    vente.acheter_licence(app.vente, "CMD-1", "ART-9", a, "BASIC")
    vente.acheter_licence(app.vente, "CMD-2", "ART-9", b, "PREMIUM")
    vente.acheter_licence(app.vente, "CMD-3", "ART-7", a, "PREMIUM")
    achats = vente.consulter_mes_achats(app.vente, "ART-9")
    assert [x["beat"]["titre"] for x in achats] == ["B", "A"]
    assert all("outbox" not in x for x in achats)


# --- Idempotence de la projection (Statistiques) -----------------------------

def test_panne_du_consommateur_stats_avant_acquittement(app):
    a = publier_et_repliquer(app, "A")
    b = publier_et_repliquer(app, "B")
    vente.acheter_licence(app.vente, "CMD-1", "ART-7", a, "PREMIUM")
    vente.acheter_licence(app.vente, "CMD-2", "ART-9", a, "BASIC")
    vente.acheter_licence(app.vente, "CMD-3", "ART-9", b, "PREMIUM")
    outbox.relayer(app.vente.achats, app.redis)

    with pytest.raises(PanneSimulee):
        bus.consommer(app.redis, "vente", "statistiques",
                      lambda e: statistiques.appliquer_licence_achetee(app.stats, e),
                      panne_avant_acquittement=True)
    assert len(bus.contenu(app.redis, "vente", "statistiques", "processing")) == 1

    resultats = bus.consommer(app.redis, "vente", "statistiques",
                              lambda e: statistiques.appliquer_licence_achetee(app.stats, e))
    assert [applique for _, applique in resultats] == [False, True, True]
    classement = statistiques.classement(app.stats)
    assert [(c["titre"], c["nombreVentes"], c["chiffreAffaires"]) for c in classement] == [
        ("A", 2, 110), ("B", 1, 80)]
    assert bus.contenu(app.redis, "vente", "statistiques", "processing") == []


def test_meme_licence_achetee_rejouee(app):
    a = publier_et_repliquer(app)
    achat, _ = vente.acheter_licence(app.vente, "CMD-1", "ART-7", a, "PREMIUM")
    evt = achat["outbox"][0]
    assert statistiques.appliquer_licence_achetee(app.stats, evt) is True
    assert statistiques.appliquer_licence_achetee(app.stats, evt) is False
    assert statistiques.classement(app.stats)[0]["nombreVentes"] == 1


# --- Démo complète -----------------------------------------------------------

def test_la_demo_tourne_de_bout_en_bout(app, capsys):
    demo.executer(app)
    sortie = capsys.readouterr().out
    assert "PANNE" in sortie and "REFUS" in sortie
    classement = statistiques.classement(app.stats)
    assert [(c["titre"], c["nombreVentes"], c["chiffreAffaires"]) for c in classement] == [
        ("Kingston Nights", 2, 130), ("Midnight Drill", 1, 120)]
    assert app.vente.achats.count_documents({}) == 3
