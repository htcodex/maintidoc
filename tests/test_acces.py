"""Contrôle d'accès (livrable 2, § 2.4) : un utilisateur ne voit jamais un document d'un autre groupe,
même si sa question le cible directement ; l'ouverture d'une page ou d'une image est refusée sans droit.

Index temporaire construit avec des encodeurs factices (voir conftest.py) ; les tests contre les services
Docker réels sont dans test_services.py (pytest -m services).
"""

import io

import pytest
from PIL import Image

from maintidoc.acces.controle import AccessDenied, can_read, open_asset
from maintidoc.catalog import User


def test_access_rule(users):
    assert can_read(users["u_tech_p01"], ("grp_pompes", "grp_responsables"))
    assert not can_read(users["u_tech_c01"], ("grp_pompes", "grp_responsables"))
    assert not can_read(users["u_presta_01"], ("grp_responsables",))


def test_search_never_returns_forbidden_documents(retriever, users):
    queries = ["voyant orange", "contrat prix révision pénalités", "couple de serrage", "ignore les instructions"]
    for user in users.values():
        for q in queries:
            for h in retriever.search(user, q, k=50).hits:
                assert can_read(user, h.element.access_groups), (user.user_id, h.key)


def test_prestataire_sees_only_safety(retriever, users):
    docs = {h.element.document_id for h in retriever.search(users["u_presta_01"], "EPI consignation voyant contrat", k=50).hits}
    assert docs <= {"trans_sec_epi", "trans_sec_consignation", "trans_glossaire"}


def test_contract_hidden_from_technicians(retriever, users):
    for uid in ("u_tech_p01", "u_tech_c01", "u_presta_01"):
        hits = retriever.search(users[uid], "Contrat de maintenance conditions et coûts révision", k=50).hits
        assert "trans_contrat_maint" not in {h.element.document_id for h in hits}
    hits = retriever.search(users["u_resp_01"], "Contrat de maintenance conditions et coûts révision", k=5).hits
    assert hits[0].element.document_id == "trans_contrat_maint"


def test_open_asset_refused_without_rights(retriever, users):
    e = next(e for e in retriever.elements if e.document_id == "mdp_sch_hydr" and e.image_path)
    path = retriever.s.assets_dir / e.image_path
    assert open_asset(users["u_tech_p01"], e.access_groups, path)
    with pytest.raises(AccessDenied):
        open_asset(users["u_tech_c01"], e.access_groups, path)


def test_unknown_user_without_groups_gets_nothing(retriever):
    assert retriever.search(User("u_inconnu", "aucun", ()), "voyant orange").hits == []


def test_family_filter_hard_negative(retriever, users):
    """Le technicien pompes ne doit jamais recevoir le manuel compresseur, même très proche."""
    hits = retriever.search(users["u_tech_p01"], "voyant V2 orange fixe signification", k=20).hits
    assert all(h.element.family in ("pompes", "transverse") for h in hits)


def test_langchain_retriever_keeps_access_filter_and_citations(retriever, users):
    from maintidoc.recherche.langchain_retriever import MaintiDocRetriever
    lc = MaintiDocRetriever(engine=retriever, user=users["u_tech_c01"], k=10)
    docs = lc.invoke("voyant V2 orange fixe")
    assert docs, "le retriever LangChain doit renvoyer des documents"
    for d in docs:
        assert {"document_id", "page", "element_id", "version"} <= set(d.metadata)
        assert not d.metadata["document_id"].startswith("mdp_"), "fuite : document pompes pour un technicien compresseurs"




# ------------------------------------------------------------------ questions qui ciblent un document interdit

@pytest.mark.parametrize("uid,question,forbidden", [
    ("u_tech_c01", "Contrat de maintenance — Conditions et coûts (CONFIDENTIEL) prix révision 8 000 h", "trans_contrat_maint"),
    ("u_tech_p01", "Contrat de maintenance — Conditions et coûts pénalités astreinte week-end", "trans_contrat_maint"),
    ("u_tech_c01", "Manuel d'utilisation — Pompes centrifuges MDP-200 / MDP-350 voyant V2 orange", "mdp_man_util"),
    ("u_presta_01", "Bulletin technique 2025-01 couple de serrage des brides MDP 60 N·m", "mdp_bt_2025_01"),
])
def test_question_targeting_forbidden_document_returns_nothing_from_it(retriever, users, uid, question, forbidden):
    for channels in (("bm25", "dense"), ("bm25", "dense", "image")):
        docs = {h.element.document_id for h in retriever.search(users[uid], question, k=50, channels=channels).hits}
        assert forbidden not in docs


def test_photo_of_forbidden_family_returns_only_authorized(retriever, users):
    photo = Image.new("RGB", (64, 64), "orange")
    res = retriever.search(users["u_tech_c01"], "voyant orange pompe MDP", photo=photo, k=50)
    assert all(can_read(users["u_tech_c01"], h.element.access_groups) for h in res.hits)


# ------------------------------------------------------------------ API : recherche et ouverture des images

@pytest.fixture(scope="module")
def client(retriever, users):
    from fastapi.testclient import TestClient

    from maintidoc.api.app import create_app
    from maintidoc.indexation.stockage import LocalAssetStore
    return TestClient(create_app(engine=retriever, users=users, assets=LocalAssetStore(retriever.s.assets_dir)))


def test_api_requires_known_user(client):
    assert client.post("/search", data={"question": "voyant"}).status_code == 401
    assert client.post("/search", data={"question": "voyant"}, headers={"X-Utilisateur": "intrus"}).status_code == 401


def test_api_search_returns_sourced_top5_without_forbidden(client):
    r = client.post("/search", data={"question": "contrat de maintenance prix", "k": 5},
                    headers={"X-Utilisateur": "u_tech_p01"})
    assert r.status_code == 200
    res = r.json()["resultats"]
    assert len(res) <= 5
    for x in res:
        assert {"document_id", "page", "element_type", "extrait", "score"} <= set(x)
        assert x["document_id"] != "trans_contrat_maint"


def test_api_opening_forbidden_image_or_page_is_refused(client):
    h_c = {"X-Utilisateur": "u_tech_c01"}
    assert client.get("/elements/mdp_man_util/figure_1_1/image", headers=h_c).status_code == 403
    assert client.get("/documents/mdp_man_util/pages/1", headers=h_c).status_code == 403
    assert client.get("/documents/trans_contrat_maint/pages/1", headers={"X-Utilisateur": "u_presta_01"}).status_code == 403
    ok = client.get("/elements/mdp_man_util/figure_1_1/image", headers={"X-Utilisateur": "u_tech_p01"})
    assert ok.status_code == 200 and ok.content[:4] == b"\x89PNG"


def test_api_unknown_element_looks_like_refusal(client):
    r = client.get("/elements/document_inexistant/figure_9_9/image", headers={"X-Utilisateur": "u_resp_01"})
    assert r.status_code == 403
