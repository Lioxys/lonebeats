# BeatShop : vente de licences de beats

Projet NoSQL, Mastère Data Engineering & IA (EFREI Paris).
Équipe : Charlie Lonny Michely, Ludkas PILORGE-LEROUX.

## Descriptif

BeatShop est une petite plateforme où un producteur publie des instrumentales (beats) et où des artistes achètent une licence pour les utiliser dans leurs morceaux.

L'application est découpée en **trois services autonomes**. Chacun possède sa propre base de données. Les services ne lisent jamais la base d'un autre : ils communiquent uniquement par **événements**.

| Service | Responsabilité | Utilisateur |
|---|---|---|
| **Catalogue** | Publier un beat, modifier son prix, le retirer de la vente | Producteur |
| **Vente** | Acheter une licence, consulter ses achats | Artiste |
| **Statistiques** *(projection)* | Classement des beats les plus rentables | Producteur |

```mermaid
flowchart LR
    Producteur -->|commandes| Catalogue
    Artiste -->|commandes| Vente
    Catalogue -->|BeatPublie, PrixBeatModifie, BeatRetire| Vente
    Vente -->|LicenceAchetee| Statistiques
    Producteur -->|requêtes| Statistiques
    Catalogue --- DB1[(catalogue_db)]
    Vente --- DB2[(vente_db)]
    Statistiques --- DB3[(stats_db)]
```

## Point de vue de l'utilisateur

- **Le producteur** publie un beat (titre, BPM, style, prix de chaque licence). Il peut ensuite changer un prix, retirer le beat de la vente et consulter ses meilleures ventes.
- **L'artiste** parcourt les beats disponibles, achète une licence (`BASIC` ou `PREMIUM`) et retrouve l'historique de ses achats.

## Choix techniques

- **Base de données** : MongoDB (modèle document). Un agrégat est stocké dans un seul document. On le lit et on l'écrit donc en une seule opération atomique, sans jointure.
- **Une base par service** : `catalogue_db`, `vente_db` et `stats_db`.
- **Communication** : des événements immuables et versionnés (`v1`), chacun avec un identifiant unique `idEvenement`. Ils transitent par des files Redis (`ready` / `processing`).
- **Fiabilité** (étape 7) : pattern outbox pour écrire l'agrégat et l'événement ensemble, idempotence pour absorber les doublons.
- **Prototype** : Python (`pymongo`, `redis`), MongoDB et Redis lancés avec Docker.

## Étapes

| Étape | Contenu | Dossier |
|---|---|---|
| 1 | Équipe, dépôt Git, descriptif du projet | ce README |
| 2 | Services et commandes | [etape2-services](etape2-services) |
| 3 | Agrégats et réplicats repérés | [etape3-agregats](etape3-agregats) |
| 4 | Événements et réplica (Catalogue -> Vente) | [etape4-evenements](etape4-evenements) |
| 6 | Projection vers Statistiques | [etape6-projection](etape6-projection) |
| 7 | Patterns : outbox et idempotence, transport Redis | [etape7-patterns](etape7-patterns) |

Le sujet ne comporte pas d'étape 5.

## Lancer le prototype

Prérequis : Docker et Python 3.10 ou plus.

```bash
docker compose up -d                 # MongoDB sur le port 27018, Redis sur le port 6380
pip install -r requirements.txt
python demo.py --pause               # une étape par écran, Entrée pour continuer
```

La démo vide d'abord les bases `catalogue_db`, `vente_db`, `stats_db` et les files `evenements:*`, puis déroule le scénario complet : publication de beats, relais de l'outbox, création et mise à jour du réplica, achats (dont un double clic), projection vers Statistiques, retrait d'un beat. Elle simule aussi deux pannes (relais et consommateur) pour montrer que rien n'est perdu ni compté deux fois.

Pour vérifier l'état des bases à la main :

```bash
docker exec -it beatshop-mongo mongosh catalogue_db --eval "db.beats.find()"
docker exec -it beatshop-mongo mongosh vente_db --eval "db.replicaBeats.find()"
docker exec -it beatshop-mongo mongosh vente_db --eval "db.achats.find()"
docker exec -it beatshop-mongo mongosh stats_db --eval "db.ventesParBeat.find().sort({chiffreAffaires: -1})"
docker exec -it beatshop-redis redis-cli KEYS "evenements:*"
```

Les ports se changent avec les variables `BEATSHOP_MONGO_URL` et `BEATSHOP_REDIS_URL`.

### Tests

Les tests tournent sans Docker (MongoDB et Redis simulés en mémoire avec `mongomock` et `fakeredis`) :

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Organisation du code

| Fichier | Rôle |
|---|---|
| [beatshop/catalogue.py](beatshop/catalogue.py) | commandes `PublierBeat`, `ModifierPrixBeat`, `RetirerBeat` (agrégat + outbox) |
| [beatshop/vente.py](beatshop/vente.py) | réplica du beat, commandes `AcheterLicence` (idempotente) et `ConsulterMesAchats` |
| [beatshop/statistiques.py](beatshop/statistiques.py) | projection `ventesParBeat` (idempotente) et classement |
| [beatshop/outbox.py](beatshop/outbox.py) | relais : outbox MongoDB vers Redis |
| [beatshop/bus.py](beatshop/bus.py) | files Redis `ready` / `processing` |
| [demo.py](demo.py) | scénario complet, utilisé pour les captures d'écran |
| [tests/](tests) | tests automatiques |
