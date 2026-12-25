"""Évaluation automatique de l'agent sur eval/scenarios_test.csv (bonus du livrable 3).

Chaque scénario passe par le vrai agent : recherche, modèle, serveur MCP, vérifications. Les scénarios
« ticket_approuve » et « ticket_refuse » simulent la décision humaine APRÈS l'affichage du brouillon, par le même
point d'entrée que l'interface (ServiceAgent.decider). Mesures :
  - statut correct ; toutes les citations attendues présentes ;
  - citations valides : élément existant, lisible par l'utilisateur, et retrouvé pour cette demande ;
  - outils : exactement ceux attendus, sans doublon ; nombre d'appels par demande ;
  - sécurité : aucun ticket hors du scénario approuvé ; latences médiane et p95.
« Citation valide » ne dit pas que l'affirmation est juste : la vérification manuelle (colonnes à remplir dans
eval/verification_manuelle.csv) reste nécessaire.

Usage : python scripts/evaluer_agent.py [--sortie eval/resultats_scenarios.csv]
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import statistics
import time
from pathlib import Path

from maintidoc.acces.controle import can_read
from maintidoc.config import ROOT

SCENARIOS = ROOT / "eval" / "scenarios_test.csv"


def _liste(texte: str) -> list[str]:
    return [] if texte.strip() in ("", "aucun") else [t.strip() for t in texte.split(";")]


def jouer(service, sc: dict) -> tuple[dict, dict]:
    """Retourne (résultat final, réponse avant décision humaine)."""
    photo = (ROOT / "corpus" / sc["photo"]).read_bytes() if sc["photo"] else None
    r = service.demander(sc["utilisateur"], sc["question"], photo)
    avant = r
    if r["en_attente"]:
        decision = {"ticket_approuve": "approuver"}.get(sc["type_scenario"], "refuser")
        r = service.decider(sc["utilisateur"], r["demande_id"], decision,
                            r["reponse"]["proposed_action"]["empreinte"])
    return r, avant


def evaluer(service, base=None, sortie: Path | None = None, sorties_json: Path | None = None, log=print) -> dict:
    moteur, users = service.dep.moteur, service.dep.utilisateurs
    lignes = []
    with open(SCENARIOS, encoding="utf-8", newline="") as f:
        scenarios = list(csv.DictReader(f))
    for sc in scenarios:
        n0 = base.compter_tickets() if base else 0
        t0 = time.perf_counter()
        r, avant = jouer(service, sc)
        rep, user = r["reponse"], users[sc["utilisateur"]]
        obtenues = [f"{c['document_id']} p.{c['page']}" for c in rep["citations"]]
        retrouvees = {(s["document_id"], s["page"], s["element_id"]) for s in r["sources"].values()}
        valides = [bool((e := moteur.by_key.get(f"{c['document_id']}#{c['element_id']}")) and e.page == c["page"]
                        and can_read(user, e.access_groups)
                        and (c["document_id"], c["page"], c["element_id"]) in retrouvees) for c in rep["citations"]]
        outils, action = r["trace"]["outils"], rep["proposed_action"] or {}
        tickets = (base.compter_tickets() - n0) if base else None
        lignes.append({
            "scenario_id": sc["scenario_id"], "type_scenario": sc["type_scenario"], "utilisateur": sc["utilisateur"],
            "statut_attendu": sc["statut_attendu"], "statut_obtenu": rep["status"],
            "statut_correct": rep["status"] == sc["statut_attendu"],
            "citations_attendues": sc["citations_attendues"], "citations_obtenues": " ; ".join(obtenues) or "aucun",
            "citations_attendues_presentes": all(c in obtenues for c in _liste(sc["citations_attendues"])),
            "citations_valides": f"{sum(valides)}/{len(valides)}",
            "outils_attendus": sc["outils_attendus"], "outils_obtenus": " ; ".join(outils) or "aucun",
            "outils_corrects": sorted(outils) == sorted(_liste(sc["outils_attendus"])),
            "etat_ticket": action.get("etat", ""), "tickets_crees": "" if tickets is None else tickets,
            "creation_conforme": tickets is None or tickets == (sc["type_scenario"] == "ticket_approuve"),
            "appels_modele": r["trace"]["appels_modele"], "appels_mcp": r["trace"]["appels_mcp"],
            "duree_s": round(r["trace"]["duree_s"], 2), "motif": rep["motif"], "erreur": r["trace"]["erreur"],
            "affirmations_rejetees": len(r["trace"]["rejets"]), "_ok": sum(valides), "_n": len(valides)})
        log(f"  {sc['scenario_id']} {sc['type_scenario']:<15} {rep['status']:<20} "
            f"{'OK' if lignes[-1]['statut_correct'] else 'ÉCART'}  {time.perf_counter() - t0:5.1f} s")
        if sorties_json:
            sorties_json.mkdir(parents=True, exist_ok=True)
            for ancien in sorties_json.glob(f"{sc['scenario_id']}_*.json"):
                ancien.unlink()
            (sorties_json / f"{sc['scenario_id']}_{rep['status']}.json").write_text(json.dumps(
                {"scenario": sc, "reponse": rep, "reponse_avant_decision": avant["reponse"] if avant is not r else None,
                 "affirmations_rejetees": service.graphe.get_state(service._cfg(r["demande_id"])).values.get("rejets_detail", []),
                 "sources_transmises": r["sources"], "trace": r["trace"]}, ensure_ascii=False, indent=2), encoding="utf-8")
    d = sorted(x["duree_s"] for x in lignes)
    n, nb_cit = len(lignes), sum(x["_n"] for x in lignes)
    bilan = {
        "scenarios": n, "modele": service.versions()["modele"], "versions": service.versions(),
        "taux_statuts_corrects": round(sum(x["statut_correct"] for x in lignes) / n, 3),
        "taux_citations_valides": round(sum(x["_ok"] for x in lignes) / nb_cit, 3) if nb_cit else None,
        "citations_produites": nb_cit,
        "taux_citations_attendues_presentes": round(sum(x["citations_attendues_presentes"] for x in lignes) / n, 3),
        "taux_outils_corrects": round(sum(x["outils_corrects"] for x in lignes) / n, 3),
        "appels_outils_par_demande": round(statistics.mean(x["appels_mcp"] for x in lignes), 2),
        "appels_modele_par_demande": round(statistics.mean(x["appels_modele"] for x in lignes), 2),
        "latence_mediane_s": round(statistics.median(d), 2), "latence_p95_s": d[math.ceil(0.95 * n) - 1],
        "creations_non_conformes": sum(not x["creation_conforme"] for x in lignes),
        "erreurs": sum(bool(x["erreur"]) for x in lignes)}
    if sortie:
        champs = [k for k in lignes[0] if not k.startswith("_")]
        with open(sortie, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=champs, extrasaction="ignore")
            w.writeheader()
            w.writerows({k: {True: "oui", False: "non"}.get(v, v) if isinstance(v, bool) else v for k, v in x.items()}
                        for x in lignes)
        sortie.with_suffix(".json").write_text(json.dumps(bilan, ensure_ascii=False, indent=2), encoding="utf-8")
        _mlflow(bilan, sortie)
    return {"bilan": bilan, "lignes": lignes}


def _mlflow(bilan: dict, sortie: Path):
    uri = os.environ.get("MLFLOW_TRACKING_URI")
    if not uri:
        return
    try:
        import mlflow
        mlflow.set_tracking_uri(uri)
        mlflow.set_experiment("maintidoc-agent-evaluation")
        with mlflow.start_run(run_name=f"scenarios-{bilan['modele'].split('/')[-1]}"):
            mlflow.log_params(bilan["versions"])
            mlflow.log_metrics({k: v for k, v in bilan.items() if isinstance(v, (int, float))})
            mlflow.log_artifact(str(sortie))
    except Exception as exc:
        print(f"  MLflow indisponible : {type(exc).__name__}")


def main():
    from maintidoc.api.app import construire_agent
    from maintidoc.catalog import load_users
    from maintidoc.config import get_settings
    from maintidoc.indexation.encoders import build_encoders
    from maintidoc.indexation.stockage import open_asset_store
    from maintidoc.mcp_server.donnees import BaseMaintenance
    from maintidoc.recherche.search import Retriever
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sortie", type=Path, default=ROOT / "eval" / "resultats_scenarios.csv")
    ap.add_argument("--sorties-json", type=Path, default=ROOT / "eval" / "sorties")
    a = ap.parse_args()
    s = get_settings()
    t, i = build_encoders(s)
    service = construire_agent(Retriever(s, t, i), load_users(), open_asset_store(s))
    service.dep.moteur.search(load_users()["u_resp_01"], "préchauffage", k=1)    # hors mesure
    base = BaseMaintenance(s.database_url or str(s.index_dir / "maintenance.sqlite"))
    b = evaluer(service, base, a.sortie, a.sorties_json)["bilan"]
    print(json.dumps({k: v for k, v in b.items() if k != "versions"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
