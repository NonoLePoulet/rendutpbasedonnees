# Rapport · Projet TP dirigé LocaPro

**Étudiant :** braun

Pour chaque étape : la mesure obtenue (reprise de `results/mesures.json`), la limite constatée, et pourquoi passer à la base suivante. Deux ou trois phrases suffisent ; c'est le raisonnement qui est évalué.

## Les sept étapes

| Étape | Base | Mesure obtenue | Limite constatée | Pourquoi passer à la suivante |
| --- | --- | --- | --- | --- |
| 1 | PostgreSQL | Réservations : 50 clients simultanés pour 10 unités donnent 10 locations confirmées, aucune surréservation, et une réservation impossible ne laisse aucune trace. Catalogue en table large : 18 colonnes d'attributs, dont 82,1 % de cases vides. Recherche à 3 critères : 4,574 ms en table large, 7,486 ms en EAV, avec 3 jointures. | PostgreSQL ne casse pas sur la vitesse (quelques millisecondes dans les deux cas), mais sur le **modèle**. En table large, la plupart des cases sont vides et chaque nouvelle famille d'équipements impose un `ALTER TABLE`. En EAV, les valeurs perdent leur type (tout est texte, d'où `valeur::int`) et chaque critère ajoute une jointure, que la base ne peut ni contrôler ni typer. | Les contraintes et la transaction « tout ou rien » restent le bon outil pour les réservations et le parc, qui restent dans PostgreSQL. Le catalogue demande un **schéma souple** : dans MongoDB, chaque équipement est un document qui porte ses propres attributs, avec leurs types. Il se lit d'un bloc, sans colonnes vides ni jointures. |
| 2 | MongoDB | Location sur 50 clients pour 10 unités : 43 locations confirmées en version naïve (lire puis écrire), exactement 10 en version atomique (`update_one` avec `parc > 0` et `$inc`). L'index `(categorie, tarif_jour, note)` sert le filtre et le tri (`LIMIT → FETCH → IXSCAN`, sans `SORT`). Lecture d'une fiche populaire : p95 de 1,794 ms avec 1 client, 4,26 ms avec 16 clients, pour 5436 lectures par seconde. | MongoDB casse sur la **latence sous forte charge**. Le p95 monte avec le nombre de clients alors que les fiches ne changent pas : chaque lecture repasse par le réseau, le serveur, l'index et la désérialisation du document pour renvoyer exactement la même fiche. Les paniers, éphémères et réécrits sans cesse, encombreraient en plus la base durable, qu'il faudrait purger à la main. | Il faut une **lecture en mémoire**. Redis garde les fiches populaires et les paniers en RAM et répond en moins d'une milliseconde. Grâce à l'expiration (TTL), il efface seul les paniers abandonnés et rafraîchit le cache. MongoDB reste la source du catalogue. |
| 3 | Redis | Avec 16 clients, la fiche lue dans Redis a un p95 de 1,157 ms (22 412 lectures/s), contre 2,494 ms (11 868 lectures/s) depuis MongoDB. Avec un cache de 10 s, un tarif baissé reste affiché à l'ancien prix pendant 9,0 s. Un événement de navigation prend 38 octets : un an d'historique ferait 413 Go. | Redis casse sur le **volume** : tout doit tenir en RAM, sur une seule machine. 413 Go ne rentrent pas dans les 8 Go de la machine Docker, et le conteneur Redis est limité à 1 Go. Le cache peut aussi afficher un prix **périmé** tant que la copie n'a pas expiré. | Redis garde le panier, le cache et le classement : des données petites et lues très souvent. L'historique, lui, ne fait que grossir. Cassandra l'écrit sur disque, le répartit sur plusieurs nœuds et le copie : quand le volume grandit, on ajoute des machines. |
| 4 | Cassandra | 100 000 pages vues écrites à 3081 par seconde, copiées sur 3 nœuds. Les 20 dernières pages d'un client se lisent en 1,656 ms. « Qui a consulté l'équipement 7 ? » est refusée, et prend 42,921 ms avec `ALLOW FILTERING`. Nœud 3 arrêté : `ONE` et `QUORUM` répondent, `ALL` échoue. | Cassandra casse sur les **relations**. Une table sert une seule requête : toute autre question est refusée ou lit toute la table. Il n'y a pas de jointure, donc « ceux qui ont loué ceci ont aussi loué » demanderait une requête par saut, ou une table de plus par question. | L'historique reste dans Cassandra. Mais les recommandations demandent de suivre des liens client → équipement → client → équipement. Dans Neo4j, suivre un lien ne coûte presque rien. |
| 5 | Neo4j | Même recommandation et mêmes 10 résultats : 5,825 ms en Cypher contre 99,603 ms en SQL à 2 sauts, 104,138 ms contre 1863,012 ms à 3 sauts. « Ponceuse pour la terrasse » : seules 21 des 50 ponceuses trouvées par le nom servent à la terrasse, et 337 équipements pour la terrasse sont introuvables. | Le graphe casse sur le **sens**. Il ne trouve que ce qui est relié ou nommé. Il ne comprend pas « pour la terrasse », et il rate les nettoyeurs haute pression, qui n'ont ni lien ni mot en commun avec la requête. | Neo4j garde les recommandations. Pour chercher par intention, il faut comparer des sens : une base vectorielle trouve les fiches les plus proches de la requête, même sans mot commun. |
| 6 | pgvector | Index HNSW en cosinus. Aucun réglage n'atteint un rappel de 0,95 : j'ai pris `ef_search` = 320 (rappel de 0,833). MRR par mots / sens / fusion : 1,0 / 0,56 / 1,0 en mots-clés, 0,62 / 0,64 / 0,88 en intention, 1,0 / 0,0 / 0,88 en référence. | pgvector casse sur l'**exactitude**. Une référence comme « KT-218 » n'a pas de sens : la recherche par le sens ne la retrouve jamais (MRR de 0,0). Sur des mots-clés, elle fait moins bien que les mots, et l'index est approché : il rate 17 % des vrais voisins. | Aucune base ne fait tout : la fusion des mots et du sens est la meilleure partout. On ne remplace plus une base par une autre, on les combine. Il reste à les faire travailler ensemble sur une même location. |
| 7 | Assemblage | Location de 2 articles : 21,014 ms en directe, 26,656 ms en fiable. Graphe en panne pendant 7 locations sur 20 : en directe, le client voit 7 erreurs et 7 désaccords restent. En fiable, il ne voit aucune erreur. Les 7 événements en attente sont rattrapés en 125,7 ms, et il reste 0 désaccord. | Aucune transaction ne couvre les quatre bases : c'est la **cohérence entre bases** qui casse. En location directe, le client voit une erreur alors que sa réservation est passée. Avec la boîte d'envoi, les bases finissent d'accord, mais pas tout de suite : pendant la panne, elles ne le sont pas. | Chaque donnée est dans sa base. PostgreSQL fait foi, et les autres bases se mettent à jour à partir de lui. Il reste à résumer ces choix dans l'architecture finale. |

**Conditions de mesure** (machine, mémoire donnée à Docker, nombre de clients simultanés, autres programmes ouverts) : PC portable AMD Ryzen 5 6600H (6 cœurs, 12 threads), 15,3 Go de RAM, Windows 11. Docker Desktop 29.9.1, avec 12 CPU et environ 7,4 Go de mémoire. 50 clients simultanés à l'étape 1. Chaque temps est la médiane de 50 exécutions de `mesurer`. Pour les montées en charge (`charge`, étape 2), chaque niveau dure 3 s, avec un processus et une connexion par client. Sous Windows, `charge` démarre ses processus en mode `spawn` plutôt que `fork`, qui n'existe pas sur ce système : c'est la correction proposée par l'enseignant, complétée par `cloudpickle` pour transmettre les fonctions du notebook aux processus. Cela change le démarrage des clients, pas les lectures mesurées. VS Code était ouvert pendant les mesures. Les étapes 3 à 7 ont été mesurées depuis WSL2 (Ubuntu, Python 3.12), sur la même machine et avec les mêmes conteneurs. `charge` y utilise `fork`, et Docker y annonce 8 Go de mémoire. Les lectures MongoDB y sont plus rapides qu'à l'étape 2 sous Windows : je ne compare donc MongoDB et le cache qu'à l'intérieur de l'étape 3. À l'étape 4, le pilote Cassandra ne joint que le nœud 1, et la panne est un arrêt du nœud 3 (`./bases.sh panne`). À l'étape 5, les conteneurs des étapes précédentes tournaient encore.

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

Pour chaque durée, j'ai mis la fiche 42 en cache, baissé son tarif dans MongoDB, puis relu la fiche jusqu'à voir le nouveau prix. J'ai aussi compté, pendant 30 s, combien de lectures des 100 fiches populaires repassaient par MongoDB.

| Cache (s) | Tarif périmé (s) | Lectures MongoDB par seconde | Échecs de cache (%) |
| --- | --- | --- | --- |
| 2 | 2,0 | 47,4 | 3,06 |
| 5 | 5,0 | 20,0 | 1,33 |
| 10 | 10,1 | 10,0 | 0,63 |
| 30 | 28,9 | 3,3 | 0,22 |

**Ce qu'on voit.** Les deux colonnes vont en sens inverse. Le tarif reste faux pendant toute la durée du cache, puisque Redis ne sait pas que MongoDB a changé. Mais plus le cache est long, moins MongoDB travaille : 47,4 lectures par seconde à 2 s, 3,3 à 30 s.

**Mon choix pour les tarifs : 30 s, avec invalidation.** Même à 2 s, seules 3,06 % des lectures vont jusqu'à MongoDB : un cache court ne coûte donc pas grand-chose. Le vrai risque, c'est d'afficher un faux prix. Donc :

- quand l'agence change un tarif, on supprime aussi la fiche du cache ;
- au moment de confirmer la location, le prix est relu dans la base, pas dans le cache.

Sans invalidation, je prendrais plutôt 5 à 10 s.

### Étape 4 · Une seconde table pour « qui a consulté l'équipement 7 ? »

J'ai créé `consultations_par_equipement` (une partition par équipement, triée par date) et je l'ai remplie avec le même flux. Elle renvoie les mêmes clients que `ALLOW FILTERING`.

| | Seconde table | `ALLOW FILTERING` |
| --- | --- | --- |
| « Qui a consulté l'équipement 7 ? » | 1,109 ms | 40,035 ms |

**Le gain.** La seconde table est 36 fois plus rapide : elle lit une seule partition, alors que `ALLOW FILTERING` lit toute la table. L'écart grandira avec l'historique, puisque la table entière grossit, pas la partition.

**Ce que ça coûte.**

- **La place** : 1,81 Mo par copie, en plus des 1,59 Mo de la première table. Les données sont stockées deux fois, donc six fois avec les 3 copies.
- **La double écriture** : chaque page vue va dans les deux tables. Je l'ai faite dans un lot `LOGGED` pour que les deux tables restent d'accord. Le débit reste à 3075 événements par seconde, contre 3081 pour une table seule, parce que sur ma machine ce sont les allers-retours réseau qui limitent. Mais les nœuds font deux fois plus de travail.
- **La cohérence** : c'est à l'application de garder les deux tables d'accord, Cassandra ne le vérifie pas.

Une table par question, ça passe pour deux ou trois questions connues à l'avance. Pour les recommandations, il en faudrait une par chemin possible.

### Étape 5 · Cypher contre SQL, équipement très loué et équipement peu loué

J'ai lancé les requêtes à 2 et 3 sauts depuis l'équipement le plus loué (18180 : 27 clients, 636 chemins à 2 sauts) et depuis un équipement peu loué (7 : 2 clients, 41 chemins).

| Départ | Cypher 2 sauts (ms) | SQL 2 sauts (ms) | Cypher 3 sauts (ms) | SQL 3 sauts (ms) |
| --- | --- | --- | --- | --- |
| Très loué (18180) | 6,271 | 53,343 | 93,97 | 6224,102 |
| Peu loué (7) | 3,845 | 51,792 | 26,643 | 912,61 |

**À 2 sauts, SQL prend le même temps dans les deux cas** (53,343 et 51,792 ms). `EXPLAIN ANALYZE` montre pourquoi : pour le deuxième saut, PostgreSQL relit toute la vue `location_client`, quel que soit l'équipement. Cypher, lui, ne suit que les liens des clients trouvés. Il va donc plus vite quand il y a moins de chemins (3,845 ms contre 6,271 ms).

**À 3 sauts, la popularité compte beaucoup.** Le nombre de chemins explose pour l'équipement populaire. Cypher passe de 26,643 à 93,97 ms. SQL passe de 912,61 à 6224,102 ms, parce qu'il doit construire toutes les lignes intermédiaires de ses jointures avant de les compter.

L'écart entre graphe et SQL dépend donc bien de la popularité. Et ce sont justement les équipements populaires qu'on recommande le plus.

### Étape 6 · Trois requêtes à moi : mots-clés, intention, référence exacte

J'ai pris trois requêtes à moi. Leurs vecteurs sont calculés par `outils/vecteurs_mes_requetes.py`, avec le même modèle que les vecteurs fournis (le script vérifie qu'il retrouve un vecteur fourni). J'ai compté les bonnes réponses dans les 5 premiers résultats. J'ai aussi regardé à quel rang la recherche par le sens exacte, sans index, place la première bonne réponse.

| Requête | Mots (/5) | Sens (/5) | Fusion (/5) | Sens exact : rang de la 1ʳᵉ bonne réponse |
| --- | --- | --- | --- | --- |
| « tronçonneuse » (mots-clés) | 5 | 0 | 3 | 1441 |
| « enlever la mousse de la pelouse » (intention) | 0 | 0 | 0 | 617 |
| « NF-508 » (référence) | 1 | 0 | 1 | 2250 |

- **« tronçonneuse » : les mots gagnent.** Le mot est dans le nom, donc 5 sur 5. Le sens renvoie des débroussailleuses, et même des shampouineuses : le modèle rapproche les mots en « -euse ». La première tronçonneuse n'arrive qu'au rang 1441.
- **« enlever la mousse de la pelouse » : tout le monde perd.** Les scarificateurs sont décrits par « aère le gazon et arrache la mousse ». Par mots, aucune fiche n'a les trois mots de la requête, donc aucun résultat. Par le sens, « pelouse » attire les tondeuses (« pour une pelouse nette »), et le premier scarificateur est au rang 617.
- **« NF-508 » : les mots gagnent.** La référence est reconnue directement, au rang 1. Le sens renvoie des références qui se ressemblent (NF-639, NF-778) : il ne sait pas ce qu'est une référence exacte.

La fusion n'est jamais loin de la meilleure approche, et elle ne perd pas les références : c'est elle que je garderais. Mais elle ne peut pas trouver une réponse qu'aucune des deux recherches ne trouve. Le sens n'est pas magique, surtout avec un petit modèle.

### Étape 7 · Une panne du graphe de 3, 7 puis 15 locations

J'ai refait le scénario de la location fiable, avec le graphe en panne pendant les 3, 7 puis 15 dernières locations sur 20. Dans les trois cas, le client ne voit aucune erreur, et il reste 0 désaccord après le rattrapage.

| Panne (locations) | Événements en attente | Désaccords pendant la panne | Rattrapage (ms) | Par événement (ms) |
| --- | --- | --- | --- | --- |
| 3 | 3 | 13 | 41,1 | 13,7 |
| 7 | 7 | 34 | 135,3 | 19,3 |
| 15 | 15 | 57 | 212,0 | 14,1 |

- **Aucun événement n'est perdu** : il y en a autant en attente que de locations pendant la panne.
- **Le rattrapage grandit avec la panne** : environ 14 à 19 ms par événement. Avec 15 locations, ça reste court (212 ms). Mais `propager()` traite les événements un par un : après une longue panne un jour chargé, la file mettrait longtemps à se vider.
- **Les désaccords augmentent plus vite que la panne** (13, 34 puis 57). C'est parce que `propager()` s'arrête au premier événement bloqué : les suivants n'arrivent pas non plus dans Redis ni dans Cassandra. Il faudrait suivre l'avancement base par base, pour qu'une panne du graphe ne retarde que le graphe.

## Questions de l'étape 4

- **Avec N = 3, quels couples (R, W) garantissent de relire la dernière écriture ?**

  Il faut R + W > 3. Les nœuds lus et les nœuds écrits ont alors au moins un nœud en commun, qui a la dernière version. Ça donne (1, 3), (2, 2), (2, 3), (3, 1), (3, 2) et (3, 3). Le plus courant est `QUORUM` / `QUORUM` (2, 2), qui supporte un nœud en panne.

  Avec `ONE` / `ONE`, ce n'est pas garanti, et je l'ai vu : juste après le retour du nœud 3, une lecture en `ONE` n'a pas trouvé une écriture toute récente. Un peu plus tard, les copies étaient de nouveau d'accord.

- **Pourquoi `QUORUM` survit-il à la panne d'un nœud, et pas `ALL` ?**

  Chaque donnée est copiée sur 3 nœuds. `QUORUM` attend 2 réponses : avec un nœud arrêté, il en reste 2, donc la lecture passe (1,803 ms). `ALL` attend les 3 réponses, donc il échoue dès qu'un nœud est arrêté (`NoHostAvailable`). Avec `ALL`, avoir des copies ne sert plus à rien en cas de panne.

## Questions de l'étape 7

- **Pourquoi PostgreSQL passe-t-il en premier, et pourquoi l'événement est-il écrit dans la même transaction que la réservation ?**

  C'est PostgreSQL qui décide si la réservation existe (contrainte sur le parc, transaction tout ou rien). Si on écrivait d'abord ailleurs, une autre base pourrait parler d'une location que PostgreSQL refuse ensuite. L'événement est dans la même transaction pour que la réservation et l'événement soient enregistrés ensemble, ou pas du tout. Si on l'écrivait juste après, un plantage entre les deux laisserait une réservation que personne ne propagerait.

- **Pendant la panne du graphe, que voit le client avec la location directe, et avec la location fiable ? Combien de désaccords restent dans chaque cas ?**

  En location directe, le client voit une erreur pour 7 locations sur 20, alors que ses réservations sont passées : il risque de réserver deux fois. Après la panne, 7 désaccords restent, et rien ne les répare. En location fiable, il ne voit aucune erreur. Il y a 34 désaccords pendant la panne, mais après `propager()` il en reste 0.

- **Qu'est-ce qui rend chaque effet de `propager()` rejouable ? Que se passerait-il sans cela ?**

  Chaque effet donne le même résultat si on le fait deux fois :

  - supprimer une fiche du cache déjà supprimée ne fait rien ;
  - dans Cassandra, réécrire une ligne avec la même clé remplace la ligne ;
  - dans le graphe, `MERGE` ne crée la relation que si elle n'existe pas encore ;
  - pour le classement, `ZINCRBY` ajouterait deux fois. Redis garde donc la liste des réservations déjà comptées, et un petit script Lua fait les deux d'un coup.

  Sans ça, chaque rejeu compterait la location en double : des relations en double dans le graphe et un classement faux. Le test le montre : en rejouant tous les événements, il reste 0 désaccord.

- **Que garantit la boîte d'envoi, et que ne garantit-elle pas ? Pourquoi ne pas faire une seule transaction sur les quatre bases ?**

  Elle garantit qu'aucune réservation n'est oubliée, et que les bases finissent par être d'accord. Elle ne garantit pas qu'elles le soient tout de suite : pendant une panne, les recommandations ignorent les nouvelles locations jusqu'au rattrapage. Et si la base ne revient pas, rien ne limite ce retard.

  Une transaction sur les quatre bases (validation à deux phases) n'est pas possible avec Redis, Cassandra et Neo4j. Et même si elle l'était, une panne du graphe bloquerait toutes les réservations. Je préfère une recommandation en retard à un site où l'on ne peut plus louer.

## Architecture finale

Une ligne par donnée de LocaPro.

| Donnée | Base | Copies | Niveau de garantie | Mesure qui justifie ce choix |
| --- | --- | --- | --- | --- |
| Réservations et parc | PostgreSQL (fait foi), avec la boîte d'envoi | 1 ; en production, une réplique synchrone | Fort : transaction tout ou rien, contrainte sur le parc | 10 locations pour 10 unités avec 50 clients (étape 1) ; 0 désaccord après la panne avec la boîte d'envoi (étape 7) |
| Catalogue des équipements | MongoDB, un document par équipement | 1 ; en production, un replica set de 3 | Atomique par document | Table large à 82,1 % de cases vides, EAV à une jointure par critère (étape 1) |
| Panier | Redis, un hash par client avec un TTL de 30 min | 1, en mémoire | Faible, et ce n'est pas grave : un panier perdu se refait | Il s'efface tout seul et n'encombre plus MongoDB (étapes 2 et 3) |
| Cache des fiches, équipements les plus loués | Redis : fiches avec un TTL de 30 s et invalidation ; classement dans un ensemble trié | 1, en mémoire, reconstructible depuis MongoDB et PostgreSQL | À terme : une fiche peut avoir le retard de la durée du cache | p95 de 1,157 ms contre 2,494 ms pour MongoDB à 16 clients (étape 3) |
| Historique de navigation | Cassandra, une table par requête | 3 copies sur 3 nœuds | Écriture et lecture en `ONE` : perdre une page vue n'est pas grave | 413 Go par an ne tiennent pas en RAM (étape 3) ; `ONE` et `QUORUM` répondent avec un nœud en panne (étape 4) |
| Recommandations | Neo4j, mis à jour par `propager()` | 1, reconstructible depuis PostgreSQL | À terme | 5,825 ms contre 99,603 ms en SQL à 2 sauts (étape 5) |
| Recherche (mots et sens) | PostgreSQL : plein texte + pgvector, avec fusion | Dans PostgreSQL | Résultats approchés (rappel de 0,833) | MRR de la fusion : 1,0 en mots-clés, 0,88 en intention, 0,88 en référence (étape 6) |

**Ce qui casserait d'abord avec cent fois plus d'utilisateurs, et pourquoi :**

D'abord **la propagation**. `propager()` traite les événements un par un, à environ 14 à 19 ms chacun (étape 7). Avec cent fois plus de locations, la file d'événements se remplirait plus vite qu'elle ne se vide. Les recommandations, le classement et l'historique auraient de plus en plus de retard. Il faudrait plusieurs propagateurs, par exemple un par base.

Ensuite **PostgreSQL**. C'est la seule base qui fait foi, et elle écrit sur une seule machine. Les équipements populaires seraient réservés par beaucoup de clients en même temps, qui attendraient leur tour sur le verrou du parc. Les autres bases grandissent plus facilement en ajoutant des machines : Cassandra, Redis en cluster, MongoDB en sharding.
