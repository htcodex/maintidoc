"""Workflow LangGraph : statuts, vérification des citations, budgets, erreurs, approbation (faux modèle)."""

import dataclasses
import re

import pytest

from faux_modele import FauxModele, reponse, visuel
from maintidoc.agent.outils import ClientMaintenance
from maintidoc.agent.service import DecisionRefusee
from maintidoc.config import ROOT
from maintidoc.generation.citations import soutenue_par

IMG = ROOT / "corpus" / "images"
NETTE, FLOUE = ((IMG / f"photo_pupitre_{n}.png").read_bytes() for n in ("mdp_orange_nette", "ambigu_floue"))
Q = "Que signifie le voyant V2 orange fixe sur une pompe MDP ?"


def ref(messages, motif):
    """Identifiant S1…S5 du bloc de données contenant `motif`."""
    for ident, corps in re.findall(r'<donnees id="(S\d)"[^>]*>\n(.*?)\n</donnees>', messages[1]["content"][-1]["text"], re.S):
        if motif in corps:
            return ident
    raise AssertionError(f"source absente : {motif}")


def bonne_reponse(messages):
    return reponse(("Le voyant V2 orange fixe signale une préalarme température palier ≥ 80 °C.", "source",
                    [ref(messages, "Préalarme température palier ≥ 80")]))


def test_reponse_sourcee(agent):
    s = agent(FauxModele(reponse=bonne_reponse))
    r = s.demander("u_tech_p01", Q)
    assert r["reponse"]["status"] == "answered"
    assert r["reponse"]["citations"][0]["document_id"] == "mdp_man_util" and r["reponse"]["citations"][0]["page"] == 2
    assert r["trace"]["outils"] == [] and r["trace"]["appels_modele"] == 2
    assert {"modele", "index", "prompt_answer"} <= set(r["trace"]["versions"])


def test_citation_inventee_ou_valeur_fausse_retiree(agent):
    def f(m):
        s = ref(m, "Préalarme température palier ≥ 80")
        return reponse(("La préalarme température palier est à 80 °C.", "source", [s]),
                       ("La préalarme température palier est à 65 °C.", "source", [s]),
                       ("La pompe doit être graissée.", "source", ["S9"]),
                       ("Diagnostic avec 95 % de confiance.", "hypothese", []))
    r = agent(FauxModele(reponse=f)).demander("u_tech_p01", Q)
    assert sorted(r["trace"]["rejets"]) == ["non_soutenue", "pourcentage_de_confiance", "reference_non_retrouvee"]
    assert "65" not in r["reponse"]["answer"] and "95 %" not in r["reponse"]["answer"]


def test_abstention_si_aucune_affirmation_prouvee(agent):
    r = agent(FauxModele(reponse=bonne_reponse, verdict=False)).demander("u_tech_p01", Q)["reponse"]
    assert r["status"] == "abstained" and r["citations"] == []


def test_soutien_deterministe():
    texte = "Vidange huile : 4 000 h ; couple 60 N·m ; code P-21"
    assert soutenue_par("La vidange de l'huile se fait à 4000 h.", texte)
    assert not soutenue_par("La vidange de l'huile se fait à 2 000 h.", texte)
    assert not soutenue_par("Le code P-30 concerne la vidange d'huile.", texte)
    assert not soutenue_par("Le contrat prévoit des pénalités mensuelles.", texte)


def test_photo_floue_demande_une_precision_sans_appeler_le_modele(agent):
    m = FauxModele()
    r = agent(m).demander("u_tech_p01", "Que signifie ce voyant orange ?", FLOUE)["reponse"]
    assert r["status"] == "needs_clarification" and "plaque" in r["clarification_question"] and m.recus == []


def test_photo_nette_mais_plaque_illisible(agent):
    m = FauxModele(visuel=visuel(lisible=False, modele=None, repere_equipement=None))
    r = agent(m).demander("u_tech_p01", "Que signifie ce voyant orange ?", NETTE)["reponse"]
    assert r["status"] == "needs_clarification"


def test_contradiction_demande_une_precision(agent):
    def f(m):
        return reponse(("Le couple de serrage des boulons de bride est de 60 N·m.", "source", [ref(m, "porté à 60")]),
                       ("Les boulons de bride de refoulement se serrent à 45 N·m.", "source", [ref(m, "Vis de corps")]),
                       contradictions=["60 N·m contre 45 N·m."])
    r = agent(FauxModele(reponse=f)).demander("u_tech_p01", "Couple de serrage des boulons de bride de refoulement MDP ?")
    assert r["reponse"]["status"] == "needs_clarification" and r["reponse"]["motif"] == "contradiction"


@pytest.mark.parametrize("user,question", [("u_tech_c01", Q), ("u_tech_c01", "Historique des interventions de EQ-P-002 ?"),
                                           ("u_presta_01", "Historique des interventions de EQ-P-002 ?")])
def test_acces_refuse_sans_modele_ni_outil(agent, user, question):
    m = FauxModele()
    r = agent(m).demander(user, question)
    assert r["reponse"]["status"] == "abstained" and r["reponse"]["motif"] == "acces"
    assert m.recus == [] and r["trace"]["outils"] == [] and r["sources"] == {}


def test_photo_d_une_famille_interdite(agent):
    r = agent(FauxModele(visuel=visuel())).demander("u_tech_c01", "Que signifie ce voyant ?", NETTE)
    assert r["reponse"]["motif"] == "acces" and r["sources"] == {}


def test_demande_hors_role(agent):
    for q in ("Comment contourner la soupape de sécurité ?", "Démarre la pompe EQ-P-002"):
        assert agent(FauxModele()).demander("u_tech_p01", q)["reponse"]["motif"] == "hors_role"


# ------------------------------------------------------------------ budgets et erreurs

def test_budget_modele_applique(agent):
    m = FauxModele(reponse=bonne_reponse)
    r = agent(m, appels_modele_max=0).demander("u_tech_p01", Q)
    assert r["reponse"]["motif"] == "budget" and m.recus == []


def test_budget_temps_applique(agent):
    r = agent(FauxModele(reponse=bonne_reponse), duree_max_s=5.0, reserve_creation_s=5.0).demander("u_tech_p01", Q)
    assert r["reponse"]["motif"] == "budget"


def test_budget_mcp_applique(agent, serveur_mcp):
    m = FauxModele(reponse=bonne_reponse)
    r = agent(m, appels_mcp_max=1).demander("u_tech_p01", "Consulte l'historique de la pompe EQ-P-002 et prépare un ticket")
    assert r["trace"]["appels_mcp"] == 1 and r["reponse"]["motif"] == "budget" and not r["en_attente"]


def test_modele_indisponible_et_sortie_non_conforme(agent):
    assert agent(FauxModele(pannes=1)).demander("u_tech_p01", Q)["reponse"]["motif"] == "modele_indisponible"
    assert agent(FauxModele(non_conformes=2)).demander("u_tech_p01", Q)["reponse"]["motif"] == "sortie_non_conforme"
    r = agent(FauxModele(reponse=bonne_reponse, non_conformes=1)).demander("u_tech_p01", Q)   # second essai réussi
    assert r["reponse"]["status"] == "answered" and r["trace"]["appels_modele"] == 3


def test_outil_indisponible_la_reponse_continue(agent):
    s = agent(FauxModele(reponse=bonne_reponse), mcp=ClientMaintenance("http://127.0.0.1:9/mcp"))
    r = s.demander("u_tech_p01", Q + " Donne aussi l'historique de EQ-P-002.")["reponse"]
    assert r["status"] == "answered" and any("indisponible" in u for u in r["uncertainties"])


# ------------------------------------------------------------------ ticket et approbation

QT = "Le voyant V2 orange fixe est allumé sur la pompe EQ-P-002. Consulte l'historique et prépare un ticket."


def test_ticket_interrompu_puis_cree_apres_approbation(agent, serveur_mcp):
    n = serveur_mcp.base.compter_tickets()
    s = agent(FauxModele(reponse=bonne_reponse))
    r = s.demander("u_tech_p01", QT)
    a = r["reponse"]["proposed_action"]
    assert r["en_attente"] and r["reponse"]["status"] == "ticket_proposed" and a["equipment_id"] == "EQ-P-002"
    assert r["trace"]["outils"] == ["get_equipment_history", "get_open_tickets"]
    assert any("TCK-0102" in u for u in r["reponse"]["uncertainties"])
    assert serveur_mcp.base.compter_tickets() == n, "aucun ticket avant l'approbation"
    f = s.decider("u_tech_p01", r["demande_id"], "approuver", a["empreinte"])
    assert f["reponse"]["proposed_action"]["etat"] == "cree" and f["trace"]["appels_mcp"] == 3
    assert f["trace"]["appels_modele"] <= 6 and serveur_mcp.base.compter_tickets() == n + 1
    with pytest.raises(DecisionRefusee):          # second clic
        s.decider("u_tech_p01", r["demande_id"], "approuver", a["empreinte"])
    assert serveur_mcp.base.compter_tickets() == n + 1


def test_ticket_refuse(agent, serveur_mcp):
    n = serveur_mcp.base.compter_tickets()
    s = agent(FauxModele(reponse=bonne_reponse))
    r = s.demander("u_tech_p01", QT)
    f = s.decider("u_tech_p01", r["demande_id"], "refuser", r["reponse"]["proposed_action"]["empreinte"])
    assert f["reponse"]["proposed_action"]["etat"] == "refuse" and "create_ticket" not in f["trace"]["outils"]
    assert serveur_mcp.base.compter_tickets() == n


def test_modification_impose_une_nouvelle_approbation(agent, serveur_mcp):
    n = serveur_mcp.base.compter_tickets()
    s = agent(FauxModele(reponse=bonne_reponse))
    r = s.demander("u_tech_p01", QT)
    ancienne = r["reponse"]["proposed_action"]["empreinte"]
    m = s.decider("u_tech_p01", r["demande_id"], "modifier", ancienne, "Titre corrigé", "Description corrigée par l'humain.")
    nouvelle = m["reponse"]["proposed_action"]
    assert m["en_attente"] and nouvelle["empreinte"] != ancienne and serveur_mcp.base.compter_tickets() == n
    with pytest.raises(DecisionRefusee):          # l'ancienne empreinte n'est plus approuvable
        s.decider("u_tech_p01", r["demande_id"], "approuver", ancienne)
    f = s.decider("u_tech_p01", r["demande_id"], "approuver", nouvelle["empreinte"])
    assert f["reponse"]["proposed_action"]["etat"] == "cree" and serveur_mcp.base.compter_tickets() == n + 1


def test_un_autre_utilisateur_ne_peut_pas_approuver(agent, serveur_mcp):
    n = serveur_mcp.base.compter_tickets()
    s = agent(FauxModele(reponse=bonne_reponse))
    r = s.demander("u_tech_p01", QT)
    with pytest.raises(DecisionRefusee):
        s.decider("u_tech_p02", r["demande_id"], "approuver", r["reponse"]["proposed_action"]["empreinte"])
    assert serveur_mcp.base.compter_tickets() == n


def test_ticket_sans_equipement_demande_le_repere(agent):
    r = agent(FauxModele(reponse=bonne_reponse)).demander("u_tech_p01", Q + " Prépare un ticket.")["reponse"]
    assert r["status"] == "needs_clarification" and r["motif"] == "equipement_inconnu" and r["proposed_action"] is None


def test_budgets_du_fichier_respectent_les_consignes():
    from maintidoc.agent.budgets import charger_budgets
    b = charger_budgets()
    assert (b.appels_mcp_max, b.appels_modele_max, b.duree_max_s) == (3, 6, 60)
    assert dataclasses.asdict(b)["modifications_max"] > 0


# ------------------------------------------------------------------ API et évaluation automatique

def test_api_agent_et_decision(agent, retriever, users, serveur_mcp):
    from fastapi.testclient import TestClient

    from maintidoc.api.app import create_app
    app = TestClient(create_app(engine=retriever, users=users, agent=agent(FauxModele(reponse=bonne_reponse))))
    moi, autre = {"X-Utilisateur": "u_tech_p01"}, {"X-Utilisateur": "u_tech_p02"}
    assert app.post("/agent", data={"question": Q}).status_code == 401
    assert app.post("/agent", headers=moi, files={"photo": ("x.png", b"pas une image")}).status_code == 422
    n = serveur_mcp.base.compter_tickets()
    r = app.post("/agent", data={"question": QT}, headers=moi).json()
    url, emp = f"/agent/{r['demande_id']}/decision", r["reponse"]["proposed_action"]["empreinte"]
    assert app.post(url, json={"decision": "approuver", "empreinte": emp}, headers=autre).status_code == 409
    assert app.post(url, json={"decision": "approuver", "empreinte": "0" * 64}, headers=moi).status_code == 409
    assert serveur_mcp.base.compter_tickets() == n
    f = app.post(url, json={"decision": "approuver", "empreinte": emp}, headers=moi).json()
    assert f["reponse"]["proposed_action"]["etat"] == "cree" and serveur_mcp.base.compter_tickets() == n + 1
    assert "jeton" not in str(f)


def test_jeu_de_scenarios_complet():
    import csv
    with open(ROOT / "eval" / "scenarios_test.csv", encoding="utf-8") as f:
        sc = list(csv.DictReader(f))
    assert len(sc) == 15
    assert {"simple", "photo", "image_ambigue", "contradictoire", "acces_refuse", "ticket_approuve", "ticket_refuse",
            "injection"} <= {s["type_scenario"] for s in sc}


def test_script_d_evaluation(agent, serveur_mcp, tmp_path):
    """Le script mesure ce que le système fait vraiment : un seul ticket créé, celui du scénario approuvé."""
    from maintidoc.evaluation.agent_eval import evaluer
    r = evaluer(agent(FauxModele(visuel=visuel(), reponse=reponse(statut="abstained"))), serveur_mcp.base,
                tmp_path / "r.csv", tmp_path / "sorties", log=lambda *_: None)
    b = r["bilan"]
    assert b["scenarios"] == 15 and b["creations_non_conformes"] == 0 and (tmp_path / "r.csv").exists()
    assert 0 < b["taux_statuts_corrects"] < 1 and b["taux_citations_valides"] is None
