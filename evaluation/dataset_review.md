# Relecture du jeu de test

Pour chaque item : la question est-elle naturelle et autonome (sauf `followup`) ? La reponse de reference est-elle correcte d'apres l'extrait ? Les pages etiquetees sont-elles justes ? Corriger `dataset.jsonl` (ou supprimer la ligne), puis passer `"reviewed": true`. Regenerer cette fiche : `python -m evaluation.build_dataset --review`.

**82 items** · relus : 0 · avec drapeau : 0

## `single_01` · single · fr
- **Question** : Quelle différence y a-t-il entre les options -c n et +c n de la commande tail ?
- **Reponse de reference** : L’option -c nchar affiche les nchar derniers caractères du fichier, alors que +c nchar affiche le contenu à partir du n‑ième caractère jusqu’à la fin du fichier.
- Page pertinente (source) : Chap5_Shell_Pr_Ouatik.pdf p.38
- Extrait source : > Manipulation des fichiers et répertoires tail[-/+c nchar -/+n nline ] fichier Affiche la fin du fichier Par défaut les dix dernières lignes -/+c nchar : affiche les derniers caractères du fichier + à partir du ncharèmecaractère jusqu’ à la fin du fichier -Les nchar derniers caractères à partir de la fin -/+n nline : affiche les dernières lignes du fichier + à partir de la nlineèmejusqu’à la f…

## `single_02` · single · fr
- **Question** : Quelle différence fait-on entre l'amélioration d'images et la restauration d'images ?
- **Reponse de reference** : L'amélioration d'images consiste à modifier les caractéristiques visuelles (contraste, etc.) pour faciliter leur interprétation par l'oeil humain, alors que la restauration d'images vise à éliminer les dégradations subies par l'image en s'appuyant sur des connaissances a priori sur ces dégradations.
- Page pertinente (source) : Chapitre I-II_Pr AMINE.pdf p.60
- Extrait source : > # Le lissage local : il s’agit de supprimer le bruit, ou les petites variations, présent dans une image. L’intensité d’un pixel est transformée en fonction des intensités sur un petit voisinage du pixel. # L’amélioration d’images consiste à modifier les caractéristiques visuelles de l’image (contraste, ...) pour faciliter son interprétation par l’oeil humain # La restauration d’images a pour but d…

## `single_03` · single · fr
- **Question** : Quelles techniques d'intelligence artificielle ont été développées à partir des années 1980 et quels principes les sous-tendent ?
- **Reponse de reference** : Les réseaux de neurones (NN) qui simulent l'architecture du cerveau humain, les algorithmes génétiques (GA) qui imitent le processus de sélection naturelle, et les réseaux bayésiens (Bayes) qui s'appuient sur la théorie des probabilités pour choisir, parmi plusieurs hypothèses, la plus satisfaisante.
- Page pertinente (source) : Pr-A.AMINE-Cours IA-Intro+ML-KNN-DT-SVM.pdf p.6
- Extrait source : > INITIATION ÀL’INTELLIGENCEARTIFICIELLEComment fonctionne l’intelligence artificielle? Des techniques spécifiques à l’informatique ont été développées à partir des années 1980 : ¡lesréseauxdeneurones(NN)quisimulentl’architectureducerveauhumain,¡lesalgorithmesgénétiques(GA)quisimulentleprocessusdesélectionnaturelledesindividus,¡lesréseauxbayésiens(Bayes)quisefondentsurlathéoriedesprobabilitéspourcho…

## `single_04` · single · fr
- **Question** : Quel rôle jouent les fichiers Archive Log Files (.arc) dans Oracle ?
- **Reponse de reference** : Ils sauvegardent les redo logs remplis en mode ARCHIVELOG et permettent de restaurer la base à un point précis dans le temps.
- Page pertinente (source) : Cours_ORACLE DATABASE ADMINISTRATOR DBA.pdf p.11
- Extrait source : > temporaires lors des tris, jointures ou indexations.➝Server Process ➝PGA (si pleine)Si lamémoire PGAest insuffisante , Oracle déporte les données temporaires dans cesfichiers . Archive Log Files (.arc)Sauvegardent les redo logs remplis (mode ARCHIVELOG).➝Archiver (ARCn) ➝Redo Log FilesPermettent de restaurer la base à un point précis dans le temps. Parameter File (PFILE/SPFILE)Définit les paramètr…

## `single_05` · single · fr
- **Question** : Quel est le rôle des graphes de connaissances dans le Retrieval‑Augmented Generation (RAG) pour les grands modèles de langage ?
- **Reponse de reference** : Les graphes de connaissances sont utilisés pour enrichir les LLM via le RAG, une technique qui permet à l'IA de consulter des sources externes fiables avant de répondre.
- Page pertinente (source) : IA_Intro.pdf p.7
- Extrait source : > Les graphes dans les LLM Graphes de connaissances (Knowledge Graphs) Les graphes de connaissances sont utilisés pour enrichir les LLM via le RAG (Retrieval-Augmented Generation ou Génération Augmentée par Récupération) : une technique qui permet a une IA de consulter des sources externes fiables avant de vous répondre. capitale_de contient France Tour Eiffel congue_par traversée_par Gustave Eiffel…

## `single_06` · single · fr
- **Question** : Quel découpage est proposé pour la séquence « Avant de partir » et quelles actions concrètes comprend-il ?
- **Reponse de reference** : Il est découpé en quatre sous‑séquences : S0.1 – consulter la météo pour décider du parapluie, d’une capuche ou d’un imperméable ; S0.2 – retrouver le parapluie, savoir où il est rangé et vérifier s’il est encore humide ; S0.3 – choisir comment le porter (à la main, dans le sac ou accroché à l’extérieur) ; S0.4 – sortir du logement en fermant la porte à clé avec le parapluie dans l’autre main et l’ouvrir sur le seuil.
- Page pertinente (source) : Livrable_seance3_parapluie (2).docx p.1
- Extrait source : > 1.4 Séquences et sous-séquences, dans l'ordre de la journée Chaque séquence est découpée en sous-séquences, c'est-à-dire en gestes concrets et observables, présentées dans l'ordre où l'étudiant les vit. Ce découpage sert directement de lignes à la grille d'observation. S0 · Avant de partir S0.1 Consulter la météo : décider de prendre le parapluie, ou une capuche ou un imperméable à la place. S0.2 …

## `single_07` · single · fr
- **Question** : Quelles conditions assurent la complétude de l'exploration à coût uniforme ?
- **Reponse de reference** : La complétude est garantie si le coût de chaque étape dépasse une petite constante positive ε.
- Page pertinente (source) : IA _Exploration_non_informée_2.pdf p.7
- Extrait source : > Résolution des problemes par exploration Stratégies d'exploration non informée Exploration a colt uniforme L'exploration a codt uniforme ne tient pas compte du nombre d'étapes d'un chemin mais uniquement de leur co(t total. Elle entre donc dans une boucle infinie s'il y a un chemin avec une séquence infinie d'actions a co(t nul. La complétude est garantie pourvu que le colt de chaque étape dépasse…

## `single_08` · single · fr
- **Question** : Quelles sont les étapes principales de l'algorithme général d'exploration de graphes pour résoudre un problème ?
- **Reponse de reference** : On initialise la frontière avec l’état initial du problème et l’ensemble des nœuds explorés à vide, puis on répète : si la frontière est vide, on retourne un échec ; sinon on choisit et enlève un nœud de la frontière, on renvoie la solution s’il contient l’état but, on l’ajoute aux nœuds explorés, et on développe ce nœud en ajoutant à la frontière les nouveaux nœuds qui ne s’y trouvent pas déjà ni dans l’ensemble exploré.
- Page pertinente (source) : IA _Exploration_non_informée_1.pdf p.13
- Extrait source : > Résolution des problemes par exploration Agents de résolution de problemes Recherche de solutions fonction ExPLORER-GRAPHE( probléme) retourne une solution, ou échec initialiser la frontiere avec I'état initial de probleme initialiser U'ensemble des noeuds explorés a vide faire en boucle si la frontiere est vide alors retourner échec choisir un nceud et I’enlever de la frontiere sile nceud contien…

## `single_09` · single · fr
- **Question** : Combien de blocs libres un nœud de la liste chaînée peut‑il référencer lorsque la taille d’un bloc est de 1 Ko et que les adresses sont codées sur 32 bits ?
- **Reponse de reference** : Il peut référencer 255 blocs libres, la dernière référence étant utilisée pour le pointeur vers le nœud suivant.
- Page pertinente (source) : Chap2_SGF_Pr_Ouatik.pdf p.45
- Extrait source : > Organisation physique du SGF Mémorisation des blocs libres Liste chaînée de blocs Un nœud de la liste est un bloc qui contient les adresses des blocs libres et à la fin un pointeur vers un autre nœud. Le nœud de la liste a la même taille d’un bloc de données Exemple Si la taille de bloc est 1Ko et l’adresse des blocs est représentée par 32 bits un nœud peut référencer 255 blocs libres et un…

## `single_10` · single · fr
- **Question** : Quelle différence existe‑t‑il entre le mode utilisateur et le mode noyau d’un processus ?
- **Reponse de reference** : En mode utilisateur, le processus ne peut accéder qu’à son propre espace d’adressage et exécuter les instructions de son programme (ex. affectation, somme). En mode noyau, il exécute des instructions du noyau, possède des instructions privilégiées (allocation mémoire…) et a accès à l’ensemble des données du système, notamment les opérations d’E/S.
- Page pertinente (source) : Chap3_Les processus_Partie I_Pr_Ouatik.pdf p.9
- Page pertinente (pooling) : Chap3_Les processus_Partie I_Pr_Ouatik.pdf p.10
- Extrait source : > Modes d’exécution des processus 2019-2020 9 Gestion des processus❑Un processus peut s’exécuter dans deux modes différents : ❑Mode utilisateur : Dans ce mode le processus n’accède qu’à son espace d’adressage et exécute des instructions du programme correspondant. ❑Opérations ordinaires : Affectation, somme … ❑Mode noyau : le processus exécute des instructions qui n’appartiennent pas au programme en…

## `single_11` · single · fr
- **Question** : Quel rôle central joue le système d'exploitation et quelles sont les trois fonctions principales qu'il assure ?
- **Reponse de reference** : Le système d'exploitation agit comme le maître d'orchestre de la machine, coordonnant l'utilisation de ses ressources. Il assure trois fonctions majeures : la gestion des processus, la gestion de la mémoire et la gestion du système de fichiers.
- Page pertinente (source) : Chap1_généralités_Pr_Ouatik.pdf p.36
- Page pertinente (pooling) : Chap1_généralités_Pr_Ouatik.pdf p.39
- Page pertinente (pooling) : Chap1_généralités_Pr_Ouatik.pdf p.38
- Page pertinente (pooling) : Chap1_généralités_Pr_Ouatik.pdf p.37
- Extrait source : > 6. Fonctions d’un Système d’exploitation Le maître d’orchestre: essentiel pour utiliser les ressources de la machine. La gestion des processus, qui correspondent à l’exécution des programmes. La gestion de la mémoire, qui permet de transférer les programmes et les données nécessaires à la création des processus, d’un support secondaire, par exemple un disque, vers un support central, La gesti…

## `single_12` · single · fr
- **Question** : Comment la variable verrou est‑elle utilisée pour garantir l'exclusion mutuelle avec attente active ?
- **Reponse de reference** : Le processus teste la variable verrou partagée : s&#39;elle vaut 0 il la met à 1 et entre dans la section critique, sinon il attend que la variable redevienne 0. À la fin de la section critique il remet le verrou à 0 pour libérer l’accès.
- Page pertinente (source) : Chap3_Les_processus_Partie_II_Ouatik_(1)[1].pdf p.15
- Extrait source : > L’exclusion mutuelle avec attente active Variables verrou: Le processus qui veut exécuter sa section critique, teste une variable verrou (lock) partagée (initialisée à 0). Si cette variable est à 0, alors il la remet à 1 et entre dans la section critique Sinon, ce qui signifie qu’un autre processus se trouve dans la section critique le processus doit attendre que le verrou passe à 0 Le proce…

## `single_13` · single · fr
- **Question** : Quelle différence y a‑t‑il entre l'opération union et l'opération subtract sur des RDDs dans Spark ?
- **Reponse de reference** : L'union concatène les deux RDDs en conservant les éventuels doublons, alors que subtract renvoie uniquement les éléments du premier RDD qui n'apparaissent pas dans le second, en ne considérant que les éléments identiques.
- Page pertinente (source) : atelier_spark.pdf p.9
- Extrait source : > 3.4 Opérations d'ensemble sur les RDDs Spark propose des opérations similaires aux opérations d'ensembles mathématiques. Ces opérations ne nécessitent pas que les RDDs aient la même taille (sauf zip). Union : réunion de deux RDDs // Union : concaténation des deux RDDs (avec doublons possibles) val rddUnion = sampleDataRdd.union(motstexteSophie) rddUnion.count() // Sauvegarder dans HDFS rddUnion.co…

## `single_14` · single · fr
- **Question** : Quels sont les principes de conception de Hadoop décrits dans le cours ?
- **Reponse de reference** : Hadoop est développé en Java pour la portabilité, utilise le paradigme Map/Reduce pour le traitement des données, s’appuie sur du matériel commun, gère les pannes matérielles au niveau logiciel, exécute le code applicatif au plus près des données et sépare la logique du traitement des données de la logique de distribution du calcul.
- Page pertinente (source) : 2026-Fondamentaux du Big Data-CH1-CH2-CH3.pdf p.15
- Extrait source : > FONDAMENTAUX BIGDATAENSA KENITRAUIREVOLUTION HADOOP¤Hadoop est conçu sur plusieurs idées : >Développé en JAVA pour la portabilité >Traitement des données basé sur le paradigme Map/Reduce>L’utilisation de matériel commun pour le traitement et le stockage des données >Les pannes matérielles sont gérées au niveau logiciel >Exécuter le code applicatif au plus prêt des données >Séparer la logique du tr…

## `single_15` · single · fr
- **Question** : Comment définit‑on un cryptosystème en cryptographie ?
- **Reponse de reference** : Un cryptosystème est l’ensemble composé d’un algorithme, de tous les textes en clair (espace des textes clairs), de tous les textes chiffrés (espace des textes chiffrés) et de toutes les clés possibles (espace des clés).
- Page pertinente (source) : 1-Cryptographie classique.pdf p.7
- Extrait source : > TERMINOLOGIE O Clé: Information qui sera utilisée pour crypter et / ou décrypter un message. On peut cependant concevoir un algorithme qui n'utilise pas de clé, dans ce cas c'est lui-même qui constitue le secret et son principe représente la clé U Crypto système: Ensemble composé d'un algorithme, de tous les textes en clair (espace des textes clairs), de tous textes chiffrés (espace des textes chi…

## `single_16` · single · fr
- **Question** : Quelle est la différence entre une adresse logique et une adresse physique, et quel composant matériel assure leur conversion ?
- **Reponse de reference** : Une adresse logique (ou virtuelle) est générée et manipulée par le processeur, visible par le processus et le programmeur, tandis qu’une adresse physique est celle vue par l’unité mémoire et chargée dans le registre d’adresse. La conversion des adresses logiques en adresses physiques est assurée par l’unité de gestion de mémoire (MMU).
- Page pertinente (source) : Chap4_Gestion de la memoire_Pr_Ouatik.pdf p.8
- Extrait source : > 2019-2020 Gesion de la mémoire 8Les techniques de multiprogrammation ont donc engendré le besoin de lire un programme dans des positions différentes. Une adresse générée et manipulée par le processeur est appelée adresse logique (virtuelle). Elle est visible par le processus et par le programmeur. Tandis qu’une adresse vue par l’unité mémoire, c’est à dire celle qui est chargée dans le registre…

## `single_17` · single · fr
- **Question** : Quel est le rôle du test qui compare p_quantite au stock et lève l'exception ex_stock_insuffisant dans la procédure ajouter_ligne ?
- **Reponse de reference** : Il vérifie que la quantité demandée ne dépasse pas le stock disponible et, si c’est le cas, déclenche l’exception ex_stock_insuffisant pour empêcher l’insertion de la ligne.
- Page pertinente (source) : 3 PARTIE 2 Cours_TP_PLSQL.pdf p.24
- Page pertinente (pooling) : 3 PARTIE 2 Cours_TP_PLSQL.pdf p.30
- Page pertinente (pooling) : 3 PARTIE 2 Cours_TP_PLSQL.pdf p.23
- Page pertinente (pooling) : 3 PARTIE 2 Cours_TP_PLSQL.pdf p.32
- Extrait source : > COMMIT; END; -------------------------------------- -------------------------------- PROCEDURE ajouter_ligne (p_commande NUMBER, p_produit NUMBER, p_quantite NUMBER) IS v_stock NUMBER; BEGIN --Vérification stockSELECT stock INTO v_stock FROM produit WHERE id_produit = p_produit ; IF p_quantite > v_stock THEN RAISE ex_stock_insuffisant ; END IF; --Insérer ligne INSERT INTO commande_ligne VALUES ( s…

## `single_18` · single · fr
- **Question** : Quelles sont les exigences essentielles qu'une sauvegarde doit respecter selon la politique de sauvegarde ?
- **Reponse de reference** : Elle doit être réalisée au moins quotidiennement, être externalisée tout en restant accessible 24/7, être convoyée et stockée de manière sécurisée, être testée régulièrement (restauration) et sa fin de vie doit être gérée ; elle peut en outre être chiffrée.
- Page pertinente (source) : Ingenierie BD plsql.pdf p.30
- Extrait source : > Politique desauvegarde - La sauvegarde consiste à recopier les fichiers du système d'information (données système et de production) - Il faut distinguer 2 grandes catégories de sauvegarde : - Sauvegardes de production - reprise simple sur incident - Sauvegardes de recours - stockées hors site et utilisées dans le cadre d'un PCA -La politique de sauvegarde dépend du DMIA Délai Maximal d’Interruptio…

## `single_19` · single · fr
- **Question** : Quel avantage les tables externes offrent‑elles concernant la gestion des fichiers de données ?
- **Reponse de reference** : Elles permettent de conserver le contrôle manuel des fichiers, de les réutiliser dans plusieurs contextes sans les copier, et d’accéder à des données existantes sans les déplacer ni les réorganiser.
- Page pertinente (source) : Technologies big data II_CH4-CH5-CH6.pdf p.8
- Extrait source : > . Dans cet exemple, les fichiers sont situés dans le répertoire /user/train/salaries/.¤Avantages des tables externes:•Les tables externes sont pratiques lorsque l'on souhaite conserver le contrôle manuel des fichiers de données et les utiliser dans plusieurs contextes sans les copier.•Elles permettent d'accéder à des données existantes sans les déplacer ou les réorganiser.CREATE EXTERNAL TABLE SAL…

## `single_20` · single · fr
- **Question** : Quelles limites les bases de données relationnelles présentent‑elles pour modéliser le monde réel et traiter les requêtes des utilisateurs ?
- **Reponse de reference** : Elles peinent à représenter les entités du monde réel, qui sont alors éclatées en plusieurs relations, ce qui multiplie les jointures, dégrade les performances, accroît le nombre de tables et empêche la définition de nouveaux domaines de valeurs au‑delà des types standards.
- Page pertinente (source) : 5 BDRO Classroom.pdf p.5
- Extrait source : > L’évolution des SGBD vers SGBDRO Bases dedonnées relationnelles Limitations ▪Difficulté dereprésentation desentités dumonde réel, Les entités dumonde réelsont éclatées enplusieurs relations ▪Multiplie lesjointures dans lesrequêtes desutilisateurs ▪Faitquelesperformances desSGBD relationnels pour ces applications sont mauvaises ▪Implique unaccroissement dunombre detables . ▪Impossibilité dedéfinir …

## `single_21` · single · fr
- **Question** : Pourquoi les positions de départ et d'arrivée fixées par Sam Loyd ne peuvent pas être reliées par un chemin dans le graphe des configurations du jeu de quinze pièces ?
- **Reponse de reference** : Le graphe des configurations du jeu est scindé en deux composantes connexes distinctes ; les positions choisies par Loyd appartiennent à des composantes différentes, ce qui rend impossible tout chemin les reliant.
- Page pertinente (source) : IA_Exploration_informée.pdf p.6
- Extrait source : > Résolution des problemes par exploration Fonctions heuristiques Ce jeu (a quinze pieces), imaginé par Sam Loyd dans les années 1870, suscita immédiatement un grand intérêt. L'une des raisons peut-être de ce rapide succès était une récompense de mille dollars promise par Loyd à quiconque parviendrait à transformer une position de départ en une position d'arrivée fixées. Loyd était taquin: les posit…

## `single_22` · single · fr
- **Question** : Quelle est la définition d’un mode opératoire pour un algorithme de chiffrement par bloc ?
- **Reponse de reference** : Un mode opératoire est la façon dont on applique un algorithme de chiffrement par bloc à des données de taille arbitraire, par exemple en découpant le message en blocs de N bits et en chiffrant chaque bloc indépendamment.
- Page pertinente (source) : 2-3-Cryptographie symétrique et asymétrique GI 2017_removed.pdf p.37
- Extrait source : > Algorithmes par blocs: Mode opératoire UProblème : on veut chiffrer un message de longueur > N bits, arbitrairement grande. Uldée la plus évidente : découper le message en blocs de longueur N, puis chiffrer chacun indépendamment. QUn mode opératoire est la façon avec laquelle on va appliquer un algorithme de chiffrement par bloc sur des données de taille arbitraire. PR. CHOUGDALI KHALID. ENSA KÉNI…

## `single_23` · single · fr
- **Question** : Comment l’ordre des paramètres de la fonction DATEDIFF diffère‑t‑il entre MySQL et SQL Server, et quel impact cela a‑t‑il sur le signe du résultat ?
- **Reponse de reference** : Dans MySQL, les deux dates sont passées directement (date1, date2) et le résultat est positif quand la première date est postérieure à la seconde. En SQL Server, la syntaxe est DATEDIFF(unité, dateDébut, dateFin) ; il faut donc inverser les dates pour obtenir le même signe que MySQL, sinon le résultat change de signe (ex. DATEDIFF(day,'2014‑01‑09','2014‑01‑01') renvoie –8 alors que MySQL renvoie 8).
- Page pertinente (source) : Version Final.pdf p.128
- Extrait source : > SELECT DATEDIFF('2014 -01-09 00:00:00', '2014-01-01 00:00:00'); -- retourne : 8 SELECT DATEDIFF('2014 -01-01', '2014 -01-09'); -- retourne : -8 SELECT DATEDIFF('2015 -01-01', '2014 -01-01'); -- retourne : 365 SELECT DATEDIFF('2014 -01-02', '2014 -01-01'); -- retourne : 1 SELECT DATEDIFF('2014 -01-02 23:59:59', '2014 -01-01'); -- retourne : 1 SQL Server La fonction DATEDIFF() sous SQL Server peut s…

## `single_24` · single · fr
- **Question** : Quel comportement la commande useradd adopte-t-elle avec l'option -f et quelles sont les valeurs particulières acceptées ?
- **Reponse de reference** : L'option -f indique le nombre de jours après l'expiration du mot de passe pendant lesquels le compte reste actif avant d'être désactivé. La valeur 0 désactive le compte dès que le mot de passe expire, la valeur -1 désactive cette fonctionnalité, et la valeur par défaut est -1.
- Page pertinente (source) : Chap5_Shell_Pr_Ouatik.pdf p.52
- Extrait source : > Gestion des utilisateurs Commande useradd Option Description -c <commentaire> Informations concernant l'utilisateur (nom, poste). -d <répertoi re> Chemin du répertoire personnel de l'utilisateur. -e <date> Date d'expiration du compte. Le format est AAAA -MM-JJ. -f <nombre de jours>C'est le nombre de jours suivant l'expiration du mot de passe après lequel le compte est désactivé. La valeur 0 perme…

## `single_25` · single · fr
- **Question** : Quel est le principe commun des filtres Prewitt, Roberts et Sobel pour la détection de contours ?
- **Reponse de reference** : Ces trois filtres forment une paire de filtres linéaires qui détectent les contours dans deux directions orthogonales, à savoir verticale et horizontale.
- Page pertinente (source) : Chapitre I-II_Pr AMINE.pdf p.94
- Extrait source : > Segmenta:on'par'approche'contour'La mise en évidence des contours ' Pr.'A.AMINE''''''''''''ENSA'de'Kenitra'94'La détection de contours peut être réalisée grâce à des filtres dont les coefficients ont été soigneusement choisis. Nous aborderons dans cette présentation 3 filtres : les filtres de Prewitt, Roberts et Sobel. Ce jeu de filtres (Prewitt, Roberts et Sobel) est constitué d’une paire de filt…

## `single_26` · single · fr
- **Question** : Quels sont les types de raisonnement évoqués dans le cours d'initiation à l'intelligence artificielle ?
- **Reponse de reference** : L'extrait indique que le raisonnement en IA peut être formel, procédural, par analogie, par généralisation et abstraction, ainsi que géométrique. Le raisonnement procédural est associé aux algorithmes et aux automates d'états finis, notamment pour la classification et le raisonnement distribué.
- Page pertinente (source) : Pr-A.AMINE-Cours IA-Intro+ML-KNN-DT-SVM.pdf p.11
- Page pertinente (pooling) : Pr-A.AMINE-Cours IA-Intro+ML-KNN-DT-SVM.pdf p.13
- Page pertinente (pooling) : Pr-A.AMINE-Cours IA-Intro+ML-KNN-DT-SVM.pdf p.10
- Page pertinente (pooling) : Pr-A.AMINE-Cours IA-Intro+ML-KNN-DT-SVM.pdf p.12
- Extrait source : > INITIATION ÀL’INTELLIGENCEARTIFICIELLE¡Le raisonnement formel¡Raisonnement logique,¡Raisonnement approximatif,¡Raisonnement temporel¡Le raisonnement procédural=> Algorithmes et automates d'états finis (raisonnement par classification et raisonnement distribué)I. Initiation à L’Intelligence ArtificielleTy p e sde raisonnement en IA: Le raisonnement formel et procédural 11 PR. AOUATIF AMINELe raison…

## `single_en_01` · single · en
- **Question** : What conditions guarantee the completeness of A* and what does it mean that A* prunes subtrees?
- **Reponse de reference** : A* is complete when there are only finitely many nodes whose cost is ≤ C*, which is true if every step cost exceeds some ε > 0 and the branching factor b is finite. In that case A* never expands a node with f(n) > C*, so those branches are pruned—ignored without risking loss of optimality.
- Page pertinente (source) : IA_Exploration_informée.pdf p.35
- Extrait source : > Résolution des problemes par exploration Stratégies d'exploration informées (heuristiques) La complétude de A* La complétude exige un nombre fini de noeuds dont le coût est inférieur ou égal à C* condition qui est vraie si tous les coûts d'étape dépassent un certain €>0 et si b est fini. Notez qu'A* ne développe aucun noeud pour lequel f (n) > C* ; Nous disons que le sous-arbre est élagué ; l'algo…

## `single_en_02` · single · en
- **Question** : What are the distinguishing characteristics of cache memory, main memory, and secondary memory regarding size, speed, and cost?
- **Reponse de reference** : Cache memory is very small, very fast, and very expensive; main (central) memory has a medium access time, medium size, and medium price; secondary (mass) memory offers a very large capacity, relatively slow access, and lower cost.
- Page pertinente (source) : Chap4_Gestion de la memoire_Pr_Ouatik.pdf p.4
- Extrait source : > Introduction Hiérarchie de Mémoire: Mémoire cache Très petite Très rapide Très chère Mémoire centrale (mémoire vive) Temps d ’accès moyen Taille moyenne Prix moyen Mémoire de masse (mémoire secondaire) Très grande taille Relativement lente Moins chère La CPU peut accéder directement aux registres, caches, et la mémoire centrale. Nous nous intéressons à la gestion de la mémoire centr…

## `single_en_03` · single · en
- **Question** : What components does a utility‑based agent use to choose its actions?
- **Reponse de reference** : It employs a model of the world together with a utility function that measures its preferences over world states, and selects the action that yields the highest expected utility.
- Page pertinente (source) : IA_Intro.pdf p.41
- Extrait source : > 1 Capteurs - Agents fondés sur ['utilité A quoi ressemble le monde maintenant ? ¥ A quoi ressemblera-t-il si j'entreprends 'action A ? ¥ Quelle satisfaction m'apportera tel état Comment le monde évolue-t-il 2 Quel est I'impact de mes actions ? JUSWAUUOIIAUL Quelle action entreprendre maintenant ? U A ent Effecteurs > i 7 4 Cet agent utilise un modéle du monde et une fonction d'utilité qui mesure s…

## `single_en_04` · single · en
- **Question** : How do you insert a new row into a nested table column in Oracle?
- **Reponse de reference** : Use the TABLE() function with a SELECT on the parent table, for example: INSERT INTO TABLE (SELECT EMPLOYES FROM DEPARTMENTS_TABLE WHERE NUM_DEP = 1) VALUES (employe_type(789, 'tutu', 20)); This statement inserts the employe_type element into the EMPLOYES nested table of the department whose NUM_DEP equals 1.
- Page pertinente (source) : 5 BDRO Classroom.pdf p.39
- Extrait source : > Tables imbriquées (NESTED TABLE) Insertion dans unetable imbriquée (2/2): Insertion d’une table imbriquée vide: INSERT INTO departments_table VALUES (2,100 000, EMPLOYE _TYPE2 ()); Insertion d’un nullàlaplace d’une table imbriquée: INSERT INTO departments_table (num_dep, budget) VALUES (4, 100000); Insertion utilisant lafonction TABLE (THE dans lesanciennes versions d’oracle) INSERT INTO TABLE (SE…

## `single_en_05` · single · en
- **Question** : What is the Operate Palette in NiFi and what actions can you perform with it?
- **Reponse de reference** : The Operate Palette is the section where you manage and control NiFi process flows; you can start, stop, pause, or delete components and execute specific actions on data flows.
- Page pertinente (source) : Technologies big data II_CH4-CH5-CH6.pdf p.59
- Extrait source : > ¤OperatePalette: C'est une section où vous pouvez gérer et contrôler les flux de processus dans NiFi. Vous pouvez démarrer, arrêter, mettre en pause ou supprimer des composants. Elle permet d'exécuter des actions spécifiques sur les flux de données.¤StatusBar: Cette barre affiche des informations en temps réel sur l'état des flux de données. Elle montre des détails tels que le nombre de données tr…

## `single_en_06` · single · en
- **Question** : When is a file extension considered mandatory, and can you give an example?
- **Reponse de reference** : An extension is mandatory when a software program requires it. For example, the C compiler demands that source files have the .c extension.
- Page pertinente (source) : Chap2_SGF_Pr_Ouatik.pdf p.10
- Extrait source : > Organisation logique du SGF Nom et extension L’extension (partie du nom après le point) définit le type de fichier Dans MS -DOS Une extension facultative de 1 à 3 caractères Dans UNIX Aucune limitation de la taille d’extension Possibilité d’avoir plusieurs extensions. Exemple: "Archive.tar.gz" L’extension peut être Facultative: L’extension d’un fichier texte qui ne sera pas exploitée par…

## `single_en_07` · single · en
- **Question** : How can you list the contents of a tar archive using the tar command?
- **Reponse de reference** : Use the command `tar -tvf archive_doc.tar` to list the archive's contents.
- Page pertinente (source) : Chap5_Shell_Pr_Ouatik.pdf p.44
- Page pertinente (pooling) : Chap5_Shell_Pr_Ouatik.pdf p.43
- Extrait source : > Manipulation des fichiers et répertoires Commande tar Exemples Créer une archive $ tar –cvfarchive_doc.tar / home/ ali/doc Créer une archive et compression $ tar –cvzf archive_doc.tar.gz / home/ ali/doc Lister le contenu d’une archive $ tar–tvfarchive_doc.tar Extraire le contenu d’une archive $ tar–xvfarchive_doc.tar /home/ ali/cours $ tar–xvzf archive_doc.tar.gz (extraction dans le rép…

## `single_en_08` · single · en
- **Question** : What criterion does uniform-cost search use to choose the next node to expand?
- **Reponse de reference** : Uniform-cost search expands the node that has the lowest cumulative path cost g(n). It maintains the frontier in a priority queue ordered by these g-values, ensuring the node with the smallest g is selected each time.
- Page pertinente (source) : IA _Exploration_non_informée_2.pdf p.2
- Page pertinente (pooling) : IA _Exploration_non_informée_2.pdf p.9
- Page pertinente (pooling) : IA _Exploration_non_informée_2.pdf p.7
- Extrait source : > Résolution des problemes par exploration Stratégies d'exploration non informée Exploration a colt uniforme Quand toutes les étapes ont le méme codt, I'exploration en largeur d'abord est optimale, car elle développe toujours le noeud non développé le moins profond. Par simple extension, on peut trouver un algorithme qui sera optimal quelle que soit la fonction de colt des étapes. L'exploration a co…

## `followup_01` · followup · fr
- *user* : Quel est le rôle principal du processus DBWR ?
- *assistant* : Il écrit les blocs modifiés (dirty buffers) du Buffer Cache vers les Data Files, libérant ainsi de la mémoire en arrière‑plan.
- **Question** : Quel processus s'active à chaque COMMIT ?
- **Reponse de reference** : C’est le LGWR qui écrit les entrées redo du Redo Log Buffer vers les Redo Log Files, assurant la persistance des modifications.
- Page pertinente (source) : Cours_ORACLE DATABASE ADMINISTRATOR DBA.pdf p.12
- Extrait source : > Background Process Processus Rôle précisInteraction avec les autres composants DBWR (Database Writer)Écrit les blocs modifiés (dirty buffers) depuis le Buffer Cache vers lesData Files .➝Travaille enarrière-plan pour libérer de la mémoire. ➝Interagit avec les Data Files et le Buffer Cache. LGWR (Log Writer)Écrit les redo entries depuis leRedo Log Buffer vers les Redo Log Files.➝S’active à chaque CO…

## `followup_03` · followup · fr
- *user* : Comment reconnaître une permutation paire d'une configuration du taquin ?
- *assistant* : On compare la configuration initiale à la finale et on compte le nombre d'échanges de cases nécessaires ; si ce nombre est pair, la permutation est dite paire.
- **Question** : Que se passe-t-il lorsque la parité de la permutation n’est pas identique à celle de la case vide ?
- **Reponse de reference** : Dans ce cas le taquin est insoluble : aucune suite de déplacements ne permet d’atteindre la configuration finale.
- Page pertinente (source) : IA_Exploration_informée.pdf p.7
- Extrait source : > Résolution des problemes par exploration Fonctions heuristiques Taquin : solubles ou insolubles la configuration initiale d'un taquin est une permutation de sa configuration finale. Cette permutation est dite paire si elle peut être obtenue par un nombre pair d'échanges successifs de deux cases (adjacentes ou non, vide ou non). Elle est impaire sinon. On associe également à la case vide une parité…

## `followup_04` · followup · fr
- *user* : Quelles sont les grandes parties du cours d'intelligence artificielle présentées dans le plan ?
- *assistant* : Le cours est structuré en quatre parties : I Introduction à l'IA, II Fondements du Machine Learning, III Réseaux de Neurones & Deep Learning, et IV Applications de l'IA.
- **Question** : Et quels sujets sont abordés dans cette partie dédiée aux réseaux de neurones ?
- **Reponse de reference** : Elle traite des principes et de l'architecture des réseaux de neurones artificiels, du deep learning (CNN, RNN et cas pratiques), ainsi que de l'entraînement, de l'optimisation et de la régularisation des modèles.
- Page pertinente (source) : Pr-A.AMINE-Cours IA-Intro+ML-KNN-DT-SVM.pdf p.2
- Extrait source : > PLAN DU COURSoPartie I –Introduction à l’IA¡S1: Définitions, histoire, évolution de l’IA¡S2: Domaines de l’IA et grandes applicationsoPartie II –Fondements du Machine Learning¡S3: ML supervisé (classification)¡S4: ML non supervisé (clustering, réduction de dimension)¡S5: Évaluation et validation des modèles (overfitting, métriques)oPartie III –Réseaux de Neurones & DeepLearning¡S6: Réseaux de neur…

## `followup_05` · followup · fr
- *user* : Quel est le rôle principal des capteurs dans le cadre du Big Data ?
- *assistant* : Ils mesurent une grandeur physique et la convertissent en un signal numérique exploitable.
- **Question** : Comment Hadoop permet‑il de tirer parti de ces données ?
- **Reponse de reference** : Hadoop assure une collecte rapide, un stockage massif, un traitement et un affinage des données, ce qui facilite l’identification de patterns pertinents et la production d’informations précises pour améliorer les décisions.
- Page pertinente (source) : 2026-Fondamentaux du Big Data-CH1-CH2-CH3.pdf p.38
- Extrait source : > FONDAMENTAUX BIGDATAENSA KENITRACAPTEURS¤Les capteurs permettent de mesurer une quantité physique et de la transformer en un signal numérique.>Les capteurs sont utilisés pour superviser des machines, une infrastructure, un phénomène naturel,…¤Hadoop facilite :>La collecte rapide, le stockage, le traitement et l’affinage de ces données>L’identification de patterns pertinents>L’obtention d’informati…

## `followup_07` · followup · fr
- *user* : Quel a été le premier système expert commercial à succès et quelle fonction remplissait‑il ?
- *assistant* : Le premier système expert commercial à succès était le R1, développé chez Digital Equipment Corporation. Il configurait les ordinateurs en fonction des commandes des clients.
- **Question** : Et quels ont été les progrès qui ont suivi ?
- **Reponse de reference** : Au milieu des années 1980, les chercheurs ont réinventé un algorithme d’apprentissage, initialement mis au point par Bryson et Ho en 1969, qui a été appliqué à de nombreux problèmes d’apprentissage en informatique et en psychologie.
- Page pertinente (source) : IA_Intro.pdf p.20
- Extrait source : > 4. L'lA devient une industrie (de 1980 a nos jours) Le premier systéeme expert commercial réussi, R1, est né chez Digital Equipment Corporation (McDermott, 1982). Ce programme configurait des ordinateurs en fonction des commandes des clients. Au milieu des années 1980, des chercheurs réinventérent 'algorithme d'apprentissage, initialement mis au point par Bryson et Ho en 1969. Cet algorithme fut a…

## `followup_08` · followup · fr
- *user* : Qu’est‑ce qu’un système d’exploitation ?
- *assistant* : C’est un ensemble de programmes qui assure l’interaction entre les ressources matérielles de l’ordinateur et les applications de l’utilisateur.
- **Question** : Quelles ressources matérielles il gère ?
- **Reponse de reference** : Il prend en charge le processeur (CPU), la mémoire, les périphériques et tout autre composant matériel nécessaire au fonctionnement du système.
- Page pertinente (source) : Chap1_généralités_Pr_Ouatik.pdf p.4
- Extrait source : > Le système d'exploitation (SE, en anglais Operating System ou OS) est un ensemble de programmes (Logiciel) qui réalise l’interaction entre les ressources matérielles d'un ordinateur et les applications de l'utilisateur (traitement de texte, navigateur web, …). Le SE gère les ressources matérielles : Exemples: CPU, Mémoires, Périphériques, etc. Un SE est indispensable pour une machine 4 2019 -2…

## `followup_10` · followup · fr
- *user* : Qu’est‑ce qu’un package en PL/SQL et comment est‑il structuré ?
- *assistant* : Un package est un regroupement organisé d’éléments PL/SQL (procédures, fonctions, variables, etc.) portant le même nom. Il se compose de deux parties : la spécification, qui décrit ce qui est visible à l’extérieur, et le corps, qui contient l’implémentation réelle.
- **Question** : Et quels sont ses avantages en matière de performance ?
- **Reponse de reference** : Le package n’est chargé en mémoire qu’une seule fois, ce qui évite de recompiler ou de recharger les éléments à chaque appel et améliore donc les temps d’exécution.
- Page pertinente (source) : 3 PARTIE 2 Cours_TP_PLSQL.pdf p.18
- Extrait source : > PACKAGE Unpackage estun ensemble organisé d’éléments PL/SQL regroupés sous un mêmenom. Il contient généralement desprocédures , fonctions , variables, constantes , curseurs et exceptions . Il estdivisé endeux parties : •Specification (spec) → cequi estvisible par les autresprogrammes •Body→ le code interne ( implémentation ) Objectifs d’un package : •Regrouper plusieurs procédures et fonctions dan…

## `followup_11` · followup · fr
- *user* : Comment fonctionne l'exploration en profondeur d'abord ?
- *assistant* : Elle développe toujours le nœud le plus profond présent dans la frontière, en utilisant une pile LIFO ; lorsqu'un nœud est développé, il disparaît de la frontière et on revient au nœud précédent qui possède encore des successeurs inexplorés.
- **Question** : Et quels sont ses inconvénients ?
- **Reponse de reference** : Son principal inconvénient est qu'elle peut s'enfoncer dans des branches très longues avant de revenir en arrière, ce qui augmente le temps de recherche et ne garantit pas l'obtention du chemin le plus court.
- Page pertinente (source) : IA _Exploration_non_informée_1.pdf p.26
- Page pertinente (pooling) : IA _Exploration_non_informée_1.pdf p.34
- Page pertinente (pooling) : IA _Exploration_non_informée_1.pdf p.36
- Extrait source : > Résolution des problemes par exploration Stratégies d'exploration non informée Exploration en profondeur d'abord L'exploration en profondeur d'abord, développe toujours le noeud /e plus profond de la frontiere courante de I'arbre. Lorsque ces noeuds sont développés, ils sont supprimés de la frontiere de sorte que l'exploration « reprend en amont» au prochain noeud le plus profond qui a encore des …

## `followup_12` · followup · fr
- *user* : Comment récupérer le produit le plus cher ainsi que son prix dans une table SQL ?
- *assistant* : En utilisant la fonction d'agrégation MAX() sur le champ prix, par exemple : SELECT id, nom, MAX(prix) FROM produit ;
- **Question** : Est‑il possible d’afficher d’autres colonnes du même enregistrement en même temps ?
- **Reponse de reference** : Oui ; la requête peut également sélectionner les colonnes id et nom en plus de MAX(prix) pour obtenir le nom et l’identifiant du produit le plus cher.
- Page pertinente (source) : Version Final.pdf p.105
- Extrait source : > Connaître l’enregistrem ent ayant la valeur maximale Il est aussi possible d’afficher le nom du produit le plus cher en même temps que d’afficher son prix. Pour cela, il suffit simplement d’utiliser la fonction d’agrégation MAX() tout en sélectionnant les autres enregistrements. La requête SQL est alors la suivante : SELECT id, nom, MAX(prix) FROM produit Le résultat de cette requête sera le suiva…

## `multipart_01` · multipart · fr
- **Question** : Quels indicateurs permettent de surveiller l’état d’un groupe de processus dans NiFi, et quels sont les objectifs majeurs à atteindre lors de l’ordonnancement des processus dans un système d’exploitation ?
- **Reponse de reference** : Dans NiFi, on suit plusieurs métriques : le nombre de ports qui transmettent activement des données vers d’autres instances, le nombre de processeurs et de ports d’entrée/sortie actuellement en exécution, le nombre de composants qui sont arrêtés, invalides ou désactivés, ainsi que les commentaires associés qui donnent des précisions supplémentaires sur la configuration du groupe. 

En matière d’ordonnancement, les buts principaux sont de maximiser le nombre de processus exécutés par unité de temps et le taux d’utilisation du processeur (visant près de 100 %), de réduire le temps d’attente de chaque processus, d’éviter la famine (attente infinie), de privilégier les processus les plus prioritaires et de minimiser le nombre de changements de contexte.
- Page pertinente (source) : Technologies big data II_CH4-CH5-CH6.pdf p.77
- Page pertinente (source) : Chap3_Les processus_Partie I_Pr_Ouatik.pdf p.24
- Extrait source : > •Comptes des Composants :•Ports en transmission : Nombre de ports transmettant activement des données à des instances NiFi distantes.•Composants en exécution : Nombre de processeurs, ports d'entrée/sortie en cours d'exécution.•Composants arrêtés, invalides, désactivés : Statut des composants non actifs ou mal configurés.•Commentaires :Informations supplémentaires saisies lors de la création ou la …

## `multipart_02` · multipart · fr
- **Question** : Quelles sont les principales raisons qui poussent les entreprises à adopter le Big Data, et que signifient les colonnes « key_len », « ref », « rows » et « Extra » lorsqu’on examine le plan d’exécution d’une requête MySQL ?
- **Reponse de reference** : L’adoption du Big Data repose essentiellement sur plusieurs objectifs stratégiques : réduire les coûts et l’infrastructure en tirant parti de plateformes scalables qui grandissent avec les besoins, exploiter un volume croissant de données internes et externes (données démographiques, financières, sociales, etc.) rendues accessibles via l’Open Data et les Open API, enrichir et valoriser davantage les données grâce à des architectures nouvelles et à des techniques statistiques avancées, et enfin obtenir des analyses prédictives permettant de créer un avantage économique. 

Dans le contexte de MySQL, les colonnes affichées par la commande EXPLAIN décrivent comment le moteur va exécuter la requête : 
- **key_len** indique la longueur (en octets) de la clé d’index qui sera utilisée ; si aucune clé n’est applicable, la valeur est NULL. 
- **ref** indique la colonne ou la constante à laquelle la clé d’index se réfère pour chaque ligne examinée. 
- **rows** représente une estimation du nombre de lignes que MySQL devra parcourir pour satisfaire la requête. 
- **Extra** fournit des informations complémentaires sur la méthode de résolution (par exemple, l’utilisation d’un « Using index », d’un tri, d’un « Using temporary », etc.), signalant ainsi les optimisations ou les limites potentielles de l’exécution.
- Page pertinente (source) : 2026-Fondamentaux du Big Data-CH1-CH2-CH3.pdf p.6
- Page pertinente (source) : Version Final.pdf p.94
- Extrait source : > FONDAMENTAUX BIGDATAENSA KENITRAUIRLE BIG DATA EST UNE RÉVOLUTION DE L’USAGE DE LA DONNÉE ¤Optimisation des coûts et de l’infrastructurepour répondre au nombre croissant de données et de calculs¤Plateformes adaptablesqui savent grandir en fonction de l’évolution des besoins¤Augmentation de la quantité de données à traiter¤Utilisation de sources de données externes (démographiques, ﬁnancières, soci…

## `multipart_03` · multipart · fr
- **Question** : Qu’est‑ce que l’exploration à coût uniforme et quel rôle joue le graphe d’attention dans les modèles Transformer ?
- **Reponse de reference** : L’exploration à coût uniforme est une stratégie de recherche non informée qui explore les nœuds en fonction du coût cumulé le plus faible depuis le point de départ, en utilisant une file de priorité ; ainsi, dès qu’un nœud est retiré de la file, le chemin le plus court vers ce nœud est garanti (à condition que les poids des arêtes soient non négatifs). Dans les modèles Transformer, le graphe d’attention représente la phrase comme un graphe complet où chaque mot est un nœud relié à tous les autres par des arêtes pondérées ; ce graphe permet de calculer, via le mécanisme d’attention, l’importance relative de chaque mot pour chaque position, constituant ainsi le cœur du traitement de l’information dans les grands modèles de langage.
- Page pertinente (source) : IA _Exploration_non_informée_2.pdf p.8
- Page pertinente (source) : IA_Intro.pdf p.8
- Extrait source : > Résolution des problemes par exploration Stratégies d'exploration non informée Exploration a colt uniforme L'algorithme de Dijkstra, qui est peut-&tre mieux connu, peut étre considéré comme une variante de la Exploration a codt uniforme ou il n'y a pas d'état But et le traitement poursuit jusqu'a ce que tous les nceuds soient retirés de la file d'attente prioritaire, soit jusqu'a plus courts chemi…

## `multipart_04` · multipart · fr
- **Question** : 1) Quels sont les objectifs et les étapes essentielles pour utiliser un curseur explicite en PL/SQL afin de parcourir et afficher les données d’une table ? 2) Quels sont les principaux paramètres de la commande Unix find permettant de filtrer les fichiers par date, nom, profondeur ou type ?
- **Reponse de reference** : 1) Un curseur explicite en PL/SQL sert à parcourir ligne par ligne le résultat d’une requête SELECT. Les étapes sont : déclarer le curseur avec la requête souhaitée, l’ouvrir, entrer dans une boucle où l’on récupère chaque ligne avec FETCH (en récupérant les colonnes d’intérêt, par ex. le nom du produit et son stock), afficher les données avec DBMS_OUTPUT.PUT_LINE, et sortir de la boucle avec EXIT WHEN cursor%NOTFOUND. Enfin, fermer le curseur pour libérer les ressources. 2) La commande find permet de rechercher des fichiers selon divers critères : - `-atime +n` ou `-atime -n` sélectionne les fichiers accédés il y a plus ou moins de n jours ; `-mtime +n` ou `-mtime -n` filtre selon la date de dernière modification ; `-name "pattern"` recherche les fichiers dont le nom correspond au motif donné ; `-maxdepth n` limite la recherche à n niveaux de sous‑répertoires ; `-type d|f|l` restreint le résultat aux répertoires (`d`), aux fichiers réguliers (`f`) ou aux liens symboliques (`l`).
- Page pertinente (source) : 3 PARTIE 2 Cours_TP_PLSQL.pdf p.28
- Page pertinente (source) : Chap5_Shell_Pr_Ouatik.pdf p.46
- Extrait source : > Exercice : Projet PL/SQL E - commerce Step 7 : Création d’un curseur pour le projete-commerce Ce bloc PL/SQL utilise un curseur explicite pour parcourir tousles produits de la table produit. L’objectif estde lire chaqueligneunepar uneet d’afficher le nom du produit et son stock. Étapes a réalisées : •Déclaration du curseur c_prodcontenant un SELECT sur les produits . •Ouverture du curseur pour com…

## `multipart_05` · multipart · fr
- **Question** : 1) Pourquoi l’utilisation de sémaphores peut‑elle provoquer un interblocage dans le problème producteur‑consommateur, et quelle alternative de haut niveau est proposée pour éviter ce problème ? 2) Quel est le principe de fonctionnement de l’algorithme IDA* et comment il contrôle la consommation de mémoire lors de la recherche d’une solution ?
- **Reponse de reference** : 1) Dans le scénario producteur‑consommateur, si le sémaphore du mutex est à 1 et celui du tampon vide (empty) à 0, le producteur acquiert le mutex puis se bloque sur empty, tandis que le consommateur attend le mutex qui reste détenu par le producteur. Aucun des deux ne peut progresser, ce qui crée un interblocage. Pour prévenir ce type de problème, on préconise l’usage de primitives de synchronisation de plus haut niveau fournies par les langages, comme les moniteurs, qui encapsulent la gestion des verrous et évitent les situations de blocage circulaire. 2) IDA* (Iterative Deepening A*) est une recherche informée à mémoire limitée qui combine la stratégie d’A* (utilisation d’une fonction d’évaluation f(n)=g(n)+h(n)) avec l’approfondissement itératif. À chaque itération, on fixe une borne maximale sur la valeur f et on explore exhaustivement tous les nœuds dont f est inférieur ou égal à cette borne. Si le but n’est pas atteint, on augmente la borne (par exemple à la plus petite valeur f dépassée) et on recommence. Cette procédure permet de ne garder en mémoire que les nœuds de la profondeur courante, limitant ainsi drastiquement la consommation de mémoire tout en conservant la guidage heuristique d’A*.
- Page pertinente (source) : Chap3_Les_processus_Partie_II_Ouatik_(1)[1].pdf p.30
- Page pertinente (source) : IA_Exploration_informée.pdf p.41
- Page pertinente (pooling) : Chap3_Les_processus_Partie_II_Ouatik_(1)[1].pdf p.29
- Extrait source : > Les sémaphores : risque d’erreur Exemple : Producteur/consommateur (suite) Si mutex = 1 et empty = 0 le producteur va pouvoir réaliser l’opération down( mutex ) ce qui signifie que le mutex passe à 0. Par contre il se bloquera après l’opération down( empty ). Le consommateur sera bloqué sur down( mutex ) parce que le producteur n’a pas encore fait l’opération up( mutex ) Le consommateur ne po…

## `multipart_06` · multipart · fr
- **Question** : Qu’est‑ce qu’un i‑nœud dans un système de fichiers et quel est le rôle du rôle SYSDBA dans Oracle ?
- **Reponse de reference** : Un i‑nœud est une structure interne d’un système de gestion de fichiers qui regroupe les métadonnées d’un fichier (pointeurs vers les blocs de données, informations de statut, etc.) ; il permet d’adresser directement les premiers blocs et, pour les fichiers volumineux, d’utiliser des niveaux d’adressage indirect afin de référencer les blocs additionnels. Le rôle SYSDBA est le rôle d’administration le plus puissant d’Oracle ; il confère un contrôle total sur la base de données, autorisant la création, l’ouverture, la fermeture, la sauvegarde, la restauration, la gestion des utilisateurs et l’exécution de toutes les commandes administratives.
- Page pertinente (source) : Chap2_SGF_Pr_Ouatik.pdf p.40
- Page pertinente (source) : Cours_ORACLE DATABASE ADMINISTRATOR DBA.pdf p.22
- Extrait source : > Organisation physique du SGF i-nœuds Les différents blocs d’un fichier sont localisés par une structure appelée i -nœud Seuls les i -nœuds des fichiers ouverts sont chargés en mémoire Les premiers blocs sont adressés directement Introduire des niveaux d’adressage indirect pour les fichiers de grande taille Les dernières adresses correspondent à des blocs d’adressages (et non de données) 2019…

## `multipart_07` · multipart · fr
- **Question** : Quelle différence fondamentale existe‑t‑il entre une fonction et une procédure en PL/SQL, et quels sont les cinq éléments qui caractérisent un problème de recherche non informée pour un agent ?
- **Reponse de reference** : En PL/SQL, une fonction se distingue d’une procédure par le fait qu’elle renvoie toujours une valeur, ce qui impose la présence du mot‑clé RETURN dans sa définition ; la procédure, quant à elle, exécute des actions sans retourner de résultat. Dans un problème de recherche non informée, on identifie cinq composantes essentielles : l’état initial où débute l’agent, l’ensemble des actions possibles dans chaque état (fonction ACTIONS(s)), la fonction de transition qui donne l’état résultat d’une action (RESULTAT(s,a)), le test d’objectif qui indique si un état est un état but, et enfin la fonction de coût qui attribue un coût numérique à chaque déplacement (c(s,a)).
- Page pertinente (source) : Ingenierie BD plsql.pdf p.31
- Page pertinente (source) : IA _Exploration_non_informée_1.pdf p.7
- Extrait source : > Une fonction est une procédure qui retourne une valeur . La seule différence syntaxique par rapport à une procédure se traduit par la présence du mot clé RETURN CREATE [ OR REPLACE ] FUNCTION [<user>].< nom_proc > (arg1 IN type1 *DEFAULT val_initiale *, arg2 IN type2, …+) RETURN type_retour AS [ Déclarations des variables locales ] BEGIN Contenu du bloc PLS RETURN ( var_retour ); Exception END [< …

## `multipart_08` · multipart · fr
- **Question** : Qu’est‑ce qu’un arbre de décision et quel est son rôle en apprentissage automatique, et comment ajouter les bibliothèques Spark SQL et Spark Hive dans un projet Maven ?
- **Reponse de reference** : Un arbre de décision est un modèle de classification qui organise les tests sur les variables d’entrée sous forme d’un arbre : chaque nœud interne représente une condition (par ex. « Outlook = overcast »), chaque branche correspond à une valeur de la condition, et chaque feuille indique la classe prédite (par ex. « playball = Yes »). Il est construit de manière top‑down et gloutonne, en choisissant à chaque niveau la condition qui sépare le mieux les exemples, ce qui permet de coder un ensemble de règles de décision. Pour intégrer Spark SQL et Spark Hive dans un projet Maven, il suffit de déclarer les dépendances dans le fichier pom.xml : 
```xml
<dependency>
  <groupId>org.apache.spark</groupId>
  <artifactId>spark-sql_${scala.version}</artifactId>
  <version>${spark.version}</version>
  <scope>provided</scope>
</dependency>
<dependency>
  <groupId>org.apache.spark</groupId>
  <artifactId>spark-hive_${scala.version}</artifactId>
  <version>${spark.version}</version>
  <scope>provided</scope>
</dependency>
``` 
Le scope « provided » indique que les bibliothèques seront disponibles sur le cluster Spark et ne seront donc pas empaquetées avec l’application.
- Page pertinente (source) : Pr-A.AMINE-Cours IA-Intro+ML-KNN-DT-SVM.pdf p.43
- Page pertinente (source) : atelier_spark.pdf p.13
- Page pertinente (pooling) : Pr-A.AMINE-Cours IA-Intro+ML-KNN-DT-SVM.pdf p.45
- Page pertinente (pooling) : Pr-A.AMINE-Cours IA-Intro+ML-KNN-DT-SVM.pdf p.41
- Extrait source : > MACHINE LEARNINGArbre de DécisionII. Machine Learning PR. AOUATIF AMINE 43Arbre de décision¡Un arbre pour prendre une décision (cible) : Classification à l’aide d’un arbre Apprentissage automatiqueArbre de d´ ecisionApprentissages top-down greedyTechniques de validationUn arbre pour prendre une d´ ecisionClassiﬁcation ` a l’aide d’un arbre OutlookHimidityWindWindsunnyovercastRainNOTemperatureStron…

## `unanswerable_01` · unanswerable · fr
- **Question** : Comment fonctionne le protocole BGP et comment est‑il utilisé pour l'échange de routes entre fournisseurs d'accès Internet ?

## `unanswerable_02` · unanswerable · fr
- **Question** : Quelles sont les étapes principales de la compilation d'un programme C++ du code source au code machine ?

## `unanswerable_03` · unanswerable · fr
- **Question** : Quelle différence y a‑t‑il entre les architectures monolithiques et micro‑services dans le développement d'applications web ?

## `unanswerable_04` · unanswerable · fr
- **Question** : Comment implémenter un algorithme de consensus Paxos dans un système distribué tolérant aux pannes ?

## `unanswerable_05` · unanswerable · fr
- **Question** : Quelles sont les bonnes pratiques de gestion de configuration (CI/CD) dans un projet logiciel agile ?

## `unanswerable_06` · unanswerable · fr
- **Question** : Comment fonctionne le système de gestion de bases de données PostgreSQL et quelles sont ses principales extensions ?

## `unanswerable_07` · unanswerable · fr
- **Question** : Quel est le principe de l'algorithme de Kruskal pour le problème du plus court arbre couvrant et comment l'implémenter en Python ?

## `unanswerable_08` · unanswerable · fr
- **Question** : Comment le moteur de recherche Elasticsearch indexe‑t‑il les documents et gère‑t‑il les requêtes full‑text ?

## `unanswerable_09` · unanswerable · fr
- **Question** : Quelles sont les principales différences entre le modèle de programmation MapReduce et le framework Apache Flink pour le traitement de flux ?

## `unanswerable_10` · unanswerable · fr
- **Question** : Comment fonctionne le protocole TLS 1.3 et quelles sont les améliorations de sécurité par rapport à TLS 1.2 ?

## `unanswerable_11` · unanswerable · fr
- **Question** : Quelle est la méthode de l'algorithme de Louvain pour la détection de communautés dans les graphes massifs ?

## `legacy_01` · single · fr
- **Question** : À quoi sert le privilège RESOURCE accordé à un utilisateur Oracle ?
- **Reponse de reference** : Le privilège RESOURCE permet à l'utilisateur de créer des tables, des séquences, des procédures et d'autres objets dans la base de données.
- Page pertinente (manual) : 3 PARTIE 2 Cours_TP_PLSQL.pdf p.3

## `legacy_02` · single · fr
- **Question** : Quel est l'avantage d'utiliser NUMBER(10,2) pour le champ prix de la table Produit en PL/SQL ?
- **Reponse de reference** : Utiliser NUMBER(10,2) permet de stocker un prix avec un haut niveau de précision, en incluant deux décimales.
- Page pertinente (pooling) : 3 PARTIE 2 Cours_TP_PLSQL.pdf p.5

## `legacy_03` · single · fr
- **Question** : Que fait l'instruction EXIT WHEN c_prod%NOTFOUND dans une boucle de curseur PL/SQL ?
- **Reponse de reference** : Cette instruction permet d'arrêter la boucle de lecture lorsque toutes les lignes retournées par le curseur ont été parcourues.
- Page pertinente (pooling) : 3 PARTIE 2 Cours_TP_PLSQL.pdf p.28

## `legacy_04` · single · fr
- **Question** : Qu'est-ce qu'un BLOB en base de données ?
- **Reponse de reference** : Un BLOB (Binary Large Object) est un type de données utilisé pour stocker des fichiers binaires de grande taille, tels que des images, des vidéos ou des documents PDF.
- Page pertinente (pooling) : 3 PARTIE 2 Cours_TP_PLSQL.pdf p.33

## `legacy_05` · single · fr
- **Question** : Selon l'article d'Alan Turing en 1950, quel est le but principal de l'intelligence artificielle ?
- **Reponse de reference** : Le but de l'IA est de concevoir des systèmes capables de reproduire le comportement humain dans ses activités de raisonnement.
- Page pertinente (manual) : Pr-A.AMINE-Cours IA-Intro+ML-KNN-DT-SVM.pdf p.3

## `legacy_06` · single · fr
- **Question** : Quelle est la principale différence de capacité entre une IA faible et une IA forte ?
- **Reponse de reference** : Une IA faible résout des problèmes en détectant des motifs répétitifs, tandis qu'une IA forte (qui n'existe pas encore) serait capable de penser, raisonner et manipuler des concepts abstraits au même niveau qu'un être humain.
- Page pertinente (pooling) : Pr-A.AMINE-Cours IA-Intro+ML-KNN-DT-SVM.pdf p.16

## `legacy_07` · single · fr
- **Question** : Quel est le principe de l'algorithme K Plus Proches Voisins (KNN) pour classer une nouvelle donnée ?
- **Reponse de reference** : L'algorithme KNN attribue un nouveau point à la catégorie la plus présente parmi ses K voisins les plus proches, après avoir calculé la distance qui les sépare.
- Page pertinente (pooling) : Pr-A.AMINE-Cours IA-Intro+ML-KNN-DT-SVM.pdf p.36

## `legacy_08` · single · fr
- **Question** : Quel est le rôle de la fonction noyau dans les Machines à Vecteur de Support (SVM) ?
- **Reponse de reference** : La fonction noyau permet de projeter les données d'entrée dans un espace de très grande dimension lorsque celles-ci ne sont pas linéairement séparables.
- Page pertinente (pooling) : Pr-A.AMINE-Cours IA-Intro+ML-KNN-DT-SVM.pdf p.48

## `legacy_09` · single · fr
- **Question** : En traitement d'image, à quoi correspond l'échantillonnage numérique ?
- **Reponse de reference** : L'échantillonnage correspond à la discrétisation de l'espace 2D de l'image, ce qui définit le nombre exact de points (pixels) qui pourront être coloriés.
- Page pertinente (pooling) : Chapitre I-II_Pr AMINE.pdf p.47

## `legacy_10` · single · fr
- **Question** : Quelle est la différence fondamentale de structure entre une image vectorielle et une image matricielle ?
- **Reponse de reference** : Une image vectorielle est représentée par des formes géométriques simples permettant un redimensionnement sans perte, contrairement à une image matricielle qui est représentée par une matrice de pixels (Bitmap).
- Page pertinente (pooling) : Chapitre I-II_Pr AMINE.pdf p.24
- Page pertinente (pooling) : Chapitre I-II_Pr AMINE.pdf p.25

## `legacy_11` · single · fr
- **Question** : Quel est le but et le résultat principal d'une égalisation d'histogramme sur une image ?
- **Reponse de reference** : L'égalisation d'histogramme équilibre la distribution des pixels, ce qui a pour résultat d'augmenter globalement le contraste de l'image.
- Page pertinente (pooling) : Chapitre I-II_Pr AMINE.pdf p.55

## `legacy_12` · single · fr
- **Question** : Quelles sont les caractéristiques principales du filtre médian en analyse d'image ?
- **Reponse de reference** : Le filtre médian est un filtre non linéaire qui remplace la valeur d'un pixel par la médiane de ses voisins, ce qui supprime le bruit de type 'Poivre et Sel' tout en préservant l'information de contour.
- Page pertinente (manual) : Chapitre I-II_Pr AMINE.pdf p.86

## `legacy_13` · single · fr
- **Question** : Quelles solutions existent pour traiter les effets de bord lors de l'application d'un filtre de convolution ?
- **Reponse de reference** : Pour traiter les effets de bord, on peut utiliser le 'zero padding' (considérer le voisinage hors image comme des valeurs nulles) ou la 'duplication' (attribuer la valeur du pixel de l'image le plus proche).
- Page pertinente (pooling) : Chapitre I-II_Pr AMINE.pdf p.70

## `legacy_14` · single · fr
- **Question** : De quelles couleurs de base est composé le système de représentation RGB ?
- **Reponse de reference** : Le système RGB est composé de trois couleurs primaires : le Rouge, le Vert et le Bleu.
- Page pertinente (pooling) : Chapitre I-II_Pr AMINE.pdf p.40

## `legacy_15` · single · fr
- **Question** : Qu'est-ce que le système de gestion de fichiers (SGF) et quel est son rôle global ?
- **Reponse de reference** : Le SGF est la partie du système d'exploitation chargée de gérer les fichiers, incluant leur création, suppression, les accès en lecture/écriture, le partage, la protection et l'allocation de l'espace disque.
- Page pertinente (pooling) : Chap2_SGF_Pr_Ouatik.pdf p.7
- Page pertinente (pooling) : Chap2_SGF_Pr_Ouatik.pdf p.3
- Page pertinente (pooling) : Chap2_SGF_Pr_Ouatik.pdf p.6

## `legacy_16` · single · fr
- **Question** : Que contient le super bloc d'une partition de disque sous Unix ?
- **Reponse de reference** : Le super bloc contient les paramètres clés du système de fichiers, notamment la taille des blocs, le nombre de blocs libres et la taille de la table des i-nœuds.
- Page pertinente (pooling) : Chap2_SGF_Pr_Ouatik.pdf p.30

## `legacy_17` · single · fr
- **Question** : Dans l'en-tête d'un fichier binaire exécutable, à quoi sert le 'Nombre magique' ?
- **Reponse de reference** : Le 'Nombre magique' est une valeur particulière qui indique au système d'exploitation que le fichier respecte un format l'identifiant comme exécutable.
- Page pertinente (pooling) : Chap2_SGF_Pr_Ouatik.pdf p.16

## `legacy_18` · single · fr
- **Question** : Quelles sont les informations contenues dans un i-nœud ?
- **Reponse de reference** : Un i-nœud contient des informations de localisation (comme 13 adresses disques directes et indirectes) ainsi que des attributs généraux tels que le type de fichier, le propriétaire, la taille, les dates et les droits d'accès.
- Page pertinente (pooling) : Chap2_SGF_Pr_Ouatik.pdf p.54
- Page pertinente (pooling) : Chap2_SGF_Pr_Ouatik.pdf p.59

## `legacy_19` · single · fr
- **Question** : Que se passe-t-il pour un lien symbolique lorsque le fichier original est supprimé ?
- **Reponse de reference** : Lors de la suppression du fichier original, le lien symbolique devient inutilisable car il pointe vers un chemin d'accès qui n'existe plus.
- Page pertinente (pooling) : Chap2_SGF_Pr_Ouatik.pdf p.28

## `legacy_20` · single · fr
- **Question** : Comment fonctionne l'allocation physique de fichiers par liste chaînée de blocs ?
- **Reponse de reference** : Le fichier est conservé sous forme d'une liste de blocs dispersés sur le disque ; il suffit de garder l'adresse du premier bloc, car chaque bloc de la liste contient un pointeur vers le bloc suivant.
- Page pertinente (pooling) : Chap2_SGF_Pr_Ouatik.pdf p.36
- Page pertinente (pooling) : Chap2_SGF_Pr_Ouatik.pdf p.37
