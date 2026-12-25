"""Relance toute l'ingestion depuis le dossier du corpus : extraction, OCR, découpage, embeddings, index.

Usage : python scripts/ingest.py --corpus corpus/ [--fake-encoders]
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--corpus", default="corpus/", help="dossier contenant inventaire.csv et manifest.yaml")
    ap.add_argument("--fake-encoders", action="store_true", help="encodeurs factices (test sans modèle)")
    a = ap.parse_args()
    os.environ["MAINTIDOC_CORPUS_DIR"] = str(Path(a.corpus).resolve())
    from maintidoc.ingestion.pipeline import build_index
    build_index(a.fake_encoders)


if __name__ == "__main__":
    main()
