"""Évalue la recherche sur eval/questions_test.csv : texte seul vs texte + images, Recall@5 et MRR@10.

Usage : python scripts/evaluer_recherche.py [--rerank] [--fake-encoders]
Sorties : eval/resultats_evaluation.csv, reports/semaine2/retrieval_results.json (+ runs MLflow si configuré)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from maintidoc.evaluation.retrieval_eval import main  # noqa: E402

if __name__ == "__main__":
    main()
