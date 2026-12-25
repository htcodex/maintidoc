"""Construit le livrable 3. Le ZIP n'est produit que si tous les éléments réels sont présents.

Usage : python livrable/build_livrable3.py               rend le ZIP, ou la liste de ce qui manque
        python livrable/build_livrable3.py --brouillon   rapport et veille seulement, dans livrable/brouillon_l3/
"""

import csv
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIV, EV = ROOT / "livrable", ROOT / "eval"
sys.path[:0] = [str(LIV), str(ROOT / "src")]

from build_livrable1 import load_cfg  # noqa: E402

TAG = "v0.3-L3"
CAPTURES = ["reponse_sourcee.png", "demande_precision.png", "approbation_ticket.png", "injection_bloquee.png"]
CSVS = [EV / "scenarios_test.csv", EV / "resultats_scenarios.csv", EV / "benchmark_outils.csv",
        ROOT / "docs/veille/sources_veille.csv"]


def _lignes(p):
    with open(p, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def manques(cfg) -> list[str]:
    m = [f"fichier absent : {p.relative_to(ROOT)}" for p in CSVS + [EV / "captures_l3" / c for c in CAPTURES] if not p.exists()]
    if len(list((EV / "sorties").glob("S*.json"))) < 15:
        m.append("eval/sorties : 15 sorties JSON attendues (notebook GPU)")
    if (EV / "benchmark_outils.csv").exists() and sum(
            r["composant"] == "Inférence du modèle" for r in _lignes(EV / "benchmark_outils.csv")) < 2:
        m.append("benchmark d'inférence : 2 configurations attendues (notebook GPU)")
    if not re.match(r"https?://", cfg.get("lien_video") or ""):
        m.append("livrable/equipe.yaml : lien_video (vidéo de démonstration partagée)")
    m += [f"livrable/equipe.yaml : contributions_l3 de {x['prenom']}" for x in cfg["membres"] if not x.get("contributions_l3")]
    v = EV / "verification_manuelle.csv"
    if not v.exists() and (EV / "resultats_scenarios.csv").exists():     # grille à remplir (oui / non) par l'équipe
        with open(v, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["scenario_id", "statut_obtenu", "sortie", "statut_correct", "citations_soutiennent", "outils_pertinents", "remarque", "relu_par"])
            w.writerows([r["scenario_id"], r["statut_obtenu"], f"eval/sorties/{r['scenario_id']}_{r['statut_obtenu']}.json", "", "", "", "", ""]
                        for r in _lignes(EV / "resultats_scenarios.csv"))
    if not v.exists() or any(not r["statut_correct"] or not r["citations_soutiennent"] or not r["outils_pertinents"] for r in _lignes(v)):
        m.append("eval/verification_manuelle.csv : relecture des 15 scénarios par l'équipe")
    if not (EV / "analyse_echecs_l3.yaml").exists():
        m.append("eval/analyse_echecs_l3.yaml : analyse de 3 échecs réels")
    if any(not r["verifie_par"] for r in _lignes(ROOT / "docs/veille/sources_veille.csv")):
        m.append("docs/veille/sources_veille.csv : colonne verifie_par (membre qui a lu la source)")
    return m


def main():
    import rapport_l3
    import veille_l2
    cfg = load_cfg()
    eq = cfg["nom_equipe"]
    brouillon, absents = "--brouillon" in sys.argv, manques(cfg)
    if absents and not brouillon:
        print("ZIP non produit. Il manque :\n  - " + "\n  - ".join(absents))
        sys.exit(1)
    base = LIV / ("brouillon_l3" if brouillon else f"L3_MaintiDoc_{eq}")
    if base.exists():
        shutil.rmtree(base)
    base.mkdir()
    rapport_l3.build(cfg, base / f"L3_MaintiDoc_{eq}_Rapport.pdf")
    veille_l2.build(cfg, base / f"L3_MaintiDoc_{eq}_Veille.pdf", ROOT / "docs/veille/veille_agents.md", 3, "agents RAG")
    if brouillon:
        print(f"Brouillon : {base}\nReste à fournir :\n  - " + "\n  - ".join(absents))
        return
    (base / f"L3_MaintiDoc_{eq}_Liens.txt").write_text(f"{cfg['github_url']}\n{TAG}\n{cfg['lien_video']}\n", encoding="utf-8")
    # README du ZIP : mêmes instructions, liens relatifs rendus absolus, image du graphe lue dans le dépôt
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    readme = re.sub(r"!\[([^\]]*)\]\((?!http)([^)]+)\)", rf"![\1]({cfg['github_url']}/raw/{TAG}/\2)", readme)
    readme = re.sub(r"(?<!!)\[([^\]]+)\]\((?!http)([^)]+)\)", rf"[\1]({cfg['github_url']}/blob/{TAG}/\2)", readme)
    (base / "README.md").write_text(readme, encoding="utf-8")
    res = base / f"L3_MaintiDoc_{eq}_Resultats"
    (res / "captures").mkdir(parents=True)
    for p in CSVS:
        shutil.copy2(p, res / p.name)
    for c in CAPTURES:
        shutil.copy2(EV / "captures_l3" / c, res / "captures" / c)
    shutil.copytree(EV / "sorties", res / "sorties")
    z = LIV / f"L3_MaintiDoc_{eq}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        for p in sorted(base.rglob("*")):
            f.write(p, p.relative_to(LIV).as_posix())
    print(f"ZIP : {z} ({z.stat().st_size / 1e6:.1f} Mo)")


if __name__ == "__main__":
    main()
