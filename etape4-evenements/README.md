# Étape 4 : événements entre services

Le service **Vente** ne lit jamais la base du **Catalogue**. Il garde chez lui une copie (réplica) des données du beat dont il a besoin (`titre`, `prix`). Cette copie est tenue à jour par des événements envoyés par le Catalogue.

| Événement | Émetteur | Récepteur | Rôle |
|---|---|---|---|
| `BeatPublie` | catalogue | vente | crée le réplica |
| `PrixBeatModifie` | catalogue | vente | met à jour le réplica |
| `BeatRetire` | catalogue | vente | met à jour le réplica (indisponible) |

## Réplica côté Vente

[vente.replica-beat.json](vente.replica-beat.json) : copie minimale du `Beat`, stockée dans `vente_db`. L'agrégat `Achat` (étape 3) lit ce réplica pour connaître le titre et le prix au moment de l'achat, sans appeler le Catalogue.

## Événements

- [catalogue.beat-publie.json](catalogue.beat-publie.json) : crée le réplica
- [catalogue.prix-beat-modifie.json](catalogue.prix-beat-modifie.json) : met à jour le réplica
- [catalogue.beat-retire.json](catalogue.beat-retire.json) : met à jour le réplica
