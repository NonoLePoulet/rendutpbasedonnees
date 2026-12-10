# Rapport · Projet TP dirigé LocaPro

**Étudiant :** braun

Pour chaque étape : la mesure obtenue (reprise de `results/mesures.json`), la limite constatée, et pourquoi passer à la base suivante. Deux ou trois phrases suffisent ; c'est le raisonnement qui est évalué.

## Les sept étapes

| Étape | Base | Mesure obtenue | Limite constatée | Pourquoi passer à la suivante |
| --- | --- | --- | --- | --- |
| 1 | PostgreSQL | Réservations : 50 clients simultanés pour 10 unités donnent 10 locations confirmées, aucune surréservation, et une réservation impossible ne laisse aucune trace. Catalogue en table large : 18 colonnes d'attributs, dont 82,1 % de cases vides. Recherche à 3 critères : 4,574 ms en table large, 7,486 ms en EAV, avec 3 jointures. | PostgreSQL ne casse pas sur la vitesse (quelques millisecondes dans les deux cas), mais sur le **modèle**. En table large, la plupart des cases sont vides et chaque nouvelle famille d'équipements impose un `ALTER TABLE`. En EAV, les valeurs perdent leur type (tout est texte, d'où `valeur::int`) et chaque critère ajoute une jointure, que la base ne peut ni contrôler ni typer. | Les contraintes et la transaction « tout ou rien » restent le bon outil pour les réservations et le parc, qui restent dans PostgreSQL. Le catalogue demande un **schéma souple** : dans MongoDB, chaque équipement est un document qui porte ses propres attributs, avec leurs types. Il se lit d'un bloc, sans colonnes vides ni jointures. |
| 2 | MongoDB | Location sur 50 clients pour 10 unités : 43 locations confirmées en version naïve (lire puis écrire), exactement 10 en version atomique (`update_one` avec `parc > 0` et `$inc`). L'index `(categorie, tarif_jour, note)` sert le filtre et le tri (`LIMIT → FETCH → IXSCAN`, sans `SORT`). Lecture d'une fiche populaire : p95 de 1,794 ms avec 1 client, 4,26 ms avec 16 clients, pour 5436 lectures par seconde. | MongoDB casse sur la **latence sous forte charge**. Le p95 monte avec le nombre de clients alors que les fiches ne changent pas : chaque lecture repasse par le réseau, le serveur, l'index et la désérialisation du document pour renvoyer exactement la même fiche. Les paniers, éphémères et réécrits sans cesse, encombreraient en plus la base durable, qu'il faudrait purger à la main. | Il faut une **lecture en mémoire**. Redis garde les fiches populaires et les paniers en RAM et répond en moins d'une milliseconde. Grâce à l'expiration (TTL), il efface seul les paniers abandonnés et rafraîchit le cache. MongoDB reste la source du catalogue. |
| 3 | Redis | À charge égale (16 clients, un processus chacun), la fiche lue dans le cache a un p95 de 1,157 ms pour 22 412 lectures par seconde, contre 2,494 ms et 11 868 lectures par seconde depuis MongoDB : deux fois moins de latence, deux fois plus de débit. Avec un cache de 10 s, une baisse de tarif reste invisible pendant 9,0 s. Un événement de navigation prend 38 octets en mémoire : un an d'historique (30 millions de pages vues par jour) ferait 413 Go, pour une machine de 8 Go. | Redis casse sur le **volume**. Tout doit tenir en RAM, sur **une seule machine** : 413 Go par an ne tiennent ni dans les 8 Go de la machine, ni dans le `maxmemory` de 1 Go du conteneur, et l'historique ne fait que grandir. Une liste Redis ne sait en plus que lire par position, pas « les pages vues par le client 7 ». Si la machine tombe, ce qui n'a pas été sauvegardé sur disque est perdu. Enfin, le cache peut servir une donnée **périmée** : le tarif affiché reste l'ancien jusqu'à l'expiration de la copie. | Redis reste le bon outil pour les données petites, chaudes ou éphémères : panier (hash avec TTL de 30 min), cache des fiches (cache-aside avec TTL) et classement des plus loués (ensemble trié). L'historique, lui, est un **flux énorme qui s'accumule** : il faut une base qui écrit sur disque, **répartit** les données sur plusieurs nœuds et les **copie**. Avec Cassandra, le volume grandit en ajoutant des machines, et la panne d'un nœud ne bloque rien. |
| 4 | Cassandra | | | |
| 5 | Neo4j | | | |
| 6 | pgvector | | | |
| 7 | Assemblage | | | |

**Conditions de mesure** (machine, mémoire donnée à Docker, nombre de clients simultanés, autres programmes ouverts) : PC portable AMD Ryzen 5 6600H (6 cœurs, 12 threads), 15,3 Go de RAM, Windows 11. Docker Desktop 29.9.1, avec 12 CPU et environ 7,4 Go de mémoire. 50 clients simultanés à l'étape 1. Chaque temps est la médiane de 50 exécutions de `mesurer`. Pour les montées en charge (`charge`, étape 2), chaque niveau dure 3 s, avec un processus et une connexion par client. Sous Windows, `charge` démarre ses processus en mode `spawn` plutôt que `fork`, qui n'existe pas sur ce système : c'est la correction proposée par l'enseignant, complétée par `cloudpickle` pour transmettre les fonctions du notebook aux processus. Cela change le démarrage des clients, pas les lectures mesurées. VS Code était ouvert pendant les mesures. L'étape 3 a été mesurée depuis WSL2 (Ubuntu, Python 3.12) sur la même machine, avec les mêmes conteneurs Docker : `charge` y utilise `fork`, et la machine Docker annonce 8 Go de mémoire à Redis (dont le conteneur est limité à 1 Go par `maxmemory`). Les lectures MongoDB y sont plus rapides que celles de l'étape 2 mesurées sous Windows : on ne compare donc MongoDB et le cache qu'au sein d'une même exécution.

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

### Étape 2 · Montée en charge jusqu'à 32 clients simultanés

J'ai relancé la lecture des 100 fiches populaires avec 1, 2, 4, 8, 16 puis 32 clients. Chaque client est un processus avec sa propre connexion.

| Clients | Débit (lectures/s) | p95 (ms) |
| --- | --- | --- |
| 1 | 733 | 1,855 |
| 2 | 1300 | 2,077 |
| 4 | 2392 | 2,207 |
| 8 | 3814 | 2,692 |
| 16 | 5922 | 3,857 |
| 32 | 3788 | 9,94 |

**À partir de combien de clients le p95 double.** Sur ma machine, il double à partir de **16 clients** : 3,857 ms, contre 1,855 ms pour un seul client.

**Ce qui sature.** Jusqu'à 8 clients, le débit croît presque en proportion du nombre de clients et le p95 bouge peu : MongoDB sert les lectures en parallèle. À 16 clients, le débit progresse encore (5922 lectures/s), mais les requêtes commencent à attendre leur tour, et le p95 double. À 32 clients, le débit **baisse** (3788 lectures/s) pendant que le p95 est multiplié par cinq (9,94 ms).

Ce qui sature, c'est le processeur. La machine n'a que 12 threads, que se partagent 32 processus clients, le serveur MongoDB et Docker. Les requêtes passent plus de temps à attendre un cœur libre qu'à être traitées, et les changements de contexte font même baisser le débit total. Chaque lecture refait pourtant un travail inutile (réseau, recherche dans l'index, sérialisation du document) pour renvoyer une fiche qui n'a pas changé.

C'est exactement ce que doit éviter un cache en mémoire comme Redis : servir la même fiche depuis la RAM, sans repasser par la base.

### Étape 3 · Durée du cache et tarif périmé (2, 5, 10, 30 s)

Pour chaque durée de cache, j'ai mis la fiche 42 en cache, baissé son tarif de 20 % dans MongoDB, puis relu la fiche toutes les 0,1 s jusqu'à voir le nouveau tarif. J'ai aussi mesuré ce que le cache épargne à MongoDB. Pendant 30 s, un client relit en boucle les 100 fiches populaires, et je compte les lectures qui ont dû repasser par MongoDB (échecs de cache).

| Cache (s) | Tarif périmé (s) | Lectures MongoDB par seconde | Échecs de cache (%) |
| --- | --- | --- | --- |
| 2 | 2,0 | 47,4 | 3,06 |
| 5 | 5,0 | 20,0 | 1,33 |
| 10 | 10,1 | 10,0 | 0,63 |
| 30 | 28,9 | 3,3 | 0,22 |

**Ce que montre la mesure.** Le compromis se lit dans les deux colonnes, qui varient en sens inverse.

- La durée pendant laquelle le tarif reste périmé est **égale à la durée du cache**. Le cache ne sait pas que MongoDB a changé : la copie est servie jusqu'à son expiration. Ici, la fiche venait d'entrer en cache, c'est donc le pire cas. Si la baisse arrive à un instant quelconque, le retard est en moyenne de la moitié de la durée.
- La charge sur MongoDB est **inversement proportionnelle à la durée du cache** : environ 100 fiches ÷ durée lectures par seconde. Elle passe de 47,4 lectures par seconde à 2 s à 3,3 à 30 s.

**La durée que je choisirais pour les tarifs : 30 s, avec invalidation.** Même à 2 s, seules 3,06 % des lectures repassent par MongoDB. Les 47,4 lectures MongoDB par seconde sont négligeables face aux 11 868 que MongoDB sert à 16 clients. Une durée courte coûte donc peu ici. Mais un tarif faux affiché pendant 30 s n'est pas acceptable s'il est facturé. Je garderais donc 30 s comme filet de sécurité, et j'ajouterais deux règles :

- l'agence qui modifie un tarif efface aussi la copie (`r.delete(fiche:pid)`), ce qui ramène le retard à presque zéro ;
- le prix de la location est **relu dans la source** au moment de confirmer, jamais pris dans le cache.

Sans invalidation, je descendrais à 5 ou 10 s, en payant 10 à 20 lectures MongoDB par seconde pour 100 fiches. Le compromis est toujours le même : **fraîcheur contre charge sur la base**. Pour des données qui changent rarement et ne coûtent rien si elles sont un peu en retard (descriptions, avis), la durée peut monter à plusieurs minutes.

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
