# Étape 7 : Redis

## Pourquoi Redis

Redis est utilisé comme **serveur de messagerie** entre services (files `ready`/`processing`) et comme **cache d'agrégat** pour un accès très rapide par clé (`GET`/`HGET` en mémoire). MongoDB reste la source de vérité de chaque service (étape 3) ; Redis n'est pas une base persistante supplémentaire mais un serveur intermédiaire, plus rapide, pour le transport des événements et la lecture fréquente des agrégats.

Chaque service stocke son propre agrégat dans sa propre base Redis (une base par service, comme pour MongoDB). Les événements entre services passent par des **Listes** Redis, avec le motif vu en cours : une liste `ready` (à traiter) et une liste `processing` (en cours) par service récepteur, pour ne jamais perdre un événement en cas de crash pendant le traitement.

## Agrégats (une Hash = un agrégat)

```bash
# Catalogue : agrégat Beat (étape 3)
HSET beat:BEAT-12 idBeat BEAT-12 titre "Kingston Nights" prixBasic 30 prixPremium 80 statut DISPONIBLE

# Vente : réplica du Beat (étape 4)
HSET replica:beat:BEAT-12 idBeat BEAT-12 titre "Kingston Nights" prixBasic 30 prixPremium 80 disponible true

# Vente : agrégat Achat (étape 3)
HSET achat:ACH-301 idAchat ACH-301 idArtiste ART-7 idBeat BEAT-12 titre "Kingston Nights" typeLicence PREMIUM prixPaye 80 statut PAYE

# Statistiques : classement par chiffre d'affaires (étape 6), via un sorted set
ZINCRBY classement:chiffreAffaires 80 BEAT-12
ZREVRANGE classement:chiffreAffaires 0 9 WITHSCORES   # top 10 des beats les plus rentables
```

## Événements (liste ready/processing par service récepteur)

```bash
# Catalogue publie, Vente consomme
RPUSH evenements:catalogue:vente:ready '{"evenement":"BeatPublie","idBeat":"BEAT-12","titre":"Kingston Nights","prixBasic":30,"prixPremium":80}'
RPUSH evenements:catalogue:vente:ready '{"evenement":"PrixBeatModifie","idBeat":"BEAT-12","donneeModifiee":"prix.PREMIUM","nouvelleValeur":100}'

# Vente : prend le plus ancien événement sans le perdre, met à jour son réplica (HSET), puis acquitte
LMOVE evenements:catalogue:vente:ready evenements:catalogue:vente:processing LEFT RIGHT
LREM evenements:catalogue:vente:processing 1 '{"evenement":"BeatPublie", ...}'

# Vente publie, Statistiques consomme (même motif)
RPUSH evenements:vente:statistiques:ready '{"evenement":"LicenceAchetee","idBeat":"BEAT-12","titre":"Kingston Nights","prixPaye":80}'
LMOVE evenements:vente:statistiques:ready evenements:vente:statistiques:processing LEFT RIGHT
LREM evenements:vente:statistiques:processing 1 '{"evenement":"LicenceAchetee", ...}'
```

`RPUSH` + `LMOVE` + `LREM` garantit qu'un événement pris dans `processing` mais non acquitté (crash du consommateur) reste visible et peut être renvoyé vers `ready` plutôt que perdu. Les clés `HSET` ne gardent, elles, que l'état courant de chaque agrégat.

## Exécution réelle

Ces commandes ont été exécutées contre un vrai serveur Redis (`redis:7-alpine`, Docker) :

```bash
docker run -d --name beatshop-redis -p 6380:6379 redis:7-alpine
docker exec beatshop-redis redis-cli HSET beat:BEAT-12 idBeat BEAT-12 ...
```

Le résultat complet (`HGETALL`, `ZREVRANGE`, `LRANGE`/`LMOVE`/`LREM`) est dans [session-redis.log](session-redis.log).
