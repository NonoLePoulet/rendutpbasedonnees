# Rapport · Projet TP dirigé LocaPro

**Étudiant :** <login>

Pour chaque étape : la mesure obtenue (reprise de `results/mesures.json`), la limite constatée, et pourquoi passer à la base suivante. Deux ou trois phrases suffisent ; c'est le raisonnement qui est évalué.

## Les sept étapes

| Étape | Base | Mesure obtenue | Limite constatée | Pourquoi passer à la suivante |
| --- | --- | --- | --- | --- |
| 1 | PostgreSQL | 50 clients simultanés pour 10 unités : 10 locations confirmées, 40 refus, parc restant à 0 (aucune surréservation ; une réservation impossible ne laisse aucune trace). Catalogue en table large : 18 colonnes d'attributs, 82,1 % de cases vides. Recherche à 3 critères : 5,8 ms en table large, 8,2 ms en EAV avec 3 jointures. | Le problème n'est pas la vitesse (quelques ms dans les deux cas), c'est le modèle : des attributs très variés tiennent mal dans des colonnes fixes. La table large est vide à 82 % et chaque nouvelle famille d'équipements impose un `ALTER TABLE` avec de nouvelles colonnes. L'EAV perd les types (tout est texte, d'où `valeur::int`) et ajoute une jointure par critère : un 4ᵉ critère coûte une 4ᵉ jointure. | Les transactions et les contraintes de PostgreSQL restent le bon outil pour les réservations et le parc. Le catalogue, lui, est fait de fiches aux attributs variables : MongoDB stocke chaque équipement comme un document qui porte ses propres attributs, sans colonnes vides ni jointures, et permet d'indexer et d'interroger ces champs directement. |
| 2 | MongoDB | | | |
| 3 | Redis | | | |
| 4 | Cassandra | | | |
| 5 | Neo4j | | | |
| 6 | pgvector | | | |
| 7 | Assemblage | | | |

**Conditions de mesure** (machine, mémoire donnée à Docker, nombre de clients simultanés, autres programmes ouverts) :

## Questions de l'étape 4

- Avec N = 3, quels couples (R, W) garantissent de relire la dernière écriture ?
- Pourquoi `QUORUM` survit-il à la panne d'un nœud, et pas `ALL` ?

## Questions de l'étape 7

- Pourquoi PostgreSQL passe-t-il en premier, et pourquoi l'événement est-il écrit dans la même transaction que la réservation ?
- Pendant la panne du graphe, que voit le client avec la location directe, et avec la location fiable ? Combien de désaccords restent dans chaque cas ?
- Qu'est-ce qui rend chaque effet de `propager()` rejouable ? Que se passerait-il sans cela ?
- Que garantit la boîte d'envoi, et que ne garantit-elle pas ? Pourquoi ne pas faire une seule transaction sur les quatre bases ?

## Architecture finale

Une ligne par donnée de LocaPro.

| Donnée | Base | Copies | Niveau de garantie | Mesure qui justifie ce choix |
| --- | --- | --- | --- | --- |
| Réservations et parc | | | | |
| Catalogue des équipements | | | | |
| Panier | | | | |
| Cache des fiches, équipements les plus loués | | | | |
| Historique de navigation | | | | |
| Recommandations | | | | |
| Recherche (mots et sens) | | | | |

**Ce qui casserait d'abord avec cent fois plus d'utilisateurs, et pourquoi :**
