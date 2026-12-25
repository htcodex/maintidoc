"""Benchmark des configurations d'inférence du modèle vision-langage, sur les 15 scénarios de l'agent.

Mêmes documents, questions, prompts, budgets et machine ; seul le moteur change :
  vllm          Qwen2.5-VL-7B-Instruct-AWQ (4 bits) servi par vLLM, sortie contrainte par le schéma
  transformers  Qwen2.5-VL-7B-Instruct en NF4 (4 bits) avec Transformers + bitsandbytes
Une configuration par processus (la mémoire GPU de l'une ne fausse pas l'autre).

Usage : python -m maintidoc.evaluation.bench_inference --config vllm|transformers
Sorties : reports/semaine4/inference_<config>.json, puis lignes ajoutées à eval/benchmark_outils.csv.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import threading
import time

from maintidoc.config import ROOT, get_settings

REP = ROOT / "reports" / "semaine4"
CSV = ROOT / "eval" / "benchmark_outils.csv"
NOMS = {"vllm": "Qwen2.5-VL-7B-Instruct-AWQ, vLLM", "transformers": "Qwen2.5-VL-7B-Instruct NF4, Transformers"}


def gpu_mo() -> int:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, check=True).stdout
    return max(int(x) for x in out.split())


def ecrire_csv():
    """Remplace les lignes « Inférence » de benchmark_outils.csv ; les benchmarks du livrable 2 sont conservés."""
    res = {c: json.loads(p.read_text(encoding="utf-8")) for c in NOMS if (p := REP / f"inference_{c}.json").exists()}
    if not res:
        return
    with open(CSV, encoding="utf-8", newline="") as f:
        lecteur = csv.DictReader(f)
        champs, lignes = lecteur.fieldnames, [r for r in lecteur if r["composant"] != "Inférence du modèle"]

    def score(b):
        return b["taux_statuts_corrects"], b["taux_citations_attendues_presentes"], -b["latence_mediane_s"]
    meilleur = max(res, key=lambda c: score(res[c]))
    for c, b in res.items():
        valides = "aucune citation" if b["taux_citations_valides"] is None else f"{b['taux_citations_valides']:.0%} de citations valides"
        lignes.append({
            "composant": "Inférence du modèle", "option": NOMS[c],
            "qualite": f"{b['taux_statuts_corrects']:.0%} de statuts corrects sur {b['scenarios']} scénarios ; "
                       f"{b['taux_citations_attendues_presentes']:.0%} avec les citations attendues ; {valides}",
            "temps": f"médiane {b['latence_mediane_s']:.1f} s, p95 {b['latence_p95_s']:.1f} s par demande ({b['gpu']})",
            "memoire": f"{b['gpu_pointe_mo']} Mo de mémoire GPU (vLLM réserve sa mémoire au démarrage)" if c == "vllm"
                       else f"{b['gpu_pointe_mo']} Mo de mémoire GPU", "licence": "Apache-2.0",
            "decision": "Retenu" if c == meilleur else "Écarté" if len(res) > 1 else "À comparer",
            "justification": "Meilleur taux de statuts corrects, puis de citations, puis latence" if c == meilleur
                             else f"Résultat inférieur à {NOMS[meilleur]}"})
    with open(CSV, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=champs)
        w.writeheader()
        w.writerows(lignes)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", choices=list(NOMS), required=True)
    a = ap.parse_args()
    from maintidoc.api.app import construire_agent
    from maintidoc.catalog import load_users
    from maintidoc.evaluation.agent_eval import evaluer
    from maintidoc.indexation.encoders import build_encoders
    from maintidoc.indexation.stockage import open_asset_store
    from maintidoc.mcp_server.donnees import BaseMaintenance
    from maintidoc.recherche.search import Retriever
    s, users = get_settings(), load_users()
    t, i = build_encoders(s)
    service = construire_agent(Retriever(s, t, i), users, open_asset_store(s))
    service.dep.moteur.search(users["u_resp_01"], "préchauffage", k=1)
    if a.config == "transformers":
        from maintidoc.generation.client_transformers import ClientTransformers
        service.dep.vlm = ClientTransformers()
    pointe, fin = [gpu_mo()], threading.Event()

    def surveiller():
        while not fin.wait(1.0):
            pointe[0] = max(pointe[0], gpu_mo())
    fil = threading.Thread(target=surveiller, daemon=True)
    fil.start()
    base = BaseMaintenance(s.database_url or str(s.index_dir / "maintenance.sqlite"))
    # la configuration servie (vLLM) produit aussi les résultats officiels des scénarios
    officiel = a.config == "vllm"
    b = evaluer(service, base, (ROOT / "eval" / "resultats_scenarios.csv") if officiel
                else REP / "scenarios_transformers.csv", (ROOT / "eval" / "sorties") if officiel else None)["bilan"]
    fin.set()
    fil.join()
    b["gpu"] = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True,
                              text=True).stdout.strip().splitlines()[0]
    b.update(gpu_pointe_mo=pointe[0], config=a.config, date=time.strftime("%Y-%m-%d"))
    REP.mkdir(parents=True, exist_ok=True)
    (REP / f"inference_{a.config}.json").write_text(json.dumps(b, ensure_ascii=False, indent=2), encoding="utf-8")
    ecrire_csv()
    print(json.dumps({k: v for k, v in b.items() if k != "versions"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
