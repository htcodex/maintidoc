"""Tests de la semaine 2 : extraction, index, recherche, métriques (encodeurs factices).

Les tests de contrôle d'accès sont dans tests/test_acces.py. L'OCR (lent) est marqué `slow`.
"""

import pytest

from maintidoc.acces.controle import can_read
from maintidoc.config import ROOT
from maintidoc.evaluation.retrieval_eval import is_relevant, metrics
from maintidoc.ingestion.extract import extract_pdf
from maintidoc.recherche.search import Hit, tokenize

CORPUS = ROOT / "corpus"

# ------------------------------------------------------------------ catalogue et extraction

def test_catalog_matches_inventory(catalog):
    assert len(catalog) == 47
    assert all(d.file.exists() for d in catalog.values())
    assert catalog["mdp_bt_2024_03"].status == "superseded"
    assert catalog["mdp_bt_2024_03"].superseded_by == "mdp_bt_2025_01"
    assert catalog["trans_contrat_maint"].access_groups == ("grp_responsables",)


def test_extraction_finds_tables_and_cited_figure(catalog, tmp_path):
    els = {e.element_id: e for e in extract_pdf(catalog["mdp_man_util"], tmp_path)}
    assert "figure_1_1" in els and "Pupitre de commande MDP" in els["figure_1_1"].text
    assert (tmp_path / els["figure_1_1"].image_path).exists()
    v2 = [e for e in els.values() if e.element_type == "table" and "Préalarme température palier" in e.text]
    assert v2 and v2[0].page == 2, "le tableau des voyants (V2 orange fixe) doit être indexé en page 2"
    assert all(e.access_groups == ("grp_pompes", "grp_responsables") for e in els.values())


def test_figure_ids_match_manifest(catalog, tmp_path):
    """Les element_id des figures extraites sont ceux du manifeste (vérité terrain des citations)."""
    import yaml
    man = yaml.safe_load((CORPUS / "manifest.yaml").read_text(encoding="utf-8"))
    expected = {(d["document_id"].lower().replace("-", "_"), f["element_id"], f["page"])
                for d in man["documents"] if not d["scanned"] for f in d["figures"]}
    got = set()
    for did in {e[0] for e in expected}:
        got |= {(e.document_id, e.element_id, e.page) for e in extract_pdf(catalog[did], tmp_path)
                if e.element_type == "figure"}
    assert expected == got


def test_footer_and_doc_header_not_in_paragraphs(catalog, tmp_path):
    for e in extract_pdf(catalog["mdp_bt_2025_01"], tmp_path):
        if e.element_type == "paragraph":
            assert "corpus synthétique" not in e.text and not e.text.startswith("Réf. ")


# ------------------------------------------------------------------ accès

# ------------------------------------------------------------------ recherche

def test_superseded_document_ranked_after_active(retriever, users):
    hits = retriever.search(users["u_tech_p01"], "couple de serrage boulons bride refoulement M16", k=10).hits
    docs = [h.element.document_id for h in hits]
    assert "mdp_bt_2025_01" in docs[:3]


def test_tokenize_strips_accents_and_keeps_codes():
    assert "p-21" in tokenize("Code P-21 : température")
    assert "temperature" in tokenize("Température")


# ------------------------------------------------------------------ métriques

def test_metrics():
    class E:
        def __init__(self, d, p, t):
            self.document_id, self.page, self.element_type = d, p, t
    hits = [Hit(E("a", 1, "table"), 0), Hit(E("b", 1, "table"), 0), Hit(E("c", 2, "figure"), 0)]
    m = metrics(hits, [{"doc": "c", "page": 2}], n_relevant=1)
    assert m["recall@5"] == 1.0 and m["mrr@10"] == pytest.approx(1 / 3) and m["first_rank"] == 3
    assert m["ndcg@5"] == pytest.approx(0.5)
    assert is_relevant(E("c", 2, "figure"), {"doc": "c", "page": 2, "types": ["figure"]})
    assert not is_relevant(E("c", 2, "table"), {"doc": "c", "page": 2, "types": ["figure"]})


@pytest.mark.slow
def test_ocr_scanned_document(catalog, tmp_path):
    els = extract_pdf(catalog["mdc_proc_revision_scan"], tmp_path)
    text = " ".join(e.text for e in els if e.ocr)
    assert "8 000" in text and "rotor" in text.lower()


# ------------------------------------------------------------------ LangChain et recherche par photo

def test_photo_only_search_uses_image_channel(retriever, users):
    from PIL import Image
    photo = Image.new("RGB", (64, 64), "orange")
    res = retriever.search(users["u_tech_p01"], "", photo=photo, k=5)
    assert res.channels == ("photo",)
    assert all(can_read(users["u_tech_p01"], h.element.access_groups) for h in res.hits)


def test_exclude_documents(retriever, users):
    hits = retriever.search(users["u_resp_01"], "Contrat de maintenance conditions et coûts", k=20,
                            exclude_documents=("trans_contrat_maint",)).hits
    assert "trans_contrat_maint" not in {h.element.document_id for h in hits}
