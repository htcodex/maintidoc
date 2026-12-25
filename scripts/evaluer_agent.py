"""Évalue l'agent sur les 15 scénarios : statuts, citations, outils, latences, traces MLflow.

Prérequis : services Docker démarrés, VLM_BASE_URL et VLM_API_KEY renseignés dans .env.
Usage : python scripts/evaluer_agent.py [--sortie eval/resultats_scenarios.csv]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from maintidoc.evaluation.agent_eval import main  # noqa: E402

if __name__ == "__main__":
    main()
