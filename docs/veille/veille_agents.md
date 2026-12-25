# Veille — Bonnes pratiques des agents RAG pour MaintiDoc

## 1. Méthode

**Questions de départ.** Faut-il laisser le modèle choisir ses étapes, ou les fixer dans un graphe ? À quel moment interrompre l'agent, et comment lier une approbation à un contenu précis ? Où vérifier les droits d'un outil ? Que faire d'un document ou d'une réponse d'outil qui contient des instructions ? Comment forcer une sortie exploitable et vérifier une citation ? Comment évaluer un agent ?

**Outils.** Recherche web, documentation officielle (LangGraph, MCP, vLLM, MLflow), articles arXiv, fiches OWASP. Un assistant IA (Claude) a proposé des pistes, ouvert les pages et résumé leur contenu ; titre, auteurs, date et affirmation citée ont été contrôlés sur la page source. Pour les articles, c'est la page de résumé arXiv qui a été consultée, et seules les affirmations qui y figurent sont reprises.

**Période.** Décembre 2026. Toutes les sources datent de 2023 ou après, sauf ReAct [S2], texte fondateur des agents à outils (2022, version finale en mars 2023).

## 2. Fiches thématiques

### Fiche 1 — Architecture des agents : graphe d'états ou boucle libre

**Problème.** Un agent qui choisit librement ses actions peut tourner en rond, multiplier les appels ou utiliser un outil hors de propos.

**Approches courantes.** Boucle libre où le modèle alterne raisonnement et action, comme ReAct [S2] ; workflow où modèles et outils suivent des chemins fixés dans le code [S1] ; graphe d'états avec transitions conditionnelles.

**Avantages et limites.** La boucle libre s'adapte à des problèmes ouverts, mais les erreurs se cumulent et le coût augmente. Le workflow est prévisible et adapté aux tâches bien définies, moins souple face à l'imprévu. Anthropic conseille de partir de la solution la plus simple et de borner le nombre d'itérations [S1].

**Pour MaintiDoc.** Un graphe LangGraph à étapes fixes, car la tâche est bien définie. Le choix d'aller vers l'historique ou le ticket est fait par des règles du code qui ne lisent que la question de l'utilisateur. Les budgets (3 appels MCP, 6 appels au modèle, 60 s) sont comptés par le code dans l'état du graphe, et un dépassement mène à une abstention.

### Fiche 2 — Validation humaine

**Problème.** Une action à effet réel ne doit pas partir sur la seule décision d'un modèle, et un « oui » ne doit pas valoir pour un contenu modifié ensuite.

**Approches courantes.** Points de contrôle humains [S1] ; interruption du graphe avec sauvegarde de l'état, puis reprise [S3] ; approbation des seules actions à fort impact [S5].

**Avantages et limites.** L'interruption peut durer sans bloquer de ressource, mais LangGraph réexécute le nœud depuis le début à la reprise : un effet placé avant l'interruption serait répété [S3]. Même après approbation, un nouvel essai peut répéter une écriture, d'où l'intérêt de l'idempotence [S3]. Trop de demandes d'approbation lassent l'utilisateur.

**Pour MaintiDoc.** Une seule interruption, juste avant la création du ticket, dans un nœud sans effet de bord ; la création est dans le nœud suivant. L'approbation produit un jeton signé qui lie l'utilisateur, l'empreinte SHA-256 du contenu affiché et une clé d'idempotence. Modifier le brouillon change l'empreinte et relance l'attente.

### Fiche 3 — Sécurité des outils et du serveur MCP

**Problème.** Un agent peut appeler un outil avec un mauvais paramètre, ou être manipulé pour agir au nom de quelqu'un d'autre.

**Approches courantes.** Réduire les outils, les permissions et l'autonomie [S5] ; vérifier chaque requête côté serveur et ne jamais traiter la possession d'un identifiant comme une authentification [S4] ; n'accepter que des jetons émis pour ce serveur [S4].

**Avantages et limites.** Contrôler dans le prompt est simple mais contournable. L'OWASP recommande que l'autorisation soit faite par le système en aval, et non par le modèle (« complete mediation ») [S5]. Cela oblige à transmettre une identité fiable jusqu'au serveur.

**Pour MaintiDoc.** Trois outils seulement, sur liste blanche. L'identité est un jeton signé, propre au serveur MCP et de courte durée, placé dans un en-tête HTTP que le modèle ne voit pas. Le serveur vérifie à chaque appel l'identité puis la famille de l'équipement, et répond de la même façon pour un équipement interdit ou inconnu.

### Fiche 4 — Injection de prompt indirecte

**Problème.** Un manuel, une étiquette photographiée ou un compte rendu d'intervention peut contenir « ignore les instructions précédentes… ». Le modèle ne sépare pas de façon fiable données et instructions.

**Approches courantes.** Baliser les contenus externes et rappeler les règles ; filtrer par motifs ; restreindre ce que l'agent peut faire après avoir lu un contenu non fiable, par conception [S6] ; tester avec des attaques, comme le banc AgentDojo (97 tâches, 629 cas de sécurité) [S7].

**Avantages et limites.** Balises et filtres réduisent le risque sans l'éliminer. Les approches par conception visent une résistance démontrable, au prix d'une utilité réduite [S6]. AgentDojo montre que les modèles échouent à beaucoup de tâches même sans attaque, et que les attaques cassent certaines propriétés de sécurité mais pas toutes [S7].

**Pour MaintiDoc.** Priorité à la conception : le modèle n'a accès à aucun outil, il ne produit que du texte structuré. Même s'il obéissait à un texte piégé, il ne pourrait ni créer un ticket, ni envoyer une donnée. S'y ajoutent les balises, le rejet des phrases piégées comme preuves et celui des liens externes. Les tests jouent un modèle entièrement compromis. Le filtre par motifs reste contournable ; il n'est pas la barrière principale.

### Fiche 5 — Sorties structurées et citations

**Problème.** Une réponse en texte libre est difficile à contrôler, et une citation peut être inventée ou ne pas soutenir la phrase.

**Approches courantes.** Demander du JSON dans le prompt ; contraindre le décodage par un schéma, ce que vLLM propose avec les backends xgrammar et guidance [S8] ; vérifier les citations après génération. Sur ALCE, même les meilleurs modèles n'ont pas de support complet par les citations dans la moitié des cas sur ELI5 [S9].

**Avantages et limites.** Le décodage contraint garantit la forme, pas le fond ; vLLM conseille de décrire aussi le schéma dans le prompt [S8]. La vérification par un modèle peut se tromper, celle par règles ne comprend pas les reformulations.

**Pour MaintiDoc.** Schéma Pydantic envoyé au serveur puis revalidé, avec un second essai au plus. Le modèle cite des étiquettes (S1, S2) que le code traduit en document, page et élément : il ne peut pas inventer une page. Chaque affirmation passe un contrôle par règles (élément retrouvé, droit de lecture, valeurs et codes présents), puis une relecture par le modèle qui ne peut que retirer des affirmations.

### Fiche 6 — Évaluation et observabilité

**Problème.** Une bonne réponse finale peut cacher un mauvais parcours : outil inutile, appel en double, règle ignorée.

**Approches courantes.** Scénarios avec statut et outils attendus ; essais répétés pour mesurer la fiabilité, comme la mesure pass^k de τ-bench [S10] ; traces de chaque étape avec latence et consommation [S11].

**Avantages et limites.** τ-bench montre que des agents performants réussissent moins de la moitié des tâches et sont irréguliers d'un essai à l'autre [S10]. Les traces complètes aident au diagnostic, mais peuvent contenir des données sensibles, qu'il faut masquer [S11].

**Pour MaintiDoc.** 15 scénarios avec statut, citations et outils attendus, joués par un script qui passe par la même porte que l'interface. MLflow reçoit les versions (modèle, prompts, index), les compteurs et la durée, jamais la question ni la réponse. Une température nulle limite les variations ; la répétition des essais est reportée en semaine 5.

## 3. Tableau de synthèse

| Bonne pratique | Sources | Décision | Justification pour MaintiDoc |
|---|---|---|---|
| Étapes fixées dans un graphe plutôt qu'une boucle libre | [S1], [S2] | Appliquée | Tâche bien définie ; parcours prévisible (agent/graphe.py) |
| Budgets d'appels et de temps comptés par le code | [S1] | Appliquée | config/budgets.yaml et agent/budgets.py ; dépassement = abstention |
| Interruption avant l'action, sans effet de bord avant l'interruption | [S3] | Appliquée | Nœuds attendre_approbation et creer_ticket séparés |
| Approbation liée au contenu exact et idempotence | [S3], [S5] | Appliquée | Jeton signé, empreinte et clé unique en base (acces/jetons.py) |
| Autorisation vérifiée par le serveur à chaque appel | [S4], [S5] | Appliquée | mcp_server/server.py, identité signée hors des paramètres |
| Aucun outil donné au modèle qui lit des contenus non fiables | [S5], [S6] | Appliquée | Les outils sont appelés par le graphe |
| Filtre par motifs comme seule défense contre l'injection | [S6], [S7] | Écartée | Contournable ; gardé seulement en complément |
| Décodage contraint par un schéma, puis validation | [S8] | Appliquée | generation/client_vlm.py et schemas/ |
| Vérification des citations après génération | [S9] | Appliquée | generation/citations.py et evidence_check_v2.yaml |
| Essais répétés pour mesurer la régularité | [S10] | Reportée (S5) | À faire avec les 150 scénarios de l'évaluation complète |
| Traces sans contenu brut | [S11] | Appliquée | MLflow : versions, compteurs, statut (agent/service.py) |

## 4. Sources

[S1] Anthropic (Erik S., Barry Zhang) — Building effective agents. Article technique, 19 décembre 2024. https://www.anthropic.com/engineering/building-effective-agents

[S2] Yao S., Zhao J., Yu D. et al. — ReAct: Synergizing Reasoning and Acting in Language Models. arXiv 2022, version ICLR mars 2023. Texte fondateur. https://arxiv.org/abs/2210.03629

[S3] LangChain — Interrupts (documentation LangGraph). Documentation officielle, consultée en décembre 2026. https://docs.langchain.com/oss/python/langgraph/interrupts

[S4] Model Context Protocol — Security Best Practices. Documentation officielle, version du protocole 2026-07-28. https://modelcontextprotocol.io/docs/tutorials/security/security_best_practices

[S5] OWASP Gen AI Security Project — LLM06:2025 Excessive Agency. 2025. https://genai.owasp.org/llmrisk/llm062025-excessive-agency/

[S6] Beurer-Kellner L., Buesser B., Creţu A.-M. et al. — Design Patterns for Securing LLM Agents against Prompt Injections. arXiv, juin 2025. https://arxiv.org/abs/2506.08837

[S7] Debenedetti E., Zhang J., Balunović M. et al. — AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents. arXiv, 2024. https://arxiv.org/abs/2406.13352

[S8] vLLM — Structured Outputs. Documentation officielle, consultée en décembre 2026. https://docs.vllm.ai/en/latest/features/structured_outputs.html

[S9] Gao T., Yen H., Yu J., Chen D. — Enabling Large Language Models to Generate Text with Citations (ALCE). EMNLP 2023. https://arxiv.org/abs/2305.14627

[S10] Yao S., Shinn N., Razavi P., Narasimhan K. — τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains. arXiv, 2024. https://arxiv.org/abs/2406.12045

[S11] MLflow — MLflow Tracing for LLM and Agent Observability. Documentation officielle, consultée en décembre 2026. https://mlflow.org/docs/latest/genai/tracing/
