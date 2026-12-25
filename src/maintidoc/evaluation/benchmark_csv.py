"""Produit eval/benchmark_outils.csv à partir des résultats des benchmarks (consignes du livrable 2, § 2).

Colonnes : composant, option, qualite, temps, memoire, licence, decision, justification.
Usage : python -m maintidoc.evaluation.benchmark_csv
"""

import csv
import json

from maintidoc.config import ROOT

REP = ROOT / "reports" / "semaine2"
OUT = ROOT / "eval" / "benchmark_outils.csv"


def build() -> list[dict]:
    rows = []
    ocr_p, enc_p = REP / "benchmark_ocr.json", REP / "benchmark_image_encoders.json"
    if ocr_p.exists():
        ocr = json.loads(ocr_p.read_text(encoding="utf-8"))["engines"]

        def score(e):
            return int(e["facts_found"].split("/")[0]), e["scan_word_recall"]
        best = max(ocr, key=lambda k: score(ocr[k]))
        for name, e in ocr.items():
            f, tot = e["facts_found"].split("/")
            rows.append({
                "composant": "OCR", "option": f"{name} — {e['version']}",
                "qualite": (f"{f}/{tot} faits clés retrouvés ; mots retrouvés : scans {e['scan_word_recall']:.0%} "
                            f"({e['scan_word_recall_sans_accents']:.0%} sans accents), photos {e['photo_word_recall']:.0%}"),
                "temps": f"{e['seconds_per_scan_page']:.1f} s / page scannée ; {e['seconds_per_photo']:.1f} s / photo (CPU)",
                "memoire": f"{e['memoire_mo']} Mo",
                "licence": e["licence"],
                "decision": ("Meilleur résultat mesuré (non déployé)" if name == best else
                             "Utilisé dans l'index évalué" if name == "EasyOCR" else "Écarté"),
                "justification": (
                    "Meilleur rappel mesuré des faits clés ; l'index évalué utilise encore EasyOCR"
                    if name == best and name != "EasyOCR" else
                    "OCR utilisé pour construire l'index évalué" if name == "EasyOCR" else
                    f"Moins de faits clés retrouvés que {best}"
                ),
            })
    if enc_p.exists():
        enc = json.loads(enc_p.read_text(encoding="utf-8"))["encodeurs"]

        def tot(e):
            return e["texte_vers_image"]["mrr@10"] + e["photo_vers_image"]["mrr@10"]
        best = max(enc, key=lambda k: tot(enc[k]))
        for name, e in enc.items():
            rows.append({
                "composant": "Encodeur texte-image", "option": name,
                "qualite": (f"{e['figures_trouvees_top5']} figures attendues dans le top 5 (requête FR) ; "
                            f"MRR@10 texte→image {e['texte_vers_image']['mrr@10']:.2f}, photo→pupitre "
                            f"{e['photo_vers_image']['mrr@10']:.2f} ; bonne famille devant {e['photo_bonne_famille_devant']}"),
                "temps": f"{e['encodage_corpus_s']:.0f} s pour le corpus ({e['s_par_image']:.2f} s / image, CPU)",
                "memoire": f"{e['memoire_processus_mo']} Mo",
                "licence": e["licence"],
                "decision": ("Meilleur résultat mesuré (non déployé)" if name == best else
                             "Utilisé dans l'index évalué" if name.startswith("CLIP ") else "Écarté"),
                "justification": (
                    "Meilleur MRR@10 cumulé ; l'index évalué utilise encore CLIP"
                    if name == best and not name.startswith("CLIP ") else
                    "Encodeur utilisé pour construire l'index évalué" if name.startswith("CLIP ") else
                    f"MRR@10 cumulé inférieur à {best.split(' (')[0]}"
                ),
            })
    rows.append({
        "composant": "Stockage des fichiers", "option": "MinIO RELEASE.2024-10-13T13-34-11Z (compilé depuis les sources)",
        "qualite": "Outil imposé conservé ; API S3 ; 62 fichiers (pages, figures, photos) servis via open_asset",
        "temps": "Compilation ~4 min (une fois)", "memoire": "~100 Mo (conteneur)", "licence": "AGPL-3.0",
        "decision": "Retenu (non remplacé)",
        "justification": ("Image et binaires officiels retirés (source seule depuis oct. 2025, issue minio/minio#21647) : "
                          "compilé depuis le tag officiel, pas de remplacement donc pas de benchmark exigé"),
    })
    OUT.parent.mkdir(exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["composant", "option", "qualite", "temps", "memoire", "licence", "decision",
                                          "justification"])
        w.writeheader()
        w.writerows(rows)
    return rows


if __name__ == "__main__":
    for r in build():
        print(r["composant"], "|", r["option"], "|", r["decision"])
