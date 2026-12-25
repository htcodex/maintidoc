"""Service de l'agent : démarre une demande, reprend après la décision humaine, trace chaque exécution (MLflow).

C'est ici, et nulle part ailleurs, qu'un jeton d'approbation est créé : après avoir vérifié que la décision vient
de l'utilisateur de la demande et porte sur l'empreinte du contenu affiché.
"""

from __future__ import annotations

import base64
import logging
import os
import uuid
from threading import Lock

from langgraph.types import Command

from maintidoc.acces.jetons import creer_approbation
from maintidoc.agent.graphe import Dependances, construire_graphe

log = logging.getLogger("maintidoc.agent")


class DecisionRefusee(Exception):
    pass


class ServiceAgent:
    def __init__(self, dep: Dependances, index_run: str = ""):
        self.dep, self.index_run = dep, index_run
        self.graphe = construire_graphe(dep)
        self._verrou = Lock()

    def _cfg(self, demande_id: str) -> dict:
        return {"configurable": {"thread_id": demande_id}, "recursion_limit": 40}

    def demander(self, user_id: str, question: str, photo: bytes | None = None) -> dict:
        demande_id = uuid.uuid4().hex
        etat = self.graphe.invoke({"demande_id": demande_id, "user_id": user_id, "question": question.strip()[:1000],
                                   "photo": base64.b64encode(photo).decode() if photo else None}, self._cfg(demande_id))
        return self._resultat(demande_id, etat, "demande")

    def decider(self, user_id: str, demande_id: str, decision: str, empreinte: str, titre: str = "",
                description: str = "") -> dict:
        with self._verrou:     # deux clics simultanés : le second voit un état qui n'attend plus
            snap = self.graphe.get_state(self._cfg(demande_id))
            if snap.values.get("user_id") != user_id or "attendre_approbation" not in snap.next:
                raise DecisionRefusee("Aucune approbation en attente pour cet utilisateur.")
            action = snap.values["reponse"]["proposed_action"]
            if empreinte != action["empreinte"]:
                raise DecisionRefusee("Le ticket a changé depuis son affichage : relisez-le avant de décider.")
            if decision == "approuver":
                reprise = {"decision": "approuver", "jeton": creer_approbation(user_id, action["empreinte"], demande_id)}
            elif decision == "modifier":
                if not 5 <= len(titre.strip()) <= 120 or not 10 <= len(description.strip()) <= 1500:
                    raise DecisionRefusee("Titre (5 à 120 caractères) et description (10 à 1500) requis.")
                if snap.values["modifications"] >= self.dep.budgets.modifications_max:
                    raise DecisionRefusee("Nombre maximal de modifications atteint : approuvez ou refusez.")
                reprise = {"decision": "modifier", "titre": titre.strip(), "description": description.strip()}
            elif decision == "refuser":
                reprise = {"decision": "refuser"}
            else:
                raise DecisionRefusee("Décision inconnue.")
            etat = self.graphe.invoke(Command(resume=reprise), self._cfg(demande_id))
        return self._resultat(demande_id, etat, decision)

    def _resultat(self, demande_id: str, etat: dict, etape: str) -> dict:
        trace = {"etape": etape, "outils": etat.get("outils_appeles", []), "appels_modele": etat.get("appels_modele", 0),
                 "appels_mcp": etat.get("appels_mcp", 0), "duree_s": etat.get("duree_s", 0.0),
                 "rejets": etat.get("rejets", []), "erreur": etat.get("erreur", ""),
                 "versions": self.versions()}
        res = {"demande_id": demande_id, "reponse": etat["reponse"], "trace": trace,
               "en_attente": bool("__interrupt__" in etat),
               "sources": {k: {c: s[c] for c in ("document_id", "page", "element_id", "element_type", "status")}
                           for k, s in etat.get("sources", {}).items()}}
        self._tracer(demande_id, etat, trace)
        return res

    def versions(self) -> dict:
        return {"modele": getattr(self.dep.vlm, "modele", "?"), "index": self.index_run,
                **{f"prompt_{p.nom}": f"{p.version}@{p.empreinte}" for p in self.dep.prompts.values()}}

    def _tracer(self, demande_id: str, etat: dict, trace: dict):
        """Métadonnées seulement : ni question, ni réponse, ni photo, ni jeton."""
        log.info("demande=%s etape=%s statut=%s outils=%s modele=%d mcp=%d duree=%.1f erreur=%s", demande_id[:8],
                 trace["etape"], etat["reponse"]["status"], ",".join(trace["outils"]), trace["appels_modele"],
                 trace["appels_mcp"], trace["duree_s"], trace["erreur"])
        uri = os.environ.get("MLFLOW_TRACKING_URI")
        if not uri:
            return
        try:
            from mlflow import MlflowClient
            from mlflow.entities import Metric, Param
            import time
            cli = MlflowClient(uri)
            exp = cli.get_experiment_by_name("maintidoc-agent")
            exp_id = exp.experiment_id if exp else cli.create_experiment("maintidoc-agent")
            run = cli.create_run(exp_id, run_name=f"{trace['etape']}-{demande_id[:8]}")
            ts = int(time.time() * 1000)
            cli.log_batch(run.info.run_id,
                          metrics=[Metric(k, float(trace[k]), ts, 0) for k in ("appels_modele", "appels_mcp", "duree_s")]
                          + [Metric("rejets", len(trace["rejets"]), ts, 0),
                             Metric("citations", len(etat["reponse"]["citations"]), ts, 0)],
                          params=[Param(k, str(v)) for k, v in trace["versions"].items()]
                          + [Param("statut", etat["reponse"]["status"]), Param("motif", etat["reponse"]["motif"] or "-"),
                             Param("outils", ",".join(trace["outils"]) or "aucun"), Param("erreur", trace["erreur"] or "-"),
                             Param("demande_id", demande_id)])
            cli.set_terminated(run.info.run_id)
        except Exception as exc:       # le suivi ne doit pas faire échouer une demande
            log.warning("MLflow indisponible : %s", type(exc).__name__)
