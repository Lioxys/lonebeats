"""BeatShop : prototype exécutable des services Catalogue, Vente et Statistiques.

Chaque service a sa propre base MongoDB (source de vérité). Les événements
passent par des files Redis. L'étape 7 ajoute le pattern outbox et
l'idempotence.
"""
