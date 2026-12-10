# Rapport · Projet TP dirigé LocaPro

**Étudiant :** braun

Pour chaque étape : la mesure obtenue (reprise de `results/mesures.json`), la limite constatée, et pourquoi passer à la base suivante. Deux ou trois phrases suffisent ; c'est le raisonnement qui est évalué.

## Les sept étapes

| Étape | Base | Mesure obtenue | Limite constatée | Pourquoi passer à la suivante |
| --- | --- | --- | --- | --- |
| 1 | PostgreSQL | 50 clients pour 10 unités : 10 locations confirmées, aucune surréservation. Table large : 18 colonnes d'attributs, 82,1 % de cases vides. Recherche à 3 critères : 4,574 ms en table large, 7,486 ms en EAV (3 jointures). | Ça ne casse pas sur la vitesse mais sur le **modèle**. En table large, la plupart des cases sont vides et chaque nouvelle famille impose un `ALTER TABLE`. En EAV, tout est du texte et chaque critère ajoute une jointure. | Les réservations et le parc restent dans PostgreSQL. Le catalogue demande un **schéma souple** : dans MongoDB, chaque équipement est un document avec ses propres attributs. |
| 2 | MongoDB | 50 clients pour 10 unités : 43 locations en version naïve, exactement 10 en version atomique (`update_one` avec `parc > 0` et `$inc`). L'index `(categorie, tarif_jour, note)` évite le `SORT`. Fiche populaire : p95 de 1,794 ms avec 1 client, 4,26 ms avec 16 clients. | MongoDB casse sur la **latence sous forte charge** : chaque lecture refait tout le chemin pour renvoyer la même fiche. Les paniers, éphémères, encombrent en plus la base. | Il faut une **lecture en mémoire** : Redis répond en moins d'une milliseconde, et l'expiration efface seule les paniers abandonnés. |
| 3 | Redis | À 16 clients : p95 de 1,157 ms depuis le cache, contre 2,494 ms depuis MongoDB. Cache de 10 s : tarif périmé pendant 9,0 s. Un an d'historique ferait 413 Go (38 octets par événement). | Redis casse sur le **volume** : tout doit tenir en RAM, sur une seule machine (8 Go ici). Le cache peut aussi afficher un prix **périmé**. | Redis garde le panier, le cache et le classement. L'historique ne fait que grossir : Cassandra l'écrit sur disque, le répartit sur plusieurs nœuds et le copie. |
| 4 | Cassandra | 3081 écritures par seconde, copiées sur 3 nœuds. 20 dernières pages d'un client : 1,656 ms. « Qui a consulté l'équipement 7 ? » est refusée (42,921 ms avec `ALLOW FILTERING`). Nœud 3 arrêté : `ONE` et `QUORUM` répondent, `ALL` échoue. | Cassandra casse sur les **relations** : une table sert une seule requête, et il n'y a pas de jointure. | Les recommandations demandent de suivre des liens client → équipement → client. Dans Neo4j, suivre un lien ne coûte presque rien. |
| 5 | Neo4j | À 2 sauts : 5,825 ms en Cypher contre 99,603 ms en SQL. À 3 sauts : 104,138 ms contre 1863,012 ms. « Ponceuse pour la terrasse » : 21 ponceuses sur 50 servent à la terrasse, et 337 équipements pour la terrasse sont introuvables. | Le graphe casse sur le **sens** : il ne trouve que ce qui est relié ou nommé. | Une base vectorielle compare des sens et trouve les fiches proches même sans mot commun. |
| 6 | pgvector | Aucun `ef_search` n'atteint un rappel de 0,95 : j'ai pris 320 (rappel de 0,833). MRR par mots / sens / fusion : 1,0 / 0,56 / 1,0 en mots-clés, 0,62 / 0,64 / 0,88 en intention, 1,0 / 0,0 / 0,88 en référence. | pgvector casse sur l'**exactitude** : une référence n'a pas de sens (MRR de 0,0), et l'index est approché. | Aucune base ne fait tout, la fusion gagne partout : on combine les bases. Il reste à les faire travailler ensemble. |
| 7 | Assemblage | Location : 21,014 ms en directe, 26,656 ms en fiable. Graphe en panne pendant 7 locations sur 20 : en directe, 7 erreurs vues et 7 désaccords qui restent. En fiable, 0 erreur, et 0 désaccord après le rattrapage (125,7 ms). | Aucune transaction ne couvre les quatre bases : la **cohérence entre bases** casse. Avec la boîte d'envoi, les bases finissent d'accord, mais pas tout de suite. | PostgreSQL fait foi, les autres bases se mettent à jour à partir de lui. Il reste à résumer ces choix dans l'architecture finale. |

**Conditions de mesure** (machine, mémoire donnée à Docker, nombre de clients simultanés, autres programmes ouverts) : PC portable AMD Ryzen 5 6600H (6 cœurs, 12 threads), 15,3 Go de RAM, Windows 11. Docker Desktop 29.9.1 (12 CPU, environ 7,4 Go de mémoire). Chaque temps est la médiane de `mesurer`. Pour `charge`, chaque niveau dure 3 s, avec un processus et une connexion par client. Étapes 1 et 2 sous Windows (`charge` en mode `spawn`, avec `cloudpickle`, correction proposée par l'enseignant). Étapes 3 à 7 depuis WSL2 (Ubuntu, Python 3.12, `fork`), sur la même machine et avec les mêmes conteneurs : je ne compare donc MongoDB et le cache qu'à l'intérieur de l'étape 3. VS Code était ouvert pendant les mesures.

## Vos expériences

### Étape 1 · Recherche EAV avec 1, 2, 3 puis 4 critères

J'ai ajouté les critères un par un : perceuse, sans fil, tension ≥ 18 V, percussion, toujours sous 30 €/jour.

| Critères | Résultats | EAV (ms) | Table large (ms) |
| --- | --- | --- | --- |
| 1 | 1019 | 8,304 | 4,927 |
| 2 | 720 | 5,847 | 4,849 |
| 3 | 527 | 8,206 | 4,960 |
| 4 | 120 | 4,063 | 4,644 |

En table large, le temps reste stable : un critère de plus n'est qu'une condition de plus sur la même ligne. En EAV, le temps ne grandit pas avec le nombre de jointures, il dépend surtout du critère le plus sélectif : à 4 critères, « percussion » réduit l'ensemble de départ, et la recherche tombe à 4,063 ms. Le vrai coût de l'EAV n'est pas la vitesse. Chaque critère est une jointure à écrire, la performance devient imprévisible, et aucune valeur n'est typée.

### Étape 2 · Montée en charge jusqu'à 32 clients simultanés

| Clients | 1 | 2 | 4 | 8 | 16 | 32 |
| --- | --- | --- | --- | --- | --- | --- |
| Débit (lectures/s) | 733 | 1300 | 2392 | 3814 | 5922 | 3788 |
| p95 (ms) | 1,855 | 2,077 | 2,207 | 2,692 | 3,857 | 9,94 |

Sur ma machine, le p95 **double à partir de 16 clients**. Jusqu'à 8 clients, le débit suit le nombre de clients. À 32 clients, il **baisse** pendant que le p95 est multiplié par cinq. Ce qui sature, c'est le processeur : 12 threads pour 32 processus clients, MongoDB et Docker. Chaque lecture refait pourtant le même travail pour renvoyer une fiche qui n'a pas changé : c'est ce qu'un cache évite.

### Étape 3 · Durée du cache et tarif périmé (2, 5, 10, 30 s)

| Cache (s) | 2 | 5 | 10 | 30 |
| --- | --- | --- | --- | --- |
| Tarif périmé (s) | 2,0 | 5,0 | 10,1 | 28,9 |
| Lectures MongoDB par seconde | 47,4 | 20,0 | 10,0 | 3,3 |

Le tarif reste faux pendant toute la durée du cache, mais plus le cache est long, moins MongoDB travaille. Même à 2 s, seules 3,06 % des lectures vont jusqu'à MongoDB : un cache court coûte peu. **Mon choix : 30 s, avec invalidation.** Quand l'agence change un tarif, on supprime la fiche du cache, et le prix est relu dans la base au moment de confirmer. Sans invalidation, je prendrais 5 à 10 s.

### Étape 4 · Une seconde table pour « qui a consulté l'équipement 7 ? »

J'ai créé `consultations_par_equipement` (partition par équipement) avec le même flux. Elle répond en 1,109 ms, contre 40,035 ms avec `ALLOW FILTERING`, soit **36 fois plus vite**, puisqu'elle ne lit qu'une partition. L'écart grandira avec l'historique.

Le prix à payer :
- **la place** : 1,81 Mo en plus des 1,59 Mo par copie, car les données sont stockées deux fois ;
- **la double écriture** : je l'ai faite dans un lot `LOGGED`. Le débit reste à 3075 par seconde, parce que ce sont les allers-retours réseau qui limitent, mais les nœuds travaillent deux fois plus ;
- c'est à l'application de garder les deux tables d'accord.

### Étape 5 · Cypher contre SQL, équipement très loué et équipement peu loué

| Départ | Cypher 2 sauts | SQL 2 sauts | Cypher 3 sauts | SQL 3 sauts |
| --- | --- | --- | --- | --- |
| Très loué (27 clients) | 6,271 ms | 53,343 ms | 93,97 ms | 6224,102 ms |
| Peu loué (2 clients) | 3,845 ms | 51,792 ms | 26,643 ms | 912,61 ms |

À 2 sauts, SQL prend le même temps dans les deux cas : `EXPLAIN ANALYZE` montre qu'il relit toute la vue `location_client` pour le deuxième saut. Cypher ne suit que les liens trouvés. À 3 sauts, le nombre de chemins explose pour l'équipement populaire, et SQL doit construire toutes les lignes intermédiaires de ses jointures. **L'écart dépend donc de la popularité**, et ce sont justement les équipements populaires qu'on recommande.

### Étape 6 · Trois requêtes à moi : mots-clés, intention, référence exacte

Les vecteurs de mes requêtes sont calculés par `outils/vecteurs_mes_requetes.py`, avec le même modèle que les vecteurs fournis.

| Requête (bonnes réponses dans les 5 premiers) | Mots | Sens | Fusion |
| --- | --- | --- | --- |
| « tronçonneuse » | 5 | 0 | 3 |
| « enlever la mousse de la pelouse » | 0 | 0 | 0 |
| « NF-508 » | 1 | 0 | 1 |

- **Mots-clés et référence : les mots gagnent.** Le sens renvoie des débroussailleuses et des shampouineuses pour « tronçonneuse », et des références qui se ressemblent (NF-639, NF-778) pour « NF-508 ».
- **Intention : tout le monde perd.** Aucune fiche n'a les trois mots, et le sens est attiré par « pelouse » : il renvoie des tondeuses. Le premier scarificateur n'arrive qu'au rang 617, même sans index.

Je garderais la fusion : elle n'est jamais loin de la meilleure approche et ne perd pas les références. Mais le sens n'est pas magique avec un petit modèle.

### Étape 7 · Une panne du graphe de 3, 7 puis 15 locations

| Panne (locations) | 3 | 7 | 15 |
| --- | --- | --- | --- |
| Événements en attente | 3 | 7 | 15 |
| Désaccords pendant la panne | 13 | 34 | 57 |
| Rattrapage (ms) | 41,1 | 135,3 | 212,0 |

Le client ne voit jamais d'erreur, aucun événement n'est perdu, et il reste 0 désaccord après le rattrapage. Le rattrapage grandit avec la panne, à environ 14 à 19 ms par événement, traités un par un. Les désaccords augmentent plus vite que la panne, parce que `propager()` s'arrête au premier événement bloqué : les suivants n'arrivent pas non plus dans Redis ni dans Cassandra. Il faudrait suivre l'avancement base par base.

## Questions de l'étape 4

- **Avec N = 3, quels couples (R, W) garantissent de relire la dernière écriture ?** Ceux où R + W > 3 : (1, 3), (2, 2), (2, 3), (3, 1), (3, 2), (3, 3). Les nœuds lus et écrits ont alors au moins un nœud en commun. Je l'ai vu avec `ONE` / `ONE` : juste après le retour du nœud 3, une lecture n'a pas trouvé une écriture toute récente.
- **Pourquoi `QUORUM` survit-il à la panne d'un nœud, et pas `ALL` ?** `QUORUM` attend 2 copies sur 3, et il en reste 2. `ALL` attend les 3, donc il échoue dès qu'un nœud tombe.

## Questions de l'étape 7

- **Pourquoi PostgreSQL passe-t-il en premier, et pourquoi l'événement est-il écrit dans la même transaction que la réservation ?** C'est lui qui décide si la réservation existe : aucune autre base ne doit parler d'une location qu'il refuse. L'événement est dans la même transaction pour que les deux soient enregistrés ensemble ou pas du tout. Écrit juste après, un plantage entre les deux laisserait une réservation jamais propagée.
- **Pendant la panne du graphe, que voit le client avec la location directe, et avec la location fiable ? Combien de désaccords restent dans chaque cas ?** En directe, le client voit une erreur pour 7 locations pourtant passées, et 7 désaccords restent. En fiable, il ne voit aucune erreur, et il reste 0 désaccord après `propager()`.
- **Qu'est-ce qui rend chaque effet de `propager()` rejouable ? Que se passerait-il sans cela ?** Supprimer une clé déjà supprimée ne fait rien. Réécrire une ligne Cassandra de même clé la remplace. `MERGE` ne recrée pas une relation existante. Pour le classement, Redis garde la liste des réservations déjà comptées (script Lua). Sans ça, chaque rejeu compterait la location en double.
- **Que garantit la boîte d'envoi, et que ne garantit-elle pas ? Pourquoi ne pas faire une seule transaction sur les quatre bases ?** Elle garantit qu'aucune réservation n'est oubliée et que les bases finissent d'accord, mais pas tout de suite : pendant une panne, les recommandations sont en retard. Une transaction sur quatre bases n'est pas possible avec Redis, Cassandra et Neo4j. Et même si elle l'était, une panne du graphe bloquerait toutes les réservations.

## Architecture finale

Une ligne par donnée de LocaPro.

| Donnée | Base | Copies | Niveau de garantie | Mesure qui justifie ce choix |
| --- | --- | --- | --- | --- |
| Réservations et parc | PostgreSQL (fait foi), avec la boîte d'envoi | 1 (en production : une réplique synchrone) | Fort : transaction tout ou rien | 10 locations pour 10 unités (étape 1) ; 0 désaccord après la panne (étape 7) |
| Catalogue des équipements | MongoDB | 1 (en production : replica set de 3) | Atomique par document | 82,1 % de cases vides en table large (étape 1) |
| Panier | Redis, TTL de 30 min | 1, en mémoire | Faible : un panier perdu se refait | S'efface seul, n'encombre plus MongoDB (étapes 2 et 3) |
| Cache des fiches, équipements les plus loués | Redis | 1, reconstructible | À terme : retard égal à la durée du cache | p95 de 1,157 ms contre 2,494 ms (étape 3) |
| Historique de navigation | Cassandra | 3 copies sur 3 nœuds | `ONE` : perdre une page vue n'est pas grave | 413 Go par an en RAM (étape 3) ; survit à un nœud en panne (étape 4) |
| Recommandations | Neo4j, mis à jour par `propager()` | 1, reconstructible | À terme | 5,825 ms contre 99,603 ms en SQL (étape 5) |
| Recherche (mots et sens) | PostgreSQL + pgvector, fusion | Dans PostgreSQL | Approchée (rappel de 0,833) | MRR de la fusion : 1,0 / 0,88 / 0,88 (étape 6) |

**Ce qui casserait d'abord avec cent fois plus d'utilisateurs, et pourquoi :** d'abord **la propagation**. `propager()` traite les événements un par un, à environ 14 à 19 ms chacun : la file se remplirait plus vite qu'elle ne se vide, et les recommandations prendraient de plus en plus de retard. Il faudrait plusieurs propagateurs. Ensuite **PostgreSQL**, seule base qui fait foi, qui écrit sur une seule machine : les clients attendraient leur tour sur le verrou des équipements populaires. Les autres bases grandissent en ajoutant des machines.
