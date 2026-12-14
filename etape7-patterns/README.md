# Étape 7 : amélioration avec des patterns

## Le problème

Quand le Catalogue modifie un prix, il fait **deux écritures** : l'agrégat `Beat` dans MongoDB, puis l'événement `PrixBeatModifie` dans Redis. Si le service tombe entre les deux, le prix est changé mais l'événement n'est jamais envoyé : le réplica de Vente reste faux pour toujours. Dans l'autre ordre, on peut envoyer un événement pour une modification qui n'a jamais été enregistrée.

Deux patterns règlent ce problème :

| Pattern | Garantie | Où |
|---|---|---|
| **Outbox** | l'agrégat et l'événement sont écrits ensemble, de manière atomique | Catalogue (`beats`) et Vente (`achats`) |
| **Idempotence** | recevoir ou exécuter deux fois la même chose a le même effet qu'une seule fois | commande `AcheterLicence`, réplica de Vente, projection Statistiques |

Les deux vont ensemble : l'outbox garantit qu'un événement n'est jamais perdu, mais il peut être envoyé deux fois. L'idempotence rend ce doublon sans effet.

## 1. Transport des événements : files Redis

Chaque couple émetteur/récepteur a deux listes Redis, sur le motif vu en cours :

| Opération | Commande Redis | Rôle |
|---|---|---|
| publier | `RPUSH evenements:catalogue:vente:ready <événement>` | le relais de l'outbox ajoute l'événement |
| prendre | `LMOVE ...:ready ...:processing LEFT RIGHT` | le consommateur prend l'événement sans le supprimer |
| acquitter | `LREM ...:processing 1 <événement>` | une fois traité, l'événement est supprimé |
| reprendre | `LMOVE ...:processing ...:ready RIGHT LEFT` | au redémarrage, les événements non acquittés repartent dans `ready` |

Files utilisées : `evenements:catalogue:vente:*` et `evenements:vente:statistiques:*`.

## 2. Pattern outbox

### Principe

La commande n'envoie rien elle-même. Elle écrit l'événement dans une **boîte d'envoi** (`outbox`) en même temps que l'agrégat. Un **relais** lit ensuite les événements en attente, les publie dans Redis, puis les retire de l'outbox.

### Notre choix : l'outbox dans le document de l'agrégat

MongoDB garantit qu'une écriture sur **un seul document** est atomique. On place donc l'outbox dans le document de l'agrégat lui-même : un seul `insertOne` ou `updateOne` écrit l'agrégat et l'événement.

L'autre solution serait une collection `outbox` séparée, écrite dans une transaction multi-documents. Elle impose un replica set MongoDB. L'outbox embarquée marche sur un serveur seul et reste cohérente avec l'étape 3 : un agrégat = un document.

- [catalogue.beat-outbox.json](catalogue.beat-outbox.json) : un `Beat` juste après `ModifierPrixBeat`, avec l'événement en attente.
- [vente.achat-outbox.json](vente.achat-outbox.json) : un `Achat` avec son `LicenceAchetee` en attente.

Les événements gagnent un champ `versionBeat` : la version de l'agrégat après la modification. Il sert à l'idempotence du réplica (section 3).

### Requêtes (MongoDB + Redis)

```js
// ModifierPrixBeat : agrégat + événement en UNE écriture atomique
db.beats.updateOne(
  { _id: "BEAT-12", version: 1 },                  // verrou optimiste
  { $set:  { "prix.PREMIUM": 100, version: 2 },
    $push: { outbox: { evenement: "PrixBeatModifie", idEvenement: "EVT-1002",
                       versionBeat: 2, donneeModifiee: "prix.PREMIUM", nouvelleValeur: 100 /* ... */ } } }
)

// Relais : 1) lire les événements en attente
db.beats.find({ "outbox.0": { $exists: true } }, { outbox: 1 })
// 2) publier dans Redis
//    RPUSH evenements:catalogue:vente:ready '{"evenement":"PrixBeatModifie","idEvenement":"EVT-1002",...}'
// 3) retirer l'événement de l'outbox
db.beats.updateOne({ _id: "BEAT-12" }, { $pull: { outbox: { idEvenement: "EVT-1002" } } })
```

Le filtre `version: 1` est un **verrou optimiste** : si quelqu'un a modifié le beat entre la lecture et l'écriture, la mise à jour ne trouve rien et la commande est refusée (`ConflitDeVersion`).

### Ce que garantit le relais

```mermaid
sequenceDiagram
    participant P as Producteur
    participant C as Catalogue (catalogue_db)
    participant R as Relais outbox
    participant Q as Redis
    participant V as Vente (vente_db)
    P->>C: ModifierPrixBeat
    C->>C: updateOne : prix + outbox (atomique)
    R->>C: find outbox non vide
    R->>Q: RPUSH ready
    Note over R: panne possible ici : l'événement reste dans l'outbox
    R->>C: $pull de l'outbox
    V->>Q: LMOVE de ready vers processing
    V->>V: met à jour le réplica (idempotent)
    V->>Q: LREM processing (acquittement)
```

Si le relais tombe après le `RPUSH` et avant le `$pull`, il renvoie l'événement à son redémarrage. La livraison est **au moins une fois** : jamais perdue, parfois en double.

## 3. Idempotence : où la mettre

On la place là où un doublon peut arriver et causer un effet visible.

| Où | Doublon possible | Solution |
|---|---|---|
| Commande `AcheterLicence` (Vente) | double clic, nouvel essai après une coupure réseau | clé `idCommande` + index unique |
| Réplica du beat (Vente) | relais qui renvoie un événement, événement en retard | `versionBeat` : on n'applique que si elle est plus récente |
| Projection `ventesParBeat` (Statistiques) | consommateur qui retraite un événement non acquitté | liste `evenementsTraites` + filtre `$ne` |

### 3.1 Commande `AcheterLicence` : clé d'idempotence

Le client génère un `idCommande` unique et le renvoie tel quel s'il réessaie : [vente.commande-acheter-licence.json](vente.commande-acheter-licence.json).

```js
db.achats.createIndex({ idCommande: 1 }, { unique: true })

// 1) la commande a déjà été traitée ? on renvoie l'achat existant
db.achats.findOne({ idCommande: "CMD-ART7-001" })
// 2) sinon on crée l'achat avec son outbox ; si deux requêtes arrivent en même temps,
//    l'index unique fait échouer la seconde (E11000) et on renvoie l'achat déjà créé
db.achats.insertOne({ _id: "ACH-301", idCommande: "CMD-ART7-001", /* ... */ outbox: [ /* LicenceAchetee */ ] })
```

Résultat : un seul achat, un seul paiement, un seul `LicenceAchetee`, même si la commande arrive deux fois.

### 3.2 Réplica de Vente : numéro de version

[vente.replica-beat.json](vente.replica-beat.json) garde la `version` du beat qu'il reflète.

```js
// BeatPublie : création, sans effet si le réplica existe déjà
db.replicaBeats.updateOne(
  { _id: "BEAT-12" },
  { $setOnInsert: { idBeat: "BEAT-12", titre: "Kingston Nights", prix: { BASIC: 30, PREMIUM: 80 },
                    disponible: true, version: 1 } },
  { upsert: true }
)

// PrixBeatModifie / BeatRetire : appliqué seulement si l'événement est plus récent
db.replicaBeats.updateOne(
  { _id: "BEAT-12", version: { $lt: 2 } },
  { $set: { "prix.PREMIUM": 100, version: 2 } }
)
```

Le même événement reçu deux fois ne trouve plus de document à modifier la seconde fois. Un événement ancien arrivé après un plus récent est aussi ignoré.

### 3.3 Projection Statistiques : événements déjà traités

Un `$inc` n'est pas idempotent : l'étape 6 comptait deux ventes pour un événement reçu deux fois. La projection garde maintenant les identifiants des événements déjà comptés : [statistiques.vente-beat.json](statistiques.vente-beat.json).

```js
db.ventesParBeat.updateOne(
  { _id: "BEAT-12", evenementsTraites: { $ne: "EVT-2001" } },
  { $inc:  { nombreVentes: 1, chiffreAffaires: 100 },
    $push: { evenementsTraites: "EVT-2001" } }
)
```

Le test (`$ne`) et l'incrément se font dans la même opération sur un seul document : deux traitements du même événement ne peuvent pas compter deux fois.

## 4. Pannes simulées dans la démo

| Panne | Sans les patterns | Avec les patterns |
|---|---|---|
| Relais arrêté après `RPUSH`, avant le retrait de l'outbox | événement publié deux fois | le réplica l'applique une fois (`versionBeat`) |
| Double clic sur « Acheter » | deux achats, deux paiements | un seul achat (`idCommande`) |
| Consommateur Statistiques arrêté avant `LREM` | vente comptée deux fois | comptée une fois (`evenementsTraites`) |
| Service arrêté entre l'écriture de l'agrégat et l'envoi | événement perdu | impossible : une seule écriture atomique |

## Exécution

Le code est dans [`beatshop/`](../beatshop) et la démo dans [`demo.py`](../demo.py) (voir le README principal).

```bash
docker compose up -d
pip install -r requirements.txt
python demo.py --pause
```

## Limites

- `evenementsTraites` grossit à chaque vente. En production, on ne garderait que les derniers identifiants (`$push` avec `$slice`) ou une collection séparée avec un index TTL.
- Le relais interroge MongoDB à intervalles réguliers. Avec un replica set, les *change streams* permettraient d'être notifié à chaque écriture.
- L'ordre des événements est garanti pour un même beat (outbox dans l'ordre, files FIFO), pas entre deux beats différents. Le réplica n'en a pas besoin.
