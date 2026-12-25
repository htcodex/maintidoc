# MaintiDoc

Assistant documentaire multimodal et agentique pour la maintenance : une question, avec ou sans photo, reçoit une
réponse sourcée, une demande de précision ou une abstention. Un ticket n'est créé qu'après une approbation humaine.

> Aide documentaire uniquement. MaintiDoc ne pilote aucun équipement, ne garantit aucun diagnostic et ne remplace ni
> les procédures de sécurité ni un technicien habilité. Équipements, utilisateurs, interventions et tickets sont fictifs.

## Démarrer

Prérequis : Docker, Python 3.13, environ 15 Go de disque et 8 Go de mémoire pour Docker.

```bash
git clone https://github.com/htcodex/maintidoc.git && cd maintidoc
python scripts/creer_env.py          # crée .env avec des secrets aléatoires (jamais versionnés)
docker compose up --build -d         # Qdrant, PostgreSQL, MinIO, serveur MCP, API, interface, MLflow
docker compose logs -f api           # premier démarrage : modèles d'embedding puis ingestion du corpus
```

| Service | Adresse |
|---|---|
| Interface Streamlit | http://127.0.0.1:8501 |
| API FastAPI (documentation) | http://127.0.0.1:8000/docs |
| MLflow | http://127.0.0.1:5000 |
| Serveur MCP | http://127.0.0.1:8100/mcp |

### Modèle vision-langage

Le modèle demande un GPU NVIDIA. **Sans modèle, tout démarre, mais l'assistant s'abstient et l'indique.**

- **GPU sur la machine** : `docker compose --profile gpu up -d` ajoute vLLM.
- **Autre serveur compatible OpenAI** : renseigner `VLM_BASE_URL_DOCKER`, `VLM_MODEL` et `VLM_API_KEY` dans `.env`.
- **Pas de GPU** : le notebook [L3_execution_gpu.ipynb](notebooks/L3_execution_gpu.ipynb) exécute dans Google Colab
  (GPU T4) les tests, les 15 scénarios, le benchmark, les captures et la vidéo, sans rien exposer sur Internet.
  Même chaîne dans Kaggle : `python scripts/lancer_kaggle.py` (jeton Kaggle personnel requis).

## Workflow de l'agent

![Graphe généré par LangGraph](docs/diagrammes/graphe_agent.png)

- **Le code décide** des droits, des outils à appeler et de la création. Le modèle ne dispose d'aucun outil.
- **Budgets** ([budgets.yaml](config/budgets.yaml)) : 3 appels MCP, 6 appels au modèle, 60 s, hors attente humaine.
- **Citations** : chaque affirmation doit citer un élément retrouvé, lisible par l'utilisateur, et qui la soutient.
- **Ticket** : l'approbation produit un jeton signé lié à l'utilisateur et au contenu exact ; le serveur MCP le vérifie.

## Tester et évaluer

```bash
python -m venv .venv && .venv\Scripts\activate      # Linux/macOS : source .venv/bin/activate
pip install -r requirements.txt && pip install -e . --no-deps

pytest tests/                                       # sans service ni modèle (environ 1 min)
pytest tests/ -m services                           # contre les services Docker
python scripts/evaluer_recherche.py                 # recherche : Recall@5, MRR@10
python scripts/evaluer_agent.py                     # agent : 15 scénarios (modèle requis), traces MLflow
python -m maintidoc.evaluation.bench_inference --config vllm    # benchmark d'inférence (GPU)
python scripts/ingest.py --corpus corpus/           # relancer l'ingestion
```

## Modèles

| Usage | Modèle | Licence |
|---|---|---|
| Réponse, lecture de photo, relecture des citations | Qwen2.5-VL-7B-Instruct, version AWQ 4 bits | Apache-2.0 |
| Embeddings texte | BAAI/bge-m3 | MIT |
| Embeddings image | CLIP ViT-B/32 et encodeur texte multilingue | voir [models.lock.yaml](config/models.lock.yaml) |

Indexation du corpus (47 fichiers, 136 éléments) : environ 6 minutes sur un processeur i5-8265U.

## Organisation

```
config/      utilisateurs, budgets, révisions des modèles
prompts/     prompts versionnés (réponse, photo, relecture des preuves, ticket)
src/maintidoc/
  ingestion/ indexation/ recherche/ acces/      recherche multimodale filtrée par droits (livrable 2)
  generation/ agent/ schemas/                   réponse sourcée, graphe LangGraph, schémas Pydantic
  mcp_server/ api/ interface/                   outils de maintenance, FastAPI, Streamlit
  evaluation/                                   mesures et benchmarks
eval/        scénarios, questions, résultats
tests/       accès, tickets, injections, agent, ingestion
docs/        cadrage, architecture, risques, diagrammes, veille
```

## Limites connues

- L'identité est choisie dans une liste, sans mot de passe : c'est une démonstration, pas une authentification.
- L'attente d'approbation est gardée en mémoire : redémarrer l'API annule les brouillons en cours.
- Le filtre des consignes piégées repose sur des motifs et peut être contourné. La protection principale est que le
  modèle ne peut déclencher aucune action.
- MinIO n'est plus distribué en image : il est compilé depuis ses sources, qui ne reçoivent plus de correctifs.
