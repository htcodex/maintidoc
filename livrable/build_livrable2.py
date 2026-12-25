"""Construit le livrable 2 MaintiDoc : ingestion, indexation Qdrant, recherche multimodale, accès, évaluation.

Prérequis (voir README) : services Docker démarrés, index construit, évaluation et benchmarks lancés :
  python -m maintidoc.ingestion.pipeline
  python -m maintidoc.evaluation.retrieval_eval
  python -m maintidoc.evaluation.bench_ocr
  python -m maintidoc.evaluation.bench_image_encoders
Usage : python livrable/build_livrable2.py
Produit livrable/L2_MaintiDoc_<NomEquipe>/ et livrable/L2_MaintiDoc_<NomEquipe>.zip :
  L2_MaintiDoc_<NomEquipe>_Rapport.pdf, L2_MaintiDoc_<NomEquipe>_Veille.pdf,
  L2_MaintiDoc_<NomEquipe>_LienGitHub.txt, README.md, L2_MaintiDoc_<NomEquipe>_Resultats/
"""

import csv
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIV = ROOT / "livrable"
sys.path.insert(0, str(LIV))
sys.path.insert(0, str(ROOT / "src"))

from build_livrable1 import load_cfg  # noqa: E402

TAG = "v0.2-L2"


def git_info():
    def g(*args):
        try:
            return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        except Exception:
            return ""
    return {"commit": g("rev-parse", "--short", "HEAD"), "branch": g("rev-parse", "--abbrev-ref", "HEAD")}


def write_readme(cfg, target: Path, results: dict, index: dict):
    team = cfg["nom_equipe"]
    s = results["summary"]
    ht, hv = s["texte_seul"], s["texte_images"]
    elapsed = index["extract_seconds"] + index["embed_seconds"]
    with (ROOT / "docs" / "veille" / "sources_veille_l2.csv").open(encoding="utf-8", newline="") as f:
        source_count = sum(1 for _ in csv.DictReader(f))
    membres = "\n".join(f"- {m['prenom']} {m['nom']}" + (f" — {m['role']}" if m.get("role") else "")
                        for m in cfg["membres"])
    txt = f"""# MaintiDoc — Livrable 2 : ingestion, recherche multimodale et contrôle d'accès

Module IA générative multimodale — EMSI 2026. Équipe **{team}**.
Dépôt : {cfg['github_url']} — tag prévu : **{TAG}**.

Membres :

{membres}

## Ce que fait le système à ce stade

Les documents du corpus (livrable 1) sont découpés, indexés en texte et en images, et une question — texte, photo,
ou les deux — retrouve les bons passages et les bonnes figures, **uniquement parmi les documents que l'utilisateur
a le droit de consulter**. La génération de la réponse par le VLM est l'objet de la semaine 3.

| Élément demandé | Réalisation |
|---|---|
| 1. Ingestion | {index['documents']} fichiers → {index['elements']} éléments citables (paragraphes, tableaux, figures, pages, OCR, photos) ; métadonnées de `inventaire.csv` |
| 2. Indexation Qdrant | Collections `elements_text` (BGE-M3) et `elements_image` (CLIP), payload filtrable |
| 3. Recherche multimodale | BM25 + dense + visuel (texte → image, photo → image), fusion RRF ; retriever LangChain |
| 4. Contrôle d'accès | Filtre avant récupération + re-contrôle + ouverture contrôlée ; **{results['access']['leaks']} fuite** sur {results['access']['verified_results']} résultats vérifiés |
| 5. Évaluation | {results['questions']} questions annotées : texte seul Recall@5 {ht['recall@5']:.3f}, MRR@10 {ht['mrr@10']:.3f} ; texte + images Recall@5 {hv['recall@5']:.3f}, MRR@10 {hv['mrr@10']:.3f} |
| 6. Veille RAG | `L2_MaintiDoc_{team}_Veille.pdf`, {source_count} sources recensées |
| Benchmarks | OCR (EasyOCR, RapidOCR, Tesseract) ; encodeur texte-image (CLIP multilingue, SigLIP) |
| Bonus | Recall@5, MRR@10 (et nDCG@5) calculés par script, runs MLflow |

Durée d'indexation mesurée : {elapsed:.0f} s (extraction/OCR : {index['extract_seconds']:.0f} s ; embeddings : {index['embed_seconds']:.0f} s). Exécution de référence sur CPU.

## Contenu du ZIP

| Élément | Contenu |
|---|---|
| `L2_MaintiDoc_{team}_Rapport.pdf` | Rapport du livrable 2 |
| `L2_MaintiDoc_{team}_Veille.pdf` | Veille : bonnes pratiques RAG (document séparé) |
| `L2_MaintiDoc_{team}_LienGitHub.txt` | URL du dépôt et nom du tag {TAG} |
| `README.md` | Ce fichier |
| `L2_MaintiDoc_{team}_Resultats/` | Questions, résultats, inventaire à jour, veille, benchmark et captures |

## Reproduire (depuis le dépôt)

```bash
python -m venv .venv
.venv\\Scripts\\activate
pip install -r requirements.txt
pip install -e . --no-deps
copy .env.example .env                                     # renseigner les mots de passe (jamais commités)
docker compose build minio                                 # MinIO compilé depuis les sources officielles
docker compose up -d postgres qdrant minio mlflow
python scripts/ingest.py
python -m maintidoc.recherche.cli --user u_tech_p01 --photo corpus/images/photo_pupitre_mdp_orange_nette.png "Que signifie ce voyant ?"
python -m maintidoc.evaluation.retrieval_eval              # métriques + runs MLflow (http://127.0.0.1:5000)
python -m maintidoc.evaluation.bench_ocr
python -m maintidoc.evaluation.bench_image_encoders
python -m maintidoc.evaluation.benchmark_csv
pytest
```

Versions figées des modèles (voir `config/models.lock.yaml`) : `BAAI/bge-m3`,
`sentence-transformers/clip-ViT-B-32` et `sentence-transformers/clip-ViT-B-32-multilingual-v1`.
Les mesures d'indexation et de recherche présentées dans le rapport ont été effectuées sur CPU.
"""
    (target / "README.md").write_text(txt, encoding="utf-8")


def main():
    cfg = load_cfg()
    team = cfg["nom_equipe"]
    results = json.loads((ROOT / "reports/semaine2/retrieval_results.json").read_text(encoding="utf-8"))
    index = json.loads((ROOT / "data/index/index_manifest.json").read_text(encoding="utf-8"))
    base = LIV / f"L2_MaintiDoc_{team}"
    base.mkdir(exist_ok=True)
    write_readme(cfg, base, results, index)
    (base / f"L2_MaintiDoc_{team}_LienGitHub.txt").write_text(
        f"{cfg['github_url'].strip()}\n{TAG}\n", encoding="utf-8")

    res_dir = base / f"L2_MaintiDoc_{team}_Resultats"
    res_dir.mkdir(exist_ok=True)
    for name in ("retrieval_results.json", "retrieval_per_question.csv", "benchmark_ocr.json",
                 "benchmark_image_encoders.json"):
        src = ROOT / "reports" / "semaine2" / name
        if src.is_file():
            shutil.copy2(src, res_dir / name)
    shutil.copy2(ROOT / "data/index/index_manifest.json", res_dir / "index_manifest.json")
    for name in ("questions_test.csv", "resultats_evaluation.csv", "analyse_echecs.yaml", "benchmark_outils.csv"):
        shutil.copy2(ROOT / "eval" / name, res_dir / name)
    shutil.copy2(ROOT / "corpus" / "inventaire.csv", res_dir / "inventaire.csv")
    shutil.copy2(ROOT / "docs" / "veille" / "sources_veille_l2.csv", res_dir / "sources_veille.csv")
    shutil.copy2(ROOT / "config/models.lock.yaml", res_dir / "models.lock.yaml")
    captures = ROOT / "eval" / "captures"
    for name in ("recherche_texte.png", "recherche_photo.png", "acces_refuse.png"):
        shutil.copy2(captures / name, res_dir / name)

    import rapport_l2
    import veille_l2
    rapport_l2.build(cfg, results, index, git_info(), base / f"L2_MaintiDoc_{team}_Rapport.pdf")
    veille_l2.build(cfg, base / f"L2_MaintiDoc_{team}_Veille.pdf")

    zpath = LIV / f"L2_MaintiDoc_{team}.zip"
    if zpath.exists():
        zpath.unlink()
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        root_files = [
            base / "README.md",
            base / f"L2_MaintiDoc_{team}_Rapport.pdf",
            base / f"L2_MaintiDoc_{team}_Veille.pdf",
            base / f"L2_MaintiDoc_{team}_LienGitHub.txt",
        ]
        result_files = [res_dir / name for name in (
            "retrieval_results.json", "retrieval_per_question.csv", "benchmark_ocr.json",
            "benchmark_image_encoders.json", "index_manifest.json", "questions_test.csv",
            "resultats_evaluation.csv", "analyse_echecs.yaml", "benchmark_outils.csv",
            "inventaire.csv", "sources_veille.csv", "models.lock.yaml",
            "recherche_texte.png", "recherche_photo.png", "acces_refuse.png",
        )]
        for p in root_files + result_files:
            z.write(p, p.relative_to(LIV).as_posix())
    print(f"Livrable : {base.name}\nZIP      : {zpath.name} ({zpath.stat().st_size / 1e6:.1f} Mo)")


if __name__ == "__main__":
    main()
