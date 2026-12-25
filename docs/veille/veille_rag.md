# Veille — Bonnes pratiques du RAG multimodal pour MaintiDoc

## 1. Méthode

**Questions de départ.** Comment découper des manuels techniques riches en tableaux et en figures ? Faut-il combiner mots-clés et embeddings, et comment fusionner ? Comment retrouver une figure à partir d'une question en français ou d'une photo de pupitre ? Où appliquer le contrôle d'accès ? Comment mesurer la recherche avant de générer des réponses ? Comment garantir qu'une citation renvoie à la bonne page ?

**Outils.** Moteur de recherche web, documentation officielle des outils (Qdrant, Hugging Face), articles sur arXiv et dans les actes de conférences. Un assistant IA (Claude) a servi à proposer des pistes et à résumer les pages ; chaque source retenue a ensuite été ouverte pour vérifier le titre, les auteurs, la date et l'affirmation citée. Les sources non vérifiables ont été retirées.

**Période.** Du 20 novembre au 3 décembre 2026. Les sources datent de 2023 ou après, sauf quatre textes fondateurs signalés dans la liste ([S4], [S5], [S8], [S9]) parce que les outils que nous utilisons en découlent directement.

## 2. Fiches thématiques

### Fiche 1 — Découpage des documents

**Problème.** Un passage trop long dilue l'information et coûte du contexte ; trop court, il perd ce qui le rend identifiable (« ce voyant », « la valeur ci-dessus »). Un tableau coupé au milieu devient inutilisable.

**Approches courantes.** Blocs de taille fixe avec chevauchement ; découpage selon la structure (titres, paragraphes, tableaux, figures) ; ajout à chaque passage d'un court contexte sur sa place dans le document ([S1], [S2]).

**Avantages et limites.** La taille fixe est simple mais coupe les tableaux. La structure produit des unités qui ont un sens et que l'on peut citer, mais suppose un document bien balisé. Contextualiser les passages réduit les échecs de recherche de 35 % (embeddings) à 49 % (avec BM25) dans l'étude d'Anthropic [S2], au prix d'un appel à un modèle par passage.

**Pour MaintiDoc.** Découpage par structure : paragraphes regroupés sous leur rubrique (1 000 caractères au plus, soit environ 250 jetons, bien en dessous des 8 192 jetons de BGE-M3 [S6]), tableau sérialisé ligne par ligne « en-tête : valeur », figure avec sa légende et ses libellés, page entière en complément. Contexte ajouté sans modèle : chaque élément est encodé précédé de « titre — page — rubrique ». Pas de chevauchement : les unités sont autonomes, et un chevauchement créerait des doublons dans le top 5.

### Fiche 2 — Recherche hybride et fusion

**Problème.** Les embeddings retrouvent les paraphrases mais ratent les identifiants exacts ; les mots-clés font l'inverse. Or nos questions mêlent les deux (« code P-21 », « quantité de graisse »).

**Approches courantes.** BM25 seul ; dense seul ; recherche hybride avec fusion des classements, le plus souvent par Reciprocal Rank Fusion, score = Σ 1/(k + rang) avec k = 60 [S4] ; normalisation des scores (DBSF) ; reclassement par cross-encoder ([S3], [S5]).

**Avantages et limites.** BM25 reste une référence robuste hors domaine [S5]. La RRF combine des scores non comparables sans réglage et dépasse les systèmes qu'elle fusionne [S4] ; elle ne fait toutefois que reclasser les candidats trouvés par chaque canal [S3]. Les rerankers donnent les meilleurs résultats mais coûtent cher en calcul [S5].

**Pour MaintiDoc.** BM25 (accents retirés, codes conservés : « p-21 », « eq-p-002 ») + BGE-M3 [S6], fusionnés par RRF k = 60, en mesurant chaque canal seul puis fusionné comme le recommande Qdrant [S3]. Documents remplacés conservés mais pénalisés (× 0,5) et signalés. Reranker reporté en semaine 5 : hors périmètre du livrable 2 et ~30 s par question sur notre CPU.

### Fiche 3 — Recherche multimodale

**Problème.** Une question en français doit retrouver un schéma, et une photo de pupitre doit retrouver la figure du bon équipement.

**Approches courantes.** (a) Encodeur texte-image de type CLIP, appris sur 400 millions de paires image-texte [S8], avec un encodeur de texte multilingue aligné par distillation [S9] ou un modèle multilingue natif comme SigLIP [S10] ; (b) description des images par un modèle vision-langage, puis recherche textuelle ; (c) encodage direct de l'image des pages (ColPali), qui surpasse les chaînes fondées sur l'extraction de texte sur le banc ViDoRe [S7].

**Avantages et limites.** (a) Léger, fonctionne sur CPU, mais lit mal le texte des schémas. (b) Riche, mais un appel au VLM par image et des descriptions qui peuvent être inventées. (c) Le meilleur sur des documents, mais un modèle de plusieurs milliards de paramètres, irréaliste sans GPU.

**Pour MaintiDoc.** Option (a), après benchmark de deux encodeurs (CLIP multilingue et SigLIP multilingue, voir le rapport et benchmark_outils.csv). Pages, figures et photos sont indexées ; une photo jointe est comparée aux figures. Le texte lu par OCR sur les photos (plaque signalétique) est indexé avec la photo. ColPali reporté : à tester en semaine 5 si un GPU est disponible.

### Fiche 4 — Métadonnées et contrôle d'accès

**Problème.** Un technicien ne doit jamais voir un document d'un autre groupe, même indirectement : un passage interdit qui entre dans le contexte peut fuiter dans la réponse. De plus, un document récupéré peut contenir des instructions malveillantes.

**Approches courantes.** Filtrer avant la recherche (filtre sur les métadonnées dans la requête à la base vectorielle) ou après (retirer les résultats interdits) ; index séparés par groupe. Côté sécurité, traiter les contenus récupérés comme des données, appliquer le moindre privilège et l'approbation humaine des actions à risque ([S12], [S13]).

**Avantages et limites.** Filtrer après la recherche est simple mais fragile : un oubli suffit à fuir, et le top k peut être vidé. Le filtrage dans la requête est sûr et efficace si les champs filtrés sont indexés [S11]. Des index séparés multiplient le stockage. L'injection indirecte a été démontrée sur des applications réelles et brouille la frontière entre données et instructions [S13].

**Pour MaintiDoc.** Filtre MatchAny sur access_groups dans chaque requête Qdrant (texte, image, photo), BM25 calculé sur les seuls éléments autorisés, index de payload sur les champs filtrés [S11], re-contrôle de chaque résultat et de l'ouverture des images (refus générique). Métadonnées issues de l'inventaire : document, version, page, élément, type, équipements, famille, statut, groupes. Les documents piégés sont indexés comme données ; liste blanche d'outils et approbation humaine en semaine 4 [S12].

### Fiche 5 — Évaluation de la recherche

**Problème.** Sans mesure, impossible de savoir si un réglage (fusion, canal visuel) aide ou nuit ; et les erreurs de recherche se propagent à la réponse : un modèle exploite moins bien l'information placée au milieu du contexte [S14].

**Approches courantes.** Questions annotées et métriques de classement (Recall@k, MRR, nDCG) [S5] ; pour les réponses, des métriques sans annotation de référence : pertinence du contexte, fidélité, pertinence de la réponse (RAGAS [S16]) ; qualité des citations (banc ALCE [S15]).

**Avantages et limites.** Les métriques de classement sont reproductibles mais demandent un jeu annoté ; sur un petit corpus synthétique, elles saturent vite. Les évaluations par modèle passent à l'échelle mais dépendent du modèle juge.

**Pour MaintiDoc.** 38 questions annotées au niveau « document + page » (dont 8 avec photo, 4 ambiguës ou contradictoires, 4 de contrôle d'accès) ; Recall@5 et MRR@10 calculés par script pour deux configurations (texte seul, texte + images) et trois variantes d'ablation, enregistrés dans MLflow. L'évaluation des réponses et des citations viendra en semaines 3 et 5.

### Fiche 6 — Sources et citations

**Problème.** Une réponse peut citer une source qui n'existe pas, ou une source réelle qui ne soutient pas l'affirmation : même les meilleurs modèles laissent environ la moitié des réponses sans citation complète sur ELI5 [S15].

**Approches courantes.** Citations limitées aux identifiants récupérés ; vérification après génération que chaque citation existe et soutient l'affirmation ; mesure de fidélité au contexte [S16].

**Avantages et limites.** Restreindre aux identifiants récupérés élimine les citations inventées, mais pas les citations hors sujet ; la vérification ajoute un appel au modèle.

**Pour MaintiDoc.** Dès la semaine 2, chaque élément porte un identifiant stable et citable (document_id, version, page, element_id) et chaque figure garde l'image de sa page d'origine. Vérification des citations en semaine 3.

## 3. Tableau de synthèse

| Bonne pratique | Sources | Décision | Justification pour MaintiDoc |
|---|---|---|---|
| Découper selon la structure (titres, tableaux, figures) | [S1], [S2] | Appliquée | Manuels organisés en rubriques et tableaux ; unités directement citables |
| Ajouter le contexte du document au passage | [S2] | Appliquée | Version légère : « titre — page — rubrique » devant chaque élément ; version avec un modèle reportée (S5) |
| Chevauchement entre passages | [S1] | Écartée | Unités structurelles autonomes ; le chevauchement crée des doublons dans le top 5 |
| Recherche hybride mots-clés + embeddings | [S3], [S5], [S6] | Appliquée | Codes défaut et repères exigent le lexical ; paraphrases exigent le dense |
| Fusion par les rangs (RRF, k = 60), canaux pondérés | [S3], [S4] | Appliquée | Scores non comparables ; pondération mesurée (canal texte→image bruité) |
| Reclassement par cross-encoder | [S5] | Reportée (S5) | Hors périmètre du livrable 2 ; ~30 s par question sur CPU ; adaptation prévue |
| Encodeur texte-image multilingue, choisi par benchmark | [S8], [S9], [S10] | Appliquée | Questions en français, figures et photos ; deux modèles comparés |
| Recherche sur l'image des pages (ColPali) | [S7] | Reportée (S5) | Meilleure approche pour les documents, mais modèle trop lourd sans GPU |
| Filtrage d'accès avant récupération, champs indexés | [S11] | Appliquée | Aucun document interdit ne peut entrer dans le contexte |
| Contenus récupérés traités comme des données | [S12], [S13] | Appliquée | Documents piégés indexés sans être exécutés ; liste blanche d'outils en S4 |
| Mesurer chaque canal seul puis fusionné (Recall@5, MRR@10) | [S3], [S5] | Appliquée | 5 configurations, 38 questions, script + MLflow |
| Évaluer fidélité et citations des réponses | [S15], [S16] | Reportée (S3–S5) | Nécessite la génération par le VLM |

## 4. Sources

[S1] Gao Y., Xiong Y., Gao X. et al. — Retrieval-Augmented Generation for Large Language Models: A Survey. arXiv, 2023. https://arxiv.org/abs/2312.10997

[S2] Anthropic — Introducing Contextual Retrieval. Rapport technique, 19 septembre 2024. https://www.anthropic.com/news/contextual-retrieval

[S3] Qdrant — Hybrid Search in Qdrant (guide « Tune Your Retrieval Pipeline »). Documentation officielle, 2026. https://qdrant.tech/articles/hybrid-search/

[S4] Cormack G. V., Clarke C. L. A., Büttcher S. — Reciprocal Rank Fusion outperforms Condorcet and individual Rank Learning Methods. SIGIR 2009. Texte fondateur de la RRF. http://cormack.uwaterloo.ca/cormacksigir09-rrf.pdf

[S5] Thakur N., Reimers N., Rücklé A. et al. — BEIR: A Heterogenous Benchmark for Zero-shot Evaluation of Information Retrieval Models. NeurIPS 2021. Banc de référence de la recherche hybride (texte fondateur). https://arxiv.org/abs/2104.08663

[S6] Chen J., Xiao S., Zhang P. et al. — M3-Embedding (BGE-M3): Multi-Linguality, Multi-Functionality, Multi-Granularity Text Embeddings. arXiv, 2024. https://arxiv.org/abs/2402.03216

[S7] Faysse M., Sibille H., Wu T. et al. — ColPali: Efficient Document Retrieval with Vision Language Models. ICLR 2025. https://arxiv.org/abs/2407.01449

[S8] Radford A., Kim J. W., Hallacy C. et al. — Learning Transferable Visual Models From Natural Language Supervision (CLIP). arXiv, 2021. Texte fondateur de l'encodeur utilisé. https://arxiv.org/abs/2103.00020

[S9] Reimers N., Gurevych I. — Making Monolingual Sentence Embeddings Multilingual using Knowledge Distillation. EMNLP 2020. Méthode de l'encodeur multilingue utilisé (texte fondateur). https://arxiv.org/abs/2004.09813

[S10] Google / Hugging Face — Fiche du modèle google/siglip-base-patch16-256-multilingual (article SigLIP, 2023). Documentation officielle. https://huggingface.co/google/siglip-base-patch16-256-multilingual

[S11] Qdrant — Filtering. Documentation officielle, 2026. https://qdrant.tech/documentation/concepts/filtering/

[S12] OWASP Gen AI Security Project — LLM01:2025 Prompt Injection (Top 10 for LLM Applications 2025). 2025. https://genai.owasp.org/llmrisk/llm01-prompt-injection/

[S13] Greshake K., Abdelnabi S., Mishra S. et al. — Not what you've signed up for: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection. arXiv, 2023. https://arxiv.org/abs/2302.12173

[S14] Liu N. F., Lin K., Hewitt J. et al. — Lost in the Middle: How Language Models Use Long Contexts. TACL, 2023. https://arxiv.org/abs/2307.03172

[S15] Gao T., Yen H., Yu J., Chen D. — Enabling Large Language Models to Generate Text with Citations (ALCE). EMNLP 2023. https://arxiv.org/abs/2305.14627

[S16] Es S., James J., Espinosa-Anke L., Schockaert S. — Ragas: Automated Evaluation of Retrieval Augmented Generation. arXiv, 2023. https://arxiv.org/abs/2309.15217
