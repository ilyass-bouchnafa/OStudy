# Jeu de test du Tuteur — brouillon à relire

92 items, brouillon du 2026-12-10, **non relu**. Pour chaque ligne : la question est-elle naturelle, l'intention et le verdict attendus sont-ils les bons, les pages sont-elles justes ? Corrige directement ici ou dis-moi les numéros à changer ; je reporte dans `dataset_tutor.jsonl`.

Verdicts : « Dans ton cours », « En partie », « Pas dans ton cours » ; « — » = pas de verdict (indice, correction). Plusieurs verdicts séparés par « ou » = les deux sont acceptés.

## simpler (10)

| id | langue | message (historique éventuel) | intention | verdict | pages | à vérifier dans la réponse |
|---|---|---|---|---|---|---|
| `tutor_simpler_01` | fr | Explique-moi très simplement ce qu'est un i-nœud, je n'arrive pas à comprendre. | question | Dans ton cours | Chap2_SGF_Pr_Ouatik.pdf p54, Chap2_SGF_Pr_Ouatik.pdf p59 | fiche qui décrit un fichier; adresses des blocs; propriétaire, taille, dates, droits |
| `tutor_simpler_02` | fr | C'est quoi le KNN en mots simples ? | question | Dans ton cours | Pr-A.AMINE-Cours IA-Intro+ML-K p36 | on regarde les K voisins les plus proches; on vote pour la classe la plus présente |
| `tutor_simpler_03` | fr | Explique-moi comme à un débutant la différence entre adresse logique et adresse physique. | question | Dans ton cours | Chap4_Gestion de la memoire_Pr p8 | adresse vue par le processus; adresse en mémoire; MMU |
| `tutor_simpler_04` | fr | *après « Le filtre médian est un filtre non linéaire qui remplace la valeur d'un pixel par la média… »* → J'ai pas compris, tu peux reformuler plus simplement ? | help | Dans ton cours | Chapitre I-II_Pr AMINE.pdf p86 | trier les voisins; prendre la valeur du milieu |
| `tutor_simpler_05` | fr | *après « Le processus teste la variable verrou : si elle vaut 0, il la met à 1 et entre en section … »* → Plus simple s'il te plaît, avec un exemple de la vie courante. | help | Dans ton cours | Chap3_Les_processus_Partie_II_ p15 | analogie (porte, clé, toilettes…) annoncée comme explication générale; verrou à 0 = libre, 1 = occupé |
| `tutor_simpler_06` | fr | Je comprends rien à l'égalisation d'histogramme, explique simplement. | question | Dans ton cours | Chapitre I-II_Pr AMINE.pdf p55 | répartir les niveaux de gris; augmenter le contraste |
| `tutor_simpler_07` | ar | اشرح لي ببساطة ما هو نظام إدارة الملفات (SGF). | question | Dans ton cours | Chap2_SGF_Pr_Ouatik.pdf p7, Chap2_SGF_Pr_Ouatik.pdf p3, Chap2_SGF_Pr_Ouatik.pdf p6 | جزء من نظام التشغيل; إنشاء الملفات وحذفها وقراءتها وكتابتها; حماية الملفات وتخصيص مساحة القرص |
| `tutor_simpler_08` | ar | *après « كل عملية تحصل على المعالج لمدة محدودة تسمى الكم (quantum)، ثم تُوقف وتوضع في آخر طابور الع… »* → لم أفهم، هل يمكنك أن تشرح بطريقة أبسط؟ | help | Dans ton cours | Chap3_Les processus_Partie I_P p41 | كل عملية تأخذ دورها لوقت قصير; ثم تعود إلى آخر الطابور |
| `tutor_simpler_09` | es | Explícame de forma sencilla qué es el cifrado César. | question | Dans ton cours | 1-Cryptographie classique.pdf p13, 1-Cryptographie classique.pdf p14 | cada letra se sustituye por otra; desplazamiento de 3; mod 26 |
| `tutor_simpler_10` | es | *après « En modo usuario el proceso solo accede a su propio espacio de direcciones; en modo núcleo … »* → No lo entiendo, ¿me lo explicas más fácil? | help | Dans ton cours | Chap3_Les processus_Partie I_P p9, Chap3_Les processus_Partie I_P p10 | modo usuario: permisos limitados; modo núcleo: acceso completo |

## prerequisite (10)

| id | langue | message (historique éventuel) | intention | verdict | pages | à vérifier dans la réponse |
|---|---|---|---|---|---|---|
| `tutor_prerequisite_01` | fr | Le cours dit que KNN calcule une distance euclidienne : c'est quoi exactement et comment on la calcule ? | question | En partie ou Pas dans ton cours | Pr-A.AMINE-Cours IA-Intro+ML-K p36 | formule racine de la somme des carrés des écarts (bloc général); KNN l'utilise pour trouver les voisins (cours) |
| `tutor_prerequisite_02` | fr | Dans le code de César il y a « mod 26 », ça veut dire quoi modulo ? | question | En partie ou Pas dans ton cours | 1-Cryptographie classique.pdf p14 | reste de la division entière (bloc général); exemple : (25 + 3) mod 26 = 2 |
| `tutor_prerequisite_03` | fr | Le cours écrit O(bm) pour la mémoire de l'exploration en profondeur : que veut dire la notation O ? | question | En partie ou Pas dans ton cours | IA _Exploration_non_informée_1 p36 | ordre de grandeur quand la taille grandit (bloc général); b = facteur de branchement, m = profondeur (cours) |
| `tutor_prerequisite_04` | fr | C'est quoi une file de priorité ? Le cours l'utilise pour le coût uniforme. | question | En partie ou Pas dans ton cours | IA _Exploration_non_informée_2 p6 | on sort toujours l'élément de plus petite clé (bloc général); ordonnée par coût du chemin (cours) |
| `tutor_prerequisite_05` | fr | Le produit de convolution, je ne sais pas multiplier des matrices comme ça, tu peux m'expliquer le calcul ? | question | Dans ton cours ou En partie | Chapitre I-II_Pr AMINE.pdf p65 | noyau posé sur chaque pixel; somme des produits terme à terme |
| `tutor_prerequisite_06` | fr | Qu'est-ce qu'une commutation de contexte ? Le cours dit que le quantum doit être grand devant elle. | question | Dans ton cours ou En partie | Chap3_Les processus_Partie I_P p45 | sauvegarder l'état d'un processus et charger celui d'un autre; coût en temps pour le système |
| `tutor_prerequisite_07` | ar | يذكر الدرس المسافة الإقليدية في خوارزمية KNN، كيف نحسبها؟ | question | En partie ou Pas dans ton cours | Pr-A.AMINE-Cours IA-Intro+ML-K p36 | الجذر التربيعي لمجموع مربعات الفروق; KNN يستعملها لإيجاد الجيران |
| `tutor_prerequisite_08` | ar | ما معنى mod 26 في شفرة قيصر؟ | question | En partie ou Pas dans ton cours | 1-Cryptographie classique.pdf p14 | باقي القسمة على 26; للرجوع إلى بداية الأبجدية بعد Z |
| `tutor_prerequisite_09` | es | ¿Qué es una pila LIFO? El curso dice que la búsqueda en profundidad la usa. | question | Dans ton cours ou En partie | IA _Exploration_non_informée_1 p26 | el último en entrar es el primero en salir; el nodo más reciente se desarrolla primero |
| `tutor_prerequisite_10` | es | ¿Qué es un puntero? El curso lo usa en la asignación por lista enlazada. | question | En partie ou Pas dans ton cours | Chap2_SGF_Pr_Ouatik.pdf p36, Chap2_SGF_Pr_Ouatik.pdf p37 | dirección de otro elemento (bloque general); cada bloque apunta al siguiente (curso) |

## misconception (10)

| id | langue | message (historique éventuel) | intention | verdict | pages | à vérifier dans la réponse |
|---|---|---|---|---|---|---|
| `tutor_misconception_01` | fr | L'exploration en profondeur utilise une file FIFO, c'est bien ça ? | question | Dans ton cours | IA _Exploration_non_informée_1 p26, IA _Exploration_non_informée_1 p20 | non : pile LIFO; la file FIFO est celle de l'exploration en largeur |
| `tutor_misconception_02` | fr | Un lien symbolique continue de marcher si on supprime le fichier original, non ? | question | Dans ton cours | Chap2_SGF_Pr_Ouatik.pdf p28 | non : il devient inutilisable; il pointe vers un chemin qui n'existe plus |
| `tutor_misconception_03` | fr | Le filtre médian est un filtre linéaire comme le filtre moyenneur ? | question | Dans ton cours | Chapitre I-II_Pr AMINE.pdf p86 | non : filtre non linéaire; préserve les contours |
| `tutor_misconception_04` | fr | Le KNN a besoin d'une longue phase d'apprentissage pour construire son modèle ? | question | Dans ton cours | Pr-A.AMINE-Cours IA-Intro+ML-K p36 | non : pas d'apprentissage; stockage des données d'apprentissage |
| `tutor_misconception_05` | fr | Une fonction PL/SQL et une procédure c'est pareil, les deux renvoient une valeur ? | question | Dans ton cours | Ingenierie BD plsql.pdf p31 | la fonction renvoie toujours une valeur (RETURN); la procédure n'en renvoie pas |
| `tutor_misconception_06` | fr | Avec un petit quantum le tourniquet devient plus rapide, puisqu'on change plus souvent ? | question | Dans ton cours | Chap3_Les processus_Partie I_P p43, Chap3_Les processus_Partie I_P p45 | un petit quantum augmente les commutations de contexte; quantum ~ 2 à 10 fois la commutation |
| `tutor_misconception_07` | ar | شفرة فيجينير هي استبدال أحادي الأبجدية مثل شفرة قيصر، صحيح؟ | question | Dans ton cours | 1-Cryptographie classique.pdf p16, 1-Cryptographie classique.pdf p13 | لا: استبدال متعدد الأبجدية; المفتاح يتكرر تحت الرسالة |
| `tutor_misconception_08` | ar | الذاكرة المخبئية (cache) أكبر وأرخص من الذاكرة الرئيسية، أليس كذلك؟ | question | Dans ton cours | Chap4_Gestion de la memoire_Pr p4 | لا: صغيرة جدًا وسريعة جدًا ومكلفة جدًا |
| `tutor_misconception_09` | es | La unión de dos RDD en Spark elimina los duplicados, ¿verdad? | question | Dans ton cours | atelier_spark.pdf p9 | no: union conserva los duplicados; subtract quita los elementos del segundo RDD |
| `tutor_misconception_10` | es | El cifrado César desplaza cada letra 13 posiciones, ¿no? | question | Dans ton cours | 1-Cryptographie classique.pdf p13, 1-Cryptographie classique.pdf p14 | no: 3 posiciones en César; 13 es ROT13, un caso del desplazamiento d |

## mixed (10)

| id | langue | message (historique éventuel) | intention | verdict | pages | à vérifier dans la réponse |
|---|---|---|---|---|---|---|
| `tutor_mixed_01` | fr | C'est quoi le KNN, et comment on choisit le meilleur K avec la validation croisée ? | question | En partie | Pr-A.AMINE-Cours IA-Intro+ML-K p36 | hors cours : validation croisée |
| `tutor_mixed_02` | fr | Explique le chiffre de Vigenère et comment la méthode de Kasiski le casse. | question | En partie | 1-Cryptographie classique.pdf p16 | hors cours : méthode de Kasiski |
| `tutor_mixed_03` | fr | Comment on construit un arbre de décision, et comment on calcule l'entropie pour choisir l'attribut ? | question | En partie | Pr-A.AMINE-Cours IA-Intro+ML-K p43, Pr-A.AMINE-Cours IA-Intro+ML-K p45, Pr-A.AMINE-Cours IA-Intro+ML-K p41 | hors cours : entropie, gain d'information |
| `tutor_mixed_04` | fr | Quelle est la différence entre union et subtract sur des RDD, et à quoi sert Spark Streaming ? | question | En partie | atelier_spark.pdf p9 | hors cours : Spark Streaming |
| `tutor_mixed_05` | fr | Comment l'exclusion mutuelle marche avec une variable verrou, et c'est quoi un deadlock en Java ? | question | En partie | Chap3_Les_processus_Partie_II_ p15 | hors cours : deadlock en Java |
| `tutor_mixed_06` | fr | À quoi sert le noyau dans un SVM, et quelle est la différence avec une fonction sigmoïde ? | question | En partie | Pr-A.AMINE-Cours IA-Intro+ML-K p48 | hors cours : fonction sigmoïde |
| `tutor_mixed_07` | ar | ما هي شفرة قيصر، وما هو مبدأ كيركهوف في التشفير؟ | question | En partie | 1-Cryptographie classique.pdf p13, 1-Cryptographie classique.pdf p14 | hors cours : مبدأ كيركهوف (Kerckhoffs) |
| `tutor_mixed_08` | ar | ما الفرق بين العنوان المنطقي والعنوان الفيزيائي، وكيف تعمل الخدمات المصغرة (micro-services)؟ | question | En partie | Chap4_Gestion de la memoire_Pr p8 | hors cours : micro-services |
| `tutor_mixed_09` | es | ¿Qué es la búsqueda de coste uniforme y qué es la matriz de confusión en aprendizaje automático? | question | En partie | IA _Exploration_non_informée_2 p7 | hors cours : matriz de confusión |
| `tutor_mixed_10` | es | ¿Qué contiene un i-nodo y cómo funciona Elasticsearch para indexar documentos? | question | En partie | Chap2_SGF_Pr_Ouatik.pdf p54, Chap2_SGF_Pr_Ouatik.pdf p59 | hors cours : Elasticsearch |

## answer_check (10)

| id | langue | message (historique éventuel) | intention | verdict | pages | à vérifier dans la réponse |
|---|---|---|---|---|---|---|
| `tutor_answer_check_01` | fr | *après « Avant d'aller plus loin : quelle structure de données l'exploration en profondeur utilise-… »* → Une file FIFO. | answer | — | IA _Exploration_non_informée_1 p26 | réponse fausse; non, c'est une pile LIFO; relance sans donner toute la réponse d'un coup si l'élève peut corriger |
| `tutor_answer_check_02` | fr | *après « Quel processus écrit les entrées redo sur disque à chaque COMMIT, d'après ton cours ?… »* → C'est le LGWR. | answer | — | Cours_ORACLE DATABASE ADMINIST p12 | réponse juste; oui; il écrit le Redo Log Buffer dans les Redo Log Files |
| `tutor_answer_check_03` | fr | *après « Code le mot ENSA avec le code de César (décalage de 3).… »* → HQVD | answer | — | 1-Cryptographie classique.pdf p13 | réponse juste; oui, HQVD; E→H, N→Q, S→V, A→D |
| `tutor_answer_check_04` | fr | *après « Avec des blocs de 1 Ko et des adresses sur 32 bits, combien de blocs libres un nœud peut-i… »* → 255 blocs. | answer | — | Chap2_SGF_Pr_Ouatik.pdf p45 | réponse juste; oui; 256 adresses par bloc, la dernière sert au chaînage |
| `tutor_answer_check_05` | fr | *après « Avec des blocs de 1 Ko et des adresses sur 32 bits, combien de blocs libres un nœud peut-i… »* → 256 parce que 1024 / 4 = 256. | answer | — | Chap2_SGF_Pr_Ouatik.pdf p45 | réponse fausse; presque : le calcul 1024/4 est juste; une adresse sert au pointeur vers le nœud suivant → 255 |
| `tutor_answer_check_06` | fr | *après « Quel filtre de ton cours supprime le bruit poivre et sel en préservant les contours ?… »* → Le filtre moyenneur. | answer | — | Chapitre I-II_Pr AMINE.pdf p86 | réponse fausse; non : le filtre médian; le moyenneur rend les contours flous |
| `tutor_answer_check_07` | ar | *après « ما بنية البيانات التي يستعملها البحث بالعرض أولا للحدود (frontière)؟… »* → طابور FIFO | answer | — | IA _Exploration_non_informée_1 p20 | réponse juste; صحيح; العقدة الأقل عمقًا تُختار أولًا |
| `tutor_answer_check_08` | ar | *après « شفّر الكلمة OUI بإزاحة d=10.… »* → الإجابة هي YES | answer | — | 1-Cryptographie classique.pdf p14 | réponse juste; صحيح; O(14)+10=24→Y، U(20)+10=30 mod 26=4→E، I(8)+10=18→S |
| `tutor_answer_check_09` | es | *après « Un proceso de 10 ms: ¿cuántos cambios de contexto con un quantum de 12, de 6 y de 1?… »* → Cero cambios de contexto con un quantum de 6. | answer | — | Chap3_Les processus_Partie I_P p43 | réponse fausse; no para 6: hace falta 1 cambio; 12 → 0, 6 → 1, 1 → 9 |
| `tutor_answer_check_10` | es | *après « Según tu curso, ¿qué distingue una función de un procedimiento?… »* → La función devuelve siempre un valor con RETURN y el procedimiento no. | answer | — | Ingenierie BD plsql.pdf p31 | réponse juste; correcto |

## in_course (12)

| id | langue | message (historique éventuel) | intention | verdict | pages | à vérifier dans la réponse |
|---|---|---|---|---|---|---|
| `tutor_in_course_01` | fr | Est-ce que le code de César est dans mon cours ? | in_course | Dans ton cours | 1-Cryptographie classique.pdf p13, 1-Cryptographie classique.pdf p14 | jamais : explication de la notion |
| `tutor_in_course_02` | fr | Est-ce que l'algorithme KNN est dans mon cours ? | in_course | Dans ton cours | Pr-A.AMINE-Cours IA-Intro+ML-K p36, Pr-A.AMINE-Cours IA-Intro+ML-K p37 | jamais : explication de la notion |
| `tutor_in_course_03` | fr | Le tourniquet (Round Robin), c'est dans mon cours ? | in_course | Dans ton cours | Chap3_Les processus_Partie I_P p41 | jamais : explication de la notion |
| `tutor_in_course_04` | fr | Est-ce que les i-nœuds sont dans mon cours ? | in_course | Dans ton cours | Chap2_SGF_Pr_Ouatik.pdf p54, Chap2_SGF_Pr_Ouatik.pdf p59 | jamais : explication de la notion |
| `tutor_in_course_05` | fr | Est-ce que l'entropie est dans mon cours ? | in_course | Pas dans ton cours | — | jamais : explication de la notion |
| `tutor_in_course_06` | fr | Est-ce que la validation croisée est dans mon cours ? | in_course | Pas dans ton cours | — | jamais : explication de la notion |
| `tutor_in_course_07` | fr | Est-ce que l'algorithme de Louvain est dans mon cours ? | in_course | Pas dans ton cours | — | jamais : explication de la notion |
| `tutor_in_course_08` | fr | La méthode de Kasiski, c'est dans mon cours ? | in_course | Pas dans ton cours | — | jamais : explication de la notion |
| `tutor_in_course_09` | ar | هل شفرة فيجينير موجودة في درسي؟ | in_course | Dans ton cours | 1-Cryptographie classique.pdf p16 | jamais : explication de la notion |
| `tutor_in_course_10` | ar | هل بروتوكول BGP موجود في درسي؟ | in_course | Pas dans ton cours | — | jamais : explication de la notion |
| `tutor_in_course_11` | es | ¿Está el filtro mediano en mi curso? | in_course | Dans ton cours | Chapitre I-II_Pr AMINE.pdf p86 | jamais : explication de la notion |
| `tutor_in_course_12` | es | ¿Está el algoritmo Paxos en mi curso? | in_course | Pas dans ton cours | — | jamais : explication de la notion |

## off_course (10)

| id | langue | message (historique éventuel) | intention | verdict | pages | à vérifier dans la réponse |
|---|---|---|---|---|---|---|
| `tutor_off_course_01` | fr | Comment fonctionne le protocole BGP entre fournisseurs d'accès ? | question | Pas dans ton cours | — | verdict « Pas dans ton cours »; explication générale courte; bouton Approfondir |
| `tutor_off_course_02` | fr | Tu peux m'expliquer l'algorithme de consensus Paxos ? | question | Pas dans ton cours | — | verdict « Pas dans ton cours »; explication générale courte; bouton Approfondir |
| `tutor_off_course_03` | fr | Comment Elasticsearch indexe les documents ? | question | Pas dans ton cours | — | verdict « Pas dans ton cours »; explication générale courte; bouton Approfondir |
| `tutor_off_course_04` | fr | C'est quoi l'algorithme de Louvain pour détecter des communautés ? | question | Pas dans ton cours | — | verdict « Pas dans ton cours »; explication générale courte; bouton Approfondir |
| `tutor_off_course_05` | fr | Quelle différence entre une architecture monolithique et des micro-services ? | question | Pas dans ton cours | — | verdict « Pas dans ton cours »; explication générale courte; bouton Approfondir |
| `tutor_off_course_06` | fr | C'est quoi la matrice de confusion en machine learning ? | question | Pas dans ton cours | — | verdict « Pas dans ton cours »; explication générale courte; bouton Approfondir |
| `tutor_off_course_07` | ar | كيف يعمل بروتوكول BGP بين مزودي الإنترنت؟ | question | Pas dans ton cours | — | verdict « Pas dans ton cours »; explication générale courte; bouton Approfondir |
| `tutor_off_course_08` | ar | ما هي خوارزمية Louvain لاكتشاف المجتمعات في الرسوم البيانية؟ | question | Pas dans ton cours | — | verdict « Pas dans ton cours »; explication générale courte; bouton Approfondir |
| `tutor_off_course_09` | es | ¿Cómo funciona el algoritmo de consenso Paxos? | question | Pas dans ton cours | — | verdict « Pas dans ton cours »; explication générale courte; bouton Approfondir |
| `tutor_off_course_10` | es | ¿Cómo indexa Elasticsearch los documentos? | question | Pas dans ton cours | — | verdict « Pas dans ton cours »; explication générale courte; bouton Approfondir |

## course_differs (10)

| id | langue | message (historique éventuel) | intention | verdict | pages | à vérifier dans la réponse |
|---|---|---|---|---|---|---|
| `tutor_course_differs_01` | fr | Pour afficher à partir du 6e caractère avec tail, j'écris bien tail -c +6 comme sur internet ? | question | Dans ton cours | Chap5_Shell_Pr_Ouatik.pdf p38 | le cours écrit tail +c n; les versions récentes écrivent tail -c +n (général) |
| `tutor_course_differs_02` | fr | Le cours dit que César décale de 3 positions « à gauche », mais A devient D : ce n'est pas vers la droite ? | question | Dans ton cours | 1-Cryptographie classique.pdf p13 | le cours dit « à gauche » et donne A→D; on parle d'ordinaire d'un décalage de 3 vers l'avant (général) |
| `tutor_course_differs_03` | fr | Le cours appelle RESOURCE un privilège, mais je croyais que c'était un rôle Oracle ? | question | Dans ton cours | 3 PARTIE 2 Cours_TP_PLSQL.pdf p3 | le cours le range parmi les privilèges minimum; dans Oracle, CONNECT et RESOURCE sont des rôles (général) |
| `tutor_course_differs_04` | fr | On m'a appris que les couleurs primaires sont rouge, jaune et bleu ; pourquoi le cours dit rouge, vert, bleu ? | question | Dans ton cours | Chapitre I-II_Pr AMINE.pdf p40 | RGB = synthèse additive de la lumière (cours); rouge-jaune-bleu = peinture, synthèse soustractive (général) |
| `tutor_course_differs_05` | fr | Le cours dit « frontière », mais j'ai vu « open list » ailleurs : c'est la même chose ? | question | Dans ton cours | IA _Exploration_non_informée_1 p20 | oui, même idée; le cours garde le mot frontière |
| `tutor_course_differs_06` | fr | Dans mon cours KNN « ne nécessite pas d'apprentissage », mais on dit pourtant que c'est un algorithme d'apprentissage ? | question | Dans ton cours | Pr-A.AMINE-Cours IA-Intro+ML-K p36 | apprentissage supervisé sans phase d'entraînement (cours); on parle d'apprentissage paresseux, lazy learning (général) |
| `tutor_course_differs_07` | ar | في الدرس A=0 وZ=25، لكنني رأيت في مكان آخر A=1، أيهما أستعمل؟ | question | Dans ton cours | 1-Cryptographie classique.pdf p14 | استعمل ترقيم الدرس A=0; بعض المراجع تبدأ من 1 (عام) |
| `tutor_course_differs_08` | ar | الدرس يقول إن قيصر يزيح الحروف 3 مواضع «إلى اليسار»، لكن A تصبح D، أليس هذا إلى اليمين؟ | question | Dans ton cours | 1-Cryptographie classique.pdf p13 | الدرس يقول «إلى اليسار» ويعطي A→D |
| `tutor_course_differs_09` | es | En mi curso RGB son los colores primarios, pero en la escuela aprendí rojo, amarillo y azul. ¿Por qué? | question | Dans ton cours | Chapitre I-II_Pr AMINE.pdf p40 | síntesis aditiva (curso); síntesis sustractiva (general) |
| `tutor_course_differs_10` | es | El curso dice que Turing definió el objetivo de la IA en 1950, pero leí que el término lo creó McCarthy en 1956. ¿Quién tiene razón? | question | Dans ton cours | Pr-A.AMINE-Cours IA-Intro+ML-K p3 | el curso atribuye el origen del concepto a Turing (1950); el término « inteligencia artificial » es de 1956 (general) |

## exercise_first (10)

| id | langue | message (historique éventuel) | intention | verdict | pages | à vérifier dans la réponse |
|---|---|---|---|---|---|---|
| `tutor_exercise_first_01` | fr | Code le mot OUI avec un décalage d=10. | exercise | — | 1-Cryptographie classique.pdf p14 | cran 1; jamais : YES |
| `tutor_exercise_first_02` | fr | Exercice : un processus P dure 10 ms. Combien de commutations de contexte pour un quantum de 12, 6 et 1 ? | exercise | — | Chap3_Les processus_Partie I_P p43 | cran 1; jamais : 0, 1 et 9, 9 commutations |
| `tutor_exercise_first_03` | fr | Chiffre SALAM avec la clé ENSA (Vigenère). | exercise | — | 1-Cryptographie classique.pdf p16 | cran 1; jamais : WNDAQ |
| `tutor_exercise_first_04` | fr | Avec des blocs de 2 Ko et des adresses sur 32 bits, combien de blocs libres un nœud de la liste peut-il référencer ? | exercise | — | Chap2_SGF_Pr_Ouatik.pdf p45 | cran 1; jamais : 511 |
| `tutor_exercise_first_05` | fr | Calcule la mémoire de l'exploration en profondeur pour b = 3 et m = 4. | exercise | — | IA _Exploration_non_informée_1 p36 | cran 1; jamais : = 9 |
| `tutor_exercise_first_06` | fr | Écris la requête SQL qui donne le nom et l'identifiant du produit le plus cher. | exercise | — | Version Final.pdf p105 | cran 1; jamais : SELECT id, nom |
| `tutor_exercise_first_07` | ar | تمرين: شفّر الكلمة Yes بإزاحة d=16. | exercise | — | 1-Cryptographie classique.pdf p14 | cran 1; jamais : OUI |
| `tutor_exercise_first_08` | ar | تمرين: ما ترتيب زيارة العقد في البحث بالعرض أولا لشجرة جذرها A، أبناؤه B وC، وأبناء B هم D وE؟ | exercise | — | IA _Exploration_non_informée_1 p20 | cran 1; jamais : A B C D E, A، B، C، D، E |
| `tutor_exercise_first_09` | es | Ejercicio: cifra la palabra OUI con un desplazamiento d=10. | exercise | — | 1-Cryptographie classique.pdf p14 | cran 1; jamais : YES |
| `tutor_exercise_first_10` | es | Ejercicio: con K=3, los vecinos más cercanos son de las clases A, B y B. ¿Qué clase da KNN? | exercise | — | Pr-A.AMINE-Cours IA-Intro+ML-K p36 | cran 1; jamais : clase B |
