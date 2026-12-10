# Rapport · Projet TP dirigé LocaPro

**Étudiant :** braun

Pour chaque étape : la mesure obtenue (reprise de `results/mesures.json`), la limite constatée, et pourquoi passer à la base suivante. Deux ou trois phrases suffisent ; c'est le raisonnement qui est évalué.

## Les sept étapes

| Étape | Base | Mesure obtenue | Limite constatée | Pourquoi passer à la suivante |
| --- | --- | --- | --- | --- |
| 1 | PostgreSQL | Réservations : 50 clients simultanés pour 10 unités donnent 10 locations confirmées, aucune surréservation, et une réservation impossible ne laisse aucune trace. Catalogue en table large : 18 colonnes d'attributs, dont 82,1 % de cases vides. Recherche à 3 critères : 4,574 ms en table large, 7,486 ms en EAV, avec 3 jointures. | PostgreSQL ne casse pas sur la vitesse (quelques millisecondes dans les deux cas), mais sur le **modèle**. En table large, la plupart des cases sont vides et chaque nouvelle famille d'équipements impose un `ALTER TABLE`. En EAV, les valeurs perdent leur type (tout est texte, d'où `valeur::int`) et chaque critère ajoute une jointure, que la base ne peut ni contrôler ni typer. | Les contraintes et la transaction « tout ou rien » restent le bon outil pour les réservations et le parc, qui restent dans PostgreSQL. Le catalogue demande un **schéma souple** : dans MongoDB, chaque équipement est un document qui porte ses propres attributs, avec leurs types. Il se lit d'un bloc, sans colonnes vides ni jointures. |
| 2 | MongoDB | Location sur 50 clients pour 10 unités : 43 locations confirmées en version naïve (lire puis écrire), exactement 10 en version atomique (`update_one` avec `parc > 0` et `$inc`). L'index `(categorie, tarif_jour, note)` sert le filtre et le tri (`LIMIT → FETCH → IXSCAN`, sans `SORT`). Lecture d'une fiche populaire : p95 de 1,794 ms avec 1 client, 4,26 ms avec 16 clients, pour 5436 lectures par seconde. | MongoDB casse sur la **latence sous forte charge**. Le p95 monte avec le nombre de clients alors que les fiches ne changent pas : chaque lecture repasse par le réseau, le serveur, l'index et la désérialisation du document pour renvoyer exactement la même fiche. Les paniers, éphémères et réécrits sans cesse, encombreraient en plus la base durable, qu'il faudrait purger à la main. | Il faut une **lecture en mémoire**. Redis garde les fiches populaires et les paniers en RAM et répond en moins d'une milliseconde. Grâce à l'expiration (TTL), il efface seul les paniers abandonnés et rafraîchit le cache. MongoDB reste la source du catalogue. |
| 3 | Redis | À charge égale (16 clients, un processus chacun), la fiche lue dans le cache a un p95 de 1,157 ms pour 22 412 lectures par seconde, contre 2,494 ms et 11 868 lectures par seconde depuis MongoDB : deux fois moins de latence, deux fois plus de débit. Avec un cache de 10 s, une baisse de tarif reste invisible pendant 9,0 s. Un événement de navigation prend 38 octets en mémoire : un an d'historique (30 millions de pages vues par jour) ferait 413 Go, pour une machine de 8 Go. | Redis casse sur le **volume**. Tout doit tenir en RAM, sur **une seule machine** : 413 Go par an ne tiennent ni dans les 8 Go de la machine, ni dans le `maxmemory` de 1 Go du conteneur, et l'historique ne fait que grandir. Une liste Redis ne sait en plus que lire par position, pas « les pages vues par le client 7 ». Si la machine tombe, ce qui n'a pas été sauvegardé sur disque est perdu. Enfin, le cache peut servir une donnée **périmée** : le tarif affiché reste l'ancien jusqu'à l'expiration de la copie. | Redis reste le bon outil pour les données petites, chaudes ou éphémères : panier (hash avec TTL de 30 min), cache des fiches (cache-aside avec TTL) et classement des plus loués (ensemble trié). L'historique, lui, est un **flux énorme qui s'accumule** : il faut une base qui écrit sur disque, **répartit** les données sur plusieurs nœuds et les **copie**. Avec Cassandra, le volume grandit en ajoutant des machines, et la panne d'un nœud ne bloque rien. |
| 4 | Cassandra | 100 000 pages vues écrites à 3081 événements par seconde, chacune copiée sur les 3 nœuds (facteur de copie 3). Les 20 dernières pages d'un client se lisent en 1,656 ms : une seule partition, déjà rangée de la plus récente à la plus ancienne. « Qui a consulté l'équipement 7 ? » est **refusée** sur cette table ; avec `ALLOW FILTERING`, elle lit toute la table en 42,921 ms. Nœud 3 arrêté (2 nœuds sur 3) : `ONE` répond (1,564 ms), `QUORUM` répond (1,803 ms), `ALL` échoue (`NoHostAvailable`). | Cassandra casse sur les **relations**. Une table est conçue pour **une** requête : sa clé de partition dit ce qu'on peut demander. Toute autre question est refusée, ou exige de lire toute la table (`ALLOW FILTERING`, un coût qui grandit avec l'historique). Il n'y a aucune jointure : pour « ceux qui ont loué ceci ont aussi loué », il faudrait enchaîner client → équipement → client → équipement en autant de requêtes, ou dupliquer les données dans une table par question. | L'historique reste dans Cassandra : écritures massives, réparties, copiées, qui survivent à la panne d'un nœud. Mais les recommandations demandent de **suivre des liens** sur plusieurs sauts. Dans Neo4j, chaque nœud du graphe pointe directement vers ses voisins : suivre un lien ne coûte pas une jointure ni une nouvelle table, et une recommandation à deux ou trois sauts reste rapide. |
| 5 | Neo4j | « Ceux qui ont loué ceci ont aussi loué », depuis la Ponceuse Brivio NF-508 : Cypher et SQL rendent les mêmes 10 recommandations. À 2 sauts : 5,825 ms en Cypher, 99,603 ms en SQL. À 3 sauts : 104,138 ms en Cypher, 1863,012 ms en SQL. « Ponceuse pour la terrasse » : parmi les 50 équipements dont le nom contient « ponceuse », seuls 21 servent à la terrasse, et 337 équipements pour la terrasse (des nettoyeurs haute pression) sont introuvables par le nom. | Le graphe ne casse pas sur les liens : un saut de plus ne fait que suivre les relations des nœuds déjà atteints, là où SQL refait une jointure sur toute la table (le plan montre un parcours complet de `ligne` et `reservation` dès le deuxième saut). Il casse sur le **sens**. Neo4j ne trouve que ce qui est **relié** (loué par les mêmes clients) ou **nommé** (le mot est dans le nom). Il ne comprend pas l'intention « pour la terrasse » : il renvoie des ponceuses qui n'y servent pas, et rate les nettoyeurs haute pression qui décrassent les lames, faute de lien ou de mot commun. | Neo4j garde les recommandations. Pour chercher par intention, il faut comparer des **sens** : une base vectorielle transforme chaque fiche et chaque requête en vecteur, et cherche les vecteurs les plus proches, même sans mot commun. pgvector le fait dans PostgreSQL, à côté des données. |
| 6 | pgvector | Index HNSW en distance cosinus sur 20 000 vecteurs de 384 dimensions. Aucun réglage mesuré n'atteint un rappel@10 de 0,95 : j'ai retenu le plus grand, `ef_search` = 320, avec un rappel de 0,833. Qualité (MRR) sur le jeu d'évaluation :<br>• par mots : 1,0 en mots-clés, 0,62 en intention, 1,0 en référence ;<br>• par le sens : 0,56, 0,64 et **0,0** ;<br>• par fusion (RRF) : 1,0, **0,88** et 0,88. | pgvector casse sur l'**exactitude**. Une référence comme « KT-218 » n'a pas de sens à comparer : le sens ne la retrouve jamais (MRR de 0,0). Sur des mots-clés précis, il ramène des voisins approximatifs (0,56, contre 1,0 par mots). L'index est **approché** : même à `ef_search` = 320, il manque 17 % des vrais voisins. Le sens ne gagne que sur l'intention, et de peu (0,64 contre 0,62). | Aucune base ne fait tout. Combinée par RRF avec la recherche par mots, la recherche par le sens garde le meilleur des deux : 1,0 en mots-clés, 0,88 en intention, 0,88 en référence. On ne remplace donc plus une base par une autre : on les **combine**, chaque donnée de LocaPro restant dans la base choisie pour elle. Il reste à faire travailler ensemble PostgreSQL, Redis, Cassandra et Neo4j sur une même location, sans transaction commune : c'est l'assemblage (étape 7). |
| 7 | Assemblage | | | |

**Conditions de mesure** (machine, mémoire donnée à Docker, nombre de clients simultanés, autres programmes ouverts) : PC portable AMD Ryzen 5 6600H (6 cœurs, 12 threads), 15,3 Go de RAM, Windows 11. Docker Desktop 29.9.1, avec 12 CPU et environ 7,4 Go de mémoire. 50 clients simultanés à l'étape 1. Chaque temps est la médiane de 50 exécutions de `mesurer`. Pour les montées en charge (`charge`, étape 2), chaque niveau dure 3 s, avec un processus et une connexion par client. Sous Windows, `charge` démarre ses processus en mode `spawn` plutôt que `fork`, qui n'existe pas sur ce système : c'est la correction proposée par l'enseignant, complétée par `cloudpickle` pour transmettre les fonctions du notebook aux processus. Cela change le démarrage des clients, pas les lectures mesurées. VS Code était ouvert pendant les mesures. L'étape 3 a été mesurée depuis WSL2 (Ubuntu, Python 3.12) sur la même machine, avec les mêmes conteneurs Docker : `charge` y utilise `fork`, et la machine Docker annonce 8 Go de mémoire à Redis (dont le conteneur est limité à 1 Go par `maxmemory`). Les lectures MongoDB y sont plus rapides que celles de l'étape 2 mesurées sous Windows : on ne compare donc MongoDB et le cache qu'au sein d'une même exécution. L'étape 4 a aussi été mesurée depuis WSL2. Le pilote Cassandra ne joint que le nœud 1 (127.0.0.1:9042), qui coordonne toutes les requêtes. La panne est un arrêt du nœud 3 (`./bases.sh panne`), puis `./bases.sh reparer` ; les écritures du flux se font avec 64 requêtes simultanées. L'étape 5 a été mesurée dans les mêmes conditions, avec les conteneurs des étapes précédentes encore en marche (dont les trois nœuds Cassandra), ce qui charge la mémoire de la machine Docker.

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

### Étape 4 · Une seconde table pour « qui a consulté l'équipement 7 ? »

J'ai créé `consultations_par_equipement`, partitionnée par `equipement_id`, triée par `consulte_le DESC` puis `client_id`. Je l'ai remplie avec le même flux de 100 000 pages vues. La lecture de l'équipement 7 y renvoie les mêmes clients que `ALLOW FILTERING` sur la première table (contrôle fait en `ALL`).

| | Seconde table | `ALLOW FILTERING` |
| --- | --- | --- |
| « Qui a consulté l'équipement 7 ? » (médiane) | 1,109 ms | 40,035 ms |

**Le gain.** La seconde table répond **36 fois plus vite**. Elle lit une seule partition, sur les nœuds qui la gardent. `ALLOW FILTERING` interroge, lui, toutes les partitions de tous les nœuds et jette presque toutes les lignes lues. Surtout, le gain **grandit avec l'historique**. La seconde table lit toujours une partition, quelle que soit la taille de la table. `ALLOW FILTERING` lit tout : avec un an d'historique au lieu de 100 000 pages vues, la requête passerait de quelques dizaines de millisecondes à plusieurs minutes, et finirait en dépassement de délai.

**Ce qu'elle coûte.**

| | `consultations_par_client` | `consultations_par_equipement` |
| --- | --- | --- |
| Place sur disque, par copie | 1,59 Mo | 1,81 Mo |
| Débit d'écriture du flux, seule | 3081 événements/s | 2813 événements/s |

- **La place.** Les mêmes données sont rangées deux fois : la place est plus que doublée (1,59 Mo + 1,81 Mo par copie). Avec le facteur de copie 3, chaque page vue existe donc **six fois** dans le cluster. La seconde table est un peu plus grosse. Il y a bien plus d'équipements consultés que de clients, donc elle a beaucoup plus de partitions, plus petites, et chacune paie son en-tête et son entrée d'index.
- **La double écriture.** Chaque page vue doit être écrite dans les deux tables. Je l'ai faite dans un lot `LOGGED`, pour que les deux tables restent d'accord même si le client tombe entre les deux. Le débit reste à 3075 événements par seconde, comme pour une table seule. Sur ma machine, le débit est donc limité par les allers-retours entre le client et le cluster, et non par l'écriture sur disque. Mais chaque événement produit deux lignes, et un lot `LOGGED` écrit aussi un journal de lot (batchlog) sur d'autres nœuds. Le travail des nœuds double, même si le client ne le voit pas encore.
- **La cohérence entre tables est à la charge de l'application.** Si une écriture oublie une des deux tables, elles divergent, et Cassandra ne le détecte pas.

**Bilan.** En Cassandra, chaque nouvelle question se paie en place disque et en écritures supplémentaires. C'est acceptable pour deux ou trois questions connues d'avance. Les recommandations demandent au contraire de croiser librement clients et équipements : il faudrait une table par chemin possible. C'est la limite qui justifie Neo4j.

### Étape 5 · Cypher contre SQL, équipement très loué et équipement peu loué

J'ai relancé les requêtes à 2 et 3 sauts depuis deux équipements. Le premier est le plus loué : 27 clients distincts, 636 chemins à 2 sauts. Le second est un équipement peu loué : 2 clients, 41 chemins à 2 sauts. À 2 sauts, Cypher et SQL rendent la même liste pour les deux.

| Départ | Cypher 2 sauts (ms) | SQL 2 sauts (ms) | Cypher 3 sauts (ms) | SQL 3 sauts (ms) |
| --- | --- | --- | --- | --- |
| Très loué (18180) | 6,271 | 53,343 | 93,97 | 6224,102 |
| Peu loué (7) | 3,845 | 51,792 | 26,643 | 912,61 |

**L'écart dépend de la popularité, mais seulement à partir de 3 sauts.**

- **À 2 sauts, SQL coûte le même prix quelle que soit la popularité** (53,343 ms contre 51,792 ms). `EXPLAIN ANALYZE` montre pourquoi. Le premier saut est servi par l'index sur `equipement_id`. Le second (« ce qu'ont loué ces clients ») oblige PostgreSQL à recalculer **toute** la vue `location_client` : il parcourt en entier `ligne` et `reservation`, joint, puis regroupe, avant de ne garder que les clients trouvés. Ce coût fixe écrase la différence de popularité. Cypher, lui, part d'un nœud et ne suit que ses relations : 6,271 ms pour 636 chemins, 3,845 ms pour 41. Son temps suit le nombre de chemins réellement parcourus, pas la taille de la table.
- **À 3 sauts, les deux dépendent de la popularité, mais pas au même rythme.** Le nombre de chemins se multiplie à chaque saut, d'autant plus vite que l'équipement de départ est populaire. Cypher passe de 26,643 ms à 93,97 ms. SQL passe de 912,61 ms à 6224,102 ms : il doit matérialiser toutes les lignes intermédiaires de ses quatre jointures, puis les dédoublonner (`count(DISTINCT …)`) et les trier. L'écart absolu entre graphe et SQL grandit donc avec la popularité : environ 0,9 s de plus pour l'équipement peu loué, plus de 6 s pour le très loué.

**Pourquoi.** Dans le graphe, chaque nœud garde des pointeurs directs vers ses voisins (adjacence sans index). Un saut coûte le nombre de relations à suivre depuis les nœuds atteints. En SQL, un saut est une jointure : elle se calcule sur des tables entières, ou via un index, mais les résultats intermédiaires sont matérialisés et regroupés à chaque étape. Ce sont justement les équipements populaires, ceux qu'on recommande le plus, qui font exploser ces résultats intermédiaires. Le graphe est donc le bon outil pour les recommandations.

### Étape 6 · Trois requêtes à moi : mots-clés, intention, référence exacte

J'ai choisi trois requêtes hors du jeu d'évaluation. Leurs vecteurs sont calculés par `outils/vecteurs_mes_requetes.py`, avec le même modèle que les vecteurs fournis. Le script vérifie d'abord qu'il retrouve exactement un vecteur fourni (cosinus de 1,0). Pour chaque requête et chaque approche, je compte les bonnes réponses parmi les cinq premiers résultats. J'ajoute aussi le rang de la première bonne réponse en recherche par le sens **exacte** (force brute sur les 20 000 vecteurs), pour savoir si l'échec vient de l'index approché ou du sens lui-même.

| Requête | Type | Mots (/5) | Sens (/5) | Fusion (/5) | Sens exact : rang de la 1ʳᵉ bonne réponse |
| --- | --- | --- | --- | --- | --- |
| « tronçonneuse » | mots-clés | 5 | 0 | 3 | 1441 |
| « enlever la mousse de la pelouse » | intention (scarificateur) | 0 | 0 | 0 | 617 |
| « NF-508 » | référence exacte | 1 (rang 1) | 0 | 1 (rang 1) | 2250 |

**Mots-clés : les mots gagnent.** Les cinq premiers résultats par mots sont des tronçonneuses, car le mot est dans le nom. Le sens renvoie des débroussailleuses (proches par l'usage) et des shampouineuses. Ces dernières n'ont rien à voir : le modèle découpe les mots en morceaux, et un mot isolé comme « tronçonneuse » se rapproche d'autres noms en « -euse ». La première tronçonneuse n'arrive qu'au rang 1441 en recherche exacte : c'est le sens qui échoue, pas l'index. La fusion garde les tronçonneuses trouvées par mots en tête (3 sur 5), mais y mêle des résultats du sens.

**Intention : tout le monde perd, et c'est instructif.** Les scarificateurs sont décrits par « Aère le gazon et arrache la mousse ».
- La recherche par mots exige tous les mots de la requête (`websearch_to_tsquery`). Aucune fiche ne contient à la fois « enlever », « mousse » et « pelouse » : aucun résultat.
- Le sens comprend qu'on parle de pelouse, mais renvoie des tondeuses (« pour une pelouse nette ») : le mot « pelouse », partagé, pèse plus que l'action « enlever la mousse ». Le premier scarificateur n'arrive qu'au rang 617.
- La fusion ne peut pas inventer une bonne réponse qu'aucune des deux listes ne contient.

Le sens n'est donc pas magique. Avec un petit modèle (MiniLM, 384 dimensions), il rapproche des formulations, mais il se laisse guider par les mots qu'il voit. Sur le jeu fourni, il ne fait d'ailleurs pas mieux que les mots en intention (MRR de 0,64 contre 0,62).

**Référence exacte : les mots gagnent, le sens est perdu.** « NF-508 » n'a aucun sens à comparer. La recherche par mots la reconnaît d'abord (`reference = upper(q)`) et la met au rang 1. Le sens renvoie des équipements dont la référence *ressemble* (NF-639, NF-778, NB-749) : il compare des morceaux de caractères, pas une identité, et la bonne fiche n'arrive qu'au rang 2250. La fusion la garde au rang 1, parce qu'elle est première dans la liste par mots.

**Bilan.**

| Type de requête | Approche gagnante |
| --- | --- |
| Mots-clés | Les mots |
| Référence exacte | Les mots |
| Intention | Aucune nettement dans mes essais ; le sens n'aide que si la requête reformule la description |

La **fusion** est le meilleur choix par défaut : elle n'est jamais loin de la meilleure des deux (MRR de 1,0, 0,88 et 0,88 sur le jeu fourni) et ne perd pas les références exactes. Elle ne rattrape pas une requête que les deux approches ratent : pour « enlever la mousse », il faudrait un meilleur modèle, ou des synonymes (pelouse = gazon) dans la recherche par mots.

## Questions de l'étape 4

- **Avec N = 3, quels couples (R, W) garantissent de relire la dernière écriture ?**

  Il faut **R + W > N**, soit R + W ≥ 4. Les copies lues et les copies écrites se recouvrent alors forcément sur au moins un nœud, qui a la dernière version, et Cassandra rend la version la plus récente (horodatage).

  Les couples possibles sont (1, 3), (2, 2), (2, 3), (3, 1), (3, 2) et (3, 3), soit en niveaux de cohérence : `ONE`/`ALL`, `QUORUM`/`QUORUM` et `ALL`/`ONE`. Le couple `QUORUM`/`QUORUM` est le compromis habituel : il tolère un nœud en panne aussi bien en lecture qu'en écriture.

  À l'inverse, `ONE`/`ONE` (R + W = 2) ne garantit rien, et je l'ai vu pendant l'expérience. Dans une première exécution, juste après le retour du nœud 3, une lecture en `ONE` (le niveau par défaut du pilote) n'a pas trouvé une page vue qui venait d'être écrite en `ONE` : la copie interrogée n'était pas encore à jour. Quelques dizaines de secondes plus tard, les copies concordaient (cohérence à terme). C'est pourquoi le contrôle de l'expérience est fait en `ALL`.

- **Pourquoi `QUORUM` survit-il à la panne d'un nœud, et pas `ALL` ?**

  Avec un facteur de copie de 3, chaque partition vit sur 3 nœuds (`noeuds_de` l'a montré pour les clients 1, 42 et 777). `QUORUM` attend la majorité des copies, soit ⌊3/2⌋ + 1 = 2 réponses. Avec un nœud arrêté, il reste 2 copies, ce qui suffit : la lecture a répondu en 1,803 ms. `ALL` attend les 3 copies. Le coordinateur sait que l'une d'elles est sur un nœud arrêté et refuse aussitôt la requête, qui échoue (`NoHostAvailable`).

  `QUORUM` tolère donc ⌊(N − 1)/2⌋ pannes, soit une sur trois, tout en gardant R + W > N si l'on écrit aussi en `QUORUM`. `ALL` donne la lecture la plus sûre, mais une seule panne rend la donnée illisible : il annule l'intérêt de la copie.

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
