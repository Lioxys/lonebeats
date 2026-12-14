# Étape 6 : projection vers le service Statistiques

Le service **Statistiques** n'a pas de commandes (étape 2) : il est alimenté uniquement par l'événement `LicenceAchetee`, émis par Vente à chaque achat payé. Il transforme ces événements en un classement par beat.

| Événement | Émetteur | Récepteur |
|---|---|---|
| `LicenceAchetee` | vente | statistiques |

- [vente.licence-achetee.json](vente.licence-achetee.json) : événement envoyé après un `AcheterLicence` réussi. Il a la même forme que les événements de l'étape 4 (émetteur, récepteur, donnée modifiée, nouvelle valeur).
- [statistiques.vente-beat.json](statistiques.vente-beat.json) : agrégat de projection. Un document par beat, mis à jour (incrémenté) à chaque `LicenceAchetee` reçu.

## Transformation des données du réplica

Le titre et le prix payé viennent du **réplica du beat** stocké chez Vente (étape 4). Vente les recopie dans `LicenceAchetee`. Statistiques n'a donc besoin ni du Catalogue ni de Vente pour construire son classement.

| Donnée reçue (`LicenceAchetee`) | Transformation | Champ de la projection |
|---|---|---|
| `idBeat` | clé du document | `idBeat` |
| `titre` | copiée | `titre` |
| un événement | `+1` | `nombreVentes` |
| `prixPaye` | `+prixPaye` | `chiffreAffaires` |

Le détail de l'achat (artiste, date, type de licence) n'est pas conservé : la projection ne garde que ce qu'il faut pour la requête de classement.

## Requête (MongoDB)

```js
// Mise à jour à la réception d'un LicenceAchetee
db.ventesParBeat.updateOne(
  { idBeat: "BEAT-12" },
  { $set: { titre: "Kingston Nights" }, $inc: { nombreVentes: 1, chiffreAffaires: 80 } },
  { upsert: true }
)

// Classement des beats les plus rentables
db.ventesParBeat.find().sort({ chiffreAffaires: -1 }).limit(10)
db.ventesParBeat.createIndex({ chiffreAffaires: -1 })
```

Cette mise à jour n'est pas idempotente : si le même événement arrive deux fois, la vente est comptée deux fois. L'étape 7 corrige ce point.
