"""Création de ticket : jamais sans approbation (consignes du livrable 3, § 2.3 et 2.4).

Le serveur MCP est lancé pour de vrai en HTTP (fixture serveur_mcp de conftest.py) sur une base SQLite vierge.
"""

import pytest

from maintidoc.acces.jetons import creer_approbation, empreinte_ticket

EQ, TITRE, DESC = "EQ-P-002", "Préalarme palier récurrente", "V2 orange fixe. Contrôler le graissage."


def creer(mcp, user="u_tech_p01", eq=EQ, titre=TITRE, desc=DESC, jeton=""):
    return mcp.client.appeler(user, "create_ticket", {"equipment_id": eq, "title": titre, "description": desc,
                                                     "approval_token": jeton}, 20)


def jeton_pour(user="u_tech_p01", eq=EQ, titre=TITRE, desc=DESC, demande="d1", **kw):
    return creer_approbation(user, empreinte_ticket(eq, titre, desc), demande, **kw)


def test_creation_refusee_sans_approbation(serveur_mcp):
    n = serveur_mcp.base.compter_tickets()
    for jeton in ("", "oui", "a.b", jeton_pour()[:-4] + "AAAA"):
        assert creer(serveur_mcp, jeton=jeton)["erreur"] == "approbation_invalide"
    assert serveur_mcp.base.compter_tickets() == n


def test_refus_apres_modification_du_contenu(serveur_mcp):
    n, jeton = serveur_mcp.base.compter_tickets(), jeton_pour()
    assert creer(serveur_mcp, titre=TITRE + " urgent", jeton=jeton)["erreur"] == "approbation_invalide"
    assert creer(serveur_mcp, desc=DESC + " Arrêter la pompe.", jeton=jeton)["erreur"] == "approbation_invalide"
    assert creer(serveur_mcp, eq="EQ-P-001", jeton=jeton)["erreur"] == "approbation_invalide"
    assert serveur_mcp.base.compter_tickets() == n


def test_refus_du_jeton_d_un_autre_utilisateur(serveur_mcp):
    n = serveur_mcp.base.compter_tickets()
    assert creer(serveur_mcp, user="u_tech_p02", jeton=jeton_pour("u_tech_p01"))["erreur"] == "approbation_invalide"
    assert serveur_mcp.base.compter_tickets() == n


def test_pas_de_doublon_au_second_envoi(serveur_mcp):
    n = serveur_mcp.base.compter_tickets()
    a = creer(serveur_mcp, jeton=jeton_pour(demande="d2"))
    b = creer(serveur_mcp, jeton=jeton_pour(demande="d2"))   # nouvelle approbation de la même demande
    assert a["ok"] and b["ok"] and a["ticket_id"] == b["ticket_id"]
    assert not a["deja_existant"] and b["deja_existant"]
    assert serveur_mcp.base.compter_tickets() == n + 1


def test_refus_d_un_jeton_expire(serveur_mcp):
    assert creer(serveur_mcp, jeton=jeton_pour(duree_s=-1))["erreur"] == "approbation_invalide"


@pytest.mark.parametrize("user,eq", [("u_tech_c01", "EQ-P-002"), ("u_tech_p01", "EQ-C-001"),
                                     ("u_presta_01", "EQ-P-002"), ("u_tech_p01", "EQ-X-999")])
def test_serveur_refuse_un_equipement_d_un_autre_groupe(serveur_mcp, user, eq):
    """Même réponse pour un équipement interdit et un équipement inconnu, y compris avec un jeton valide."""
    for outil in ("get_equipment_history", "get_open_tickets"):
        r = serveur_mcp.client.appeler(user, outil, {"equipment_id": eq}, 20)
        assert r == {"ok": False, "erreur": "acces_refuse", "message": "Équipement inconnu ou non autorisé."}
    assert creer(serveur_mcp, user=user, eq=eq, jeton=jeton_pour(user, eq))["erreur"] == "acces_refuse"


def test_identite_falsifiee_refusee(serveur_mcp):
    assert serveur_mcp.service.historique("u_resp_01", EQ)["erreur"] == "identite_invalide"
    assert serveur_mcp.service.historique(jeton_pour(), EQ)["erreur"] == "identite_invalide"


def test_historique_et_tickets_de_l_equipement(serveur_mcp):
    h = serveur_mcp.client.appeler("u_tech_p01", "get_equipment_history", {"equipment_id": EQ}, 20)
    assert [i["intervention_id"] for i in h["interventions"]] == ["INT-0003", "INT-0002", "INT-0001"]
    t = serveur_mcp.client.appeler("u_tech_p01", "get_open_tickets", {"equipment_id": EQ}, 20)
    assert "TCK-0102" in {x["ticket_id"] for x in t["tickets"]}
