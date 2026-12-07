# Rapport · Projet TP dirigé LocaPro

**Étudiant :** braun

Pour chaque étape : la mesure obtenue (reprise de `results/mesures.json`), la limite constatée, et pourquoi passer à la base suivante. Deux ou trois phrases suffisent ; c'est le raisonnement qui est évalué.

## Les sept étapes

| Étape | Base | Mesure obtenue | Limite constatée | Pourquoi passer à la suivante |
| --- | --- | --- | --- | --- |
| 1 | PostgreSQL | Réservations : 50 clients simultanés pour 10 unités donnent 10 locations confirmées, aucune surréservation, et une réservation impossible ne laisse aucune trace. Catalogue en table large : 18 colonnes d'attributs, dont 82,1 % de cases vides. Recherche à 3 critères : 4,574 ms en table large, 7,486 ms en EAV, avec 3 jointures. | PostgreSQL ne casse pas sur la vitesse (quelques millisecondes dans les deux cas), mais sur le **modèle**. En table large, la plupart des cases sont vides et chaque nouvelle famille d'équipements impose un `ALTER TABLE`. En EAV, les valeurs perdent leur type (tout est texte, d'où `valeur::int`) et chaque critère ajoute une jointure, que la base ne peut ni contrôler ni typer. | Les contraintes et la transaction « tout ou rien » restent le bon outil pour les réservations et le parc, qui restent dans PostgreSQL. Le catalogue demande un **schéma souple** : dans MongoDB, chaque équipement est un document qui porte ses propres attributs, avec leurs types. Il se lit d'un bloc, sans colonnes vides ni jointures. |
| 2 | MongoDB | | | |
| 3 | Redis | | | |
| 4 | Cassandra | | | |
| 5 | Neo4j | | | |
| 6 | pgvector | | | |
| 7 | Assemblage | | | |

**Conditions de mesure** (machine, mémoire donnée à Docker, nombre de clients simultanés, autres programmes ouverts) : PC portable AMD Ryzen 5 6600H (6 cœurs, 12 threads), 15,3 Go de RAM, Windows 11. Docker Desktop 29.9.1, avec 12 CPU et environ 7,4 Go de mémoire. 50 clients simultanés à l'étape 1. Chaque temps est la médiane de 50 exécutions de `mesurer`. VS Code était ouvert pendant les mesures.

## Vos expériences

### Étape 1 · Recherche EAV avec 1, 2, 3 puis 4 critères

J'ai ajouté les critères un par un : type = perceuse, puis sans fil, puis tension ≥ 18 V, puis percussion, toujours avec un tarif inférieur à 30 €/jour. Chaque recherche a été lancée en EAV et en table large, et les deux versions renvoient les mêmes équipements.

| Critères | Jointures EAV | Résultats | EAV (ms) | Table large (ms) |
| --- | --- | --- | --- | --- |
| 1 | 1 | 1019 | 8,304 | 4,927 |
| 2 | 2 | 720 | 5,847 | 4,849 |
| 3 | 3 | 527 | 8,206 | 4,960 |
| 4 | 4 | 120 | 4,063 | 4,644 |

**Comment le temps évolue.** En table large, le temps reste stable (4,6 à 5,0 ms) : un critère de plus n'est qu'une condition de plus sur la même ligne, et c'est le parcours de la table qui coûte. En EAV, le temps ne grandit pas régulièrement avec le nombre de jointures. Il dépend surtout du critère le plus sélectif. `EXPLAIN ANALYZE` montre que l'optimiseur commence par le critère qui ramène le moins de lignes, puis vérifie les autres un par un dans l'index de la clé primaire.

- À 1 critère, il faut charger et apparier toutes les perceuses, d'où 1019 résultats et le temps le plus long (8,304 ms).
- À 4 critères, le filtre « percussion », très sélectif, réduit l'ensemble de départ, et la recherche tombe à 4,063 ms malgré 4 jointures.

**Pourquoi.** Sur 20 000 équipements, une jointure de plus ne coûte presque rien en temps : l'index (`attribut`, `valeur`) fait son travail. Le vrai coût est ailleurs.

- Chaque critère ajoute une jointure à écrire à la main.
- Le nombre d'ordres de jointure possibles explose, et PostgreSQL arrête de tous les explorer au-delà de 8 jointures (`join_collapse_limit`).
- La performance devient imprévisible, car elle dépend de la sélectivité de chaque valeur.
- Aucune valeur n'est typée : un `valeur::int` échoue dès qu'une valeur n'est pas un nombre.

La mesure confirme donc la limite de l'étape : le problème de l'EAV n'est pas la vitesse, c'est le modèle.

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
