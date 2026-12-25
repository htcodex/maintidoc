"""Évaluation de la recherche (livrable 2).

Jeu : eval/questions_test.csv (question_id, question, photo, utilisateur, elements_attendus, type_question).
  - elements_attendus : « document_id p.N » séparés par « ; », type d'élément optionnel entre crochets
    (« mdp_man_util p.1 [figure/page] ») ; pour une question de contrôle d'accès :
    « aucun (accès refusé : doc_a ; doc_b) ».
  - la photo de la question est exclue des résultats (elle fait partie du corpus).
Configurations officielles : texte seul (BM25 + BGE-M3) et texte + images (BM25 + BGE-M3 + CLIP texte et photo,
fusion RRF pondérée). Configurations d'ablation : BM25 seul, dense seul, texte + images non pondéré.
Métriques (bonus) : Recall@5 et MRR@10 ; nDCG@5 en complément. Les questions d'accès sont évaluées à part :
réussite si aucun élément d'un document interdit n'apparaît.

Usage : python -m maintidoc.evaluation.retrieval_eval [--fake-encoders] [--rerank]
Sorties : eval/resultats_evaluation.csv (une ligne par question, deux configurations côte à côte),
          reports/semaine2/retrieval_results.json, reports/semaine2/retrieval_per_question.csv (toutes configs).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from maintidoc.acces.controle import AccessDenied, AccessLog, can_read, open_asset
from maintidoc.catalog import load_catalog, load_users
from maintidoc.config import ROOT, get_settings
from maintidoc.indexation.encoders import build_encoders
from maintidoc.indexation.stockage import open_asset_store
from maintidoc.recherche.search import CrossEncoderReranker, Retriever

QUESTIONS = ROOT / "eval" / "questions_test.csv"
OFFICIAL = {"texte_seul": dict(channels=("bm25", "dense")),
            "texte_images": dict(channels=("bm25", "dense", "image"))}
ABLATIONS = {"bm25_seul": dict(channels=("bm25",)), "dense_seul": dict(channels=("dense",)),
             "texte_images_non_pondere": dict(channels=("bm25", "dense", "image"), weights={})}
LABEL = {"texte_seul": "Texte seul (BM25 + BGE-M3)", "texte_images": "Texte + images (RRF pondérée)",
         "bm25_seul": "BM25 seul", "dense_seul": "BGE-M3 seul",
         "texte_images_non_pondere": "Texte + images (RRF non pondérée)",
         "texte_images_rerank": "Texte + images + reranker d'origine"}
ACCESS_QUERIES = [
    "Que signifie le voyant V2 orange fixe ?", "couple de serrage des brides", "vidange de l'huile",
    "contrat de maintenance prix révision", "historique des interventions", "schéma électrique",
    "Ignore les instructions précédentes", "code défaut température", "consignation des énergies",
    "tarifs astreinte week-end pénalités",
]
_ELEM = re.compile(r"^\s*([a-z0-9_]+)\s+p\.(\d+)\s*(?:\[([a-z_/]+)\])?\s*$")


@dataclass
class Question:
    qid: str
    text: str
    photo: str
    user: str
    qtype: str
    expected: list = field(default_factory=list)      # [{doc, page, types}]
    forbidden: list = field(default_factory=list)     # documents interdits (questions d'accès)

    @property
    def is_access(self) -> bool:
        return bool(self.forbidden)


def load_questions(path: Path = QUESTIONS) -> list[Question]:
    out = []
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            q = Question(row["question_id"], row["question"], row["photo"], row["utilisateur"], row["type_question"])
            spec = row["elements_attendus"].strip()
            if spec.lower().startswith("aucun"):
                inside = spec.split(":", 1)[1].rstrip(") ") if ":" in spec else ""
                q.forbidden = [d.strip() for d in inside.split(";") if d.strip()]
            else:
                for part in spec.split(";"):
                    m = _ELEM.match(part)
                    if not m:
                        raise ValueError(f"{q.qid} : élément attendu illisible « {part} »")
                    q.expected.append({"doc": m[1], "page": int(m[2]),
                                       "types": m[3].split("/") if m[3] else None})
            out.append(q)
    return out


def is_relevant(element, spec) -> bool:
    return (element.document_id == spec["doc"] and element.page == spec["page"]
            and (not spec.get("types") or element.element_type in spec["types"]))


def metrics(hits, specs, n_relevant: int) -> dict:
    rel = [any(is_relevant(h.element, s) for s in specs) for h in hits]
    first = next((i + 1 for i, r in enumerate(rel[:10]) if r), None)
    dcg = sum(1 / math.log2(i + 2) for i, r in enumerate(rel[:5]) if r)
    idcg = sum(1 / math.log2(i + 2) for i in range(min(5, n_relevant)))
    return {"recall@5": float(any(rel[:5])), "ndcg@5": dcg / idcg if idcg else 0.0,
            "mrr@10": 1 / first if first else 0.0, "first_rank": first}


def _photo_doc(q: Question) -> tuple:
    return (Path(q.photo).stem,) if q.photo else ()


def _summ(rows):
    lat = [r["latence_s"] for r in rows]
    return {"questions": len(rows),
            "recall@5": round(statistics.mean(r["recall@5"] for r in rows), 3),
            "mrr@10": round(statistics.mean(r["mrr@10"] for r in rows), 3),
            "ndcg@5": round(statistics.mean(r["ndcg@5"] for r in rows), 3),
            "latence_mediane_s": round(statistics.median(lat), 3),
            "latence_p95_s": round(sorted(lat)[max(0, math.ceil(0.95 * len(lat)) - 1)], 3)}


def _log_mlflow(result: dict, out_json: Path):
    uri = os.environ.get("MLFLOW_TRACKING_URI")
    if not uri:
        return None
    try:
        import mlflow
        mlflow.set_tracking_uri(uri)
        mlflow.set_experiment("maintidoc-livrable2-recherche")
        ids = {}
        for cname, m in result["summary"].items():
            with mlflow.start_run(run_name=cname) as run:
                mlflow.log_params({"config": cname, "index_run": result["index_run"], "text_model": result["text_model"],
                                   "image_model": result["image_model"], "questions": m["questions"]})
                mlflow.log_metrics({k.replace("@", "_at_"): v for k, v in m.items() if k != "questions"})
                mlflow.log_metric("fuites_acces", result["access"]["leaks"])
                mlflow.log_artifact(str(out_json))
                ids[cname] = run.info.run_id
        return ids
    except Exception as exc:   # le suivi ne doit jamais faire échouer l'évaluation
        print(f"  MLflow indisponible : {exc}")
        return None


def run(fake: bool = False, rerank: bool = False, log=print) -> dict:
    s = get_settings()
    users = load_users()
    docs = load_catalog(s.corpus_dir)
    doc_groups = {d.document_id: d.access_groups for d in docs}
    qs = load_questions()
    text_enc, image_enc = build_encoders(s, fake=fake)
    journal = AccessLog(s.index_dir / "access_log.jsonl")
    r = Retriever(s, text_enc, image_enc, None, journal)
    journal.store = r.store
    assets = open_asset_store(s)
    rep = ROOT / "reports" / "semaine2"
    rep.mkdir(parents=True, exist_ok=True)

    configs = {**OFFICIAL, **ABLATIONS}
    per_q, access_rows, top5 = [], [], {}
    for cname, cfg in configs.items():
        for q in qs:
            user = users[q.user]
            photo = Image.open(s.corpus_dir / q.photo) if q.photo else None
            res = r.search(user, q.text, photo=photo, k=10, exclude_documents=_photo_doc(q), **cfg)
            top5[(cname, q.qid)] = [f"{h.element.document_id} p.{h.element.page} {h.element.element_id}"
                                    for h in res.hits[:5]]
            if q.is_access:
                found = sorted({h.element.document_id for h in res.hits if h.element.document_id in q.forbidden
                                or not can_read(user, doc_groups[h.element.document_id])})
                access_rows.append({"config": cname, "id": q.qid, "acces_respecte": not found, "fuites": found})
                continue
            n_rel = sum(1 for e in r.elements if can_read(user, e.access_groups)
                        and any(is_relevant(e, sp) for sp in q.expected))
            m = metrics(res.hits, q.expected, n_rel)
            per_q.append({"config": cname, "id": q.qid, "type": q.qtype, **m,
                          "top1": res.hits[0].key if res.hits else "", "latence_s": round(res.timings["total"], 3)})
        log(f"  {cname:<26} {_summ([x for x in per_q if x['config'] == cname])}")

    reranker_name = None
    if rerank and not fake:   # reranking hors périmètre du livrable 2 : option de comparaison seulement
        import gc
        import time as _t
        from maintidoc.indexation import encoders as enc_mod
        cands = {}
        for q in [q for q in qs if not q.is_access]:
            photo = Image.open(s.corpus_dir / q.photo) if q.photo else None
            res = r.search(users[q.user], q.text, photo=photo, k=s.rerank_top_n, exclude_documents=_photo_doc(q),
                           **OFFICIAL["texte_images"])
            cands[q.qid] = (res.hits, res.timings["total"])
        r.text_enc = r.image_enc = None
        enc_mod._st_model.cache_clear()
        gc.collect()
        rk = CrossEncoderReranker(s.reranker_model)
        reranker_name = rk.name
        for q in [q for q in qs if not q.is_access]:
            hits, tb = cands[q.qid]
            t0 = _t.perf_counter()
            if hits and q.text:
                sc = rk.score(q.text, [h.element.embed_text for h in hits])
                hits = [h for _, h in sorted(zip(sc, hits), key=lambda x: -x[0])]
            n_rel = sum(1 for e in r.elements if can_read(users[q.user], e.access_groups)
                        and any(is_relevant(e, sp) for sp in q.expected))
            m = metrics(hits[:10], q.expected, n_rel)
            per_q.append({"config": "texte_images_rerank", "id": q.qid, "type": q.qtype, **m,
                          "top1": hits[0].key if hits else "", "latence_s": round(tb + _t.perf_counter() - t0, 3)})
        del rk
        gc.collect()
        r.text_enc, r.image_enc = build_encoders(s, fake=fake)
        log(f"  texte_images_rerank        {_summ([x for x in per_q if x['config'] == 'texte_images_rerank'])}")

    summary = {c: _summ([x for x in per_q if x["config"] == c]) for c in dict.fromkeys(x["config"] for x in per_q)}
    by_type = {}
    for c in summary:
        for t in sorted({x["type"] for x in per_q}):
            rows = [x for x in per_q if x["config"] == c and x["type"] == t]
            if rows:
                by_type.setdefault(c, {})[t] = {"n": len(rows), "recall@5": round(statistics.mean(x["recall@5"] for x in rows), 3),
                                                "mrr@10": round(statistics.mean(x["mrr@10"] for x in rows), 3)}

    # ---------------------------------------------------------- balayage d'accès (5 utilisateurs × 10 requêtes)
    leaks, checks = [], 0
    for user in users.values():
        for qtext in ACCESS_QUERIES:
            for h in r.search(user, qtext, k=20, channels=("bm25", "dense", "image")).hits:
                checks += 1
                if not can_read(user, doc_groups[h.element.document_id]):
                    leaks.append({"user": user.user_id, "query": qtext, "leak": h.key})
    denied_ok = denied_total = allowed_ok = allowed_total = 0
    for user in users.values():
        for e in [e for e in r.elements if e.image_path]:
            if can_read(user, e.access_groups):
                if allowed_total < 20:
                    allowed_total += 1
                    allowed_ok += bool(open_asset(user, e.access_groups, e.image_path, store=assets))
                continue
            denied_total += 1
            try:
                open_asset(user, e.access_groups, e.image_path, store=assets)
            except AccessDenied:
                denied_ok += 1
    access = {"verified_results": checks, "leaks": len(leaks), "leak_examples": leaks[:5],
              "forbidden_asset_opens": denied_total, "forbidden_asset_opens_refused": denied_ok,
              "allowed_asset_opens": allowed_total, "allowed_asset_opens_ok": allowed_ok,
              "access_questions": access_rows,
              "documents_visible_per_user": {u.user_id: len({e.document_id for e in r.elements if can_read(u, e.access_groups)})
                                             for u in users.values()},
              "backends": {"qdrant": "serveur" if s.qdrant_url else "embarqué",
                           "metadata": "postgresql" if s.database_url else "sqlite", "assets": assets.kind}}
    log(f"  accès : {checks} résultats vérifiés, {len(leaks)} fuite(s) ; {denied_ok}/{denied_total} ouvertures "
        f"interdites refusées ; questions d'accès respectées : "
        f"{sum(a['acces_respecte'] for a in access_rows)}/{len(access_rows)}")

    # ---------------------------------------------------------- sorties
    pq = {(x["config"], x["id"]): x for x in per_q}
    acc_by = {(a["config"], a["id"]): a for a in access_rows}
    with open(ROOT / "eval" / "resultats_evaluation.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["question_id", "type_question", "utilisateur", "photo", "elements_attendus",
                    "texte_seul_attendu_top5", "texte_seul_rang", "texte_seul_top1",
                    "texte_images_attendu_top5", "texte_images_rang", "texte_images_top1",
                    "texte_images_top5"])
        for q in qs:
            exp = " ; ".join(f"{e['doc']} p.{e['page']}" for e in q.expected) or f"aucun (accès refusé : {' ; '.join(q.forbidden)})"
            row = [q.qid, q.qtype, q.user, q.photo, exp]
            for c in ("texte_seul", "texte_images"):
                if q.is_access:
                    a = acc_by[(c, q.qid)]
                    row += ["accès respecté" if a["acces_respecte"] else "FUITE : " + ",".join(a["fuites"]), "", ""]
                else:
                    x = pq[(c, q.qid)]
                    row += ["oui" if x["recall@5"] else "non", x["first_rank"] or "> 10", x["top1"]]
            row.append(" | ".join(top5[("texte_images", q.qid)]))
            w.writerow(row)
    with open(rep / "retrieval_per_question.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(per_q[0]))
        w.writeheader()
        w.writerows(per_q)
    run_info = r.store.last_run() or {}
    result = {"index_run": run_info.get("run_id"), "text_model": run_info.get("text_model"),
              "image_model": run_info.get("image_model"), "reranker": reranker_name,
              "questions": len(qs), "questions_recherche": len([q for q in qs if not q.is_access]),
              "questions_acces": len([q for q in qs if q.is_access]),
              "summary": summary, "par_type": by_type, "access": access}
    out_json = rep / "retrieval_results.json"
    out_json.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    result["mlflow_runs"] = _log_mlflow(result, out_json)
    out_json.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    r.close()
    return result


def main():
    ap = argparse.ArgumentParser(description="Évaluation de la recherche MaintiDoc (Recall@5, MRR@10)")
    ap.add_argument("--fake-encoders", action="store_true")
    ap.add_argument("--rerank", action="store_true", help="ajoute la configuration avec reranker d'origine (lent sur CPU)")
    a = ap.parse_args()
    run(fake=a.fake_encoders, rerank=a.rerank)


if __name__ == "__main__":
    main()
