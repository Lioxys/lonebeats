# Étape 6 : projection vers le service Statistiques

Le service **Statistiques** n'a pas de commandes (étape 2) : il est alimenté uniquement par l'événement `LicenceAchetee`, émis par Vente à chaque achat payé. Il transforme ces événements en un classement par beat.

| Événement | Émetteur | Récepteur |
|---|---|---|
| `LicenceAchetee` | vente | statistiques |

- [vente.licence-achetee.json](vente.licence-achetee.json) — événement envoyé après un `AcheterLicence` réussi.
- [statistiques.vente-beat.json](statistiques.vente-beat.json) — agrégat de projection : un document par beat, mis à jour (incrémenté) à chaque `LicenceAchetee` reçu.

## Requête (MongoDB)

```js
// Classement des beats les plus rentables
db.ventesParBeat.find().sort({ chiffreAffaires: -1 }).limit(10)
```
