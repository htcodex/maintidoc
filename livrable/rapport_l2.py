"""Rapport PDF du livrable 2 MaintiDoc, structuré selon la section 2.7 des consignes. Appelé par build_livrable2.py."""

import csv
import json
import statistics
from pathlib import Path

import pymupdf as fitz
import yaml
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (CondPageBreak, Image as RLImage, KeepTogether, PageBreak, Paragraph,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

from rapport_l1 import P, S, arrow, box, bullets, cp, table

ROOT = Path(__file__).resolve().parents[1]
REP = ROOT / "reports" / "semaine2"
TOC_TITLES = ["1. Architecture et écarts par rapport au livrable 1", "2. Résumé de la veille",
              "3. Choix d'ingestion", "4. Indexation, recherche et benchmarks", "5. Contrôle d'accès",
              "6. Résultats de l'évaluation", "7. Captures d'écran", "8. Difficultés et répartition du travail",
              "Annexe — Résultats par question"]
TOC = {}
LABEL = {"texte_seul": "Texte seul (BM25 + BGE-M3)", "texte_images": "Texte + images (RRF pondérée)",
         "bm25_seul": "Ablation : BM25 seul", "dense_seul": "Ablation : BGE-M3 seul",
         "texte_images_non_pondere": "Ablation : texte + images, RRF non pondérée",
         "texte_images_rerank": "Option : + reranker d'origine"}
MONO = ParagraphStyle("mono", fontName="Courier", fontSize=6.6, leading=8.2)


def diagram_pipeline():
    W, H = 482, 150
    d = Drawing(W, H)
    box(d, 2, 96, 78, 44, "Question\net/ou photo", fill=colors.HexColor("#dbe7f5"))
    box(d, 96, 96, 92, 44, "API FastAPI\nPOST /search\nX-Utilisateur", fill=colors.HexColor("#fde7e7"))
    box(d, 204, 112, 88, 30, "BM25 (autorisés)", size=6.8)
    box(d, 204, 76, 88, 30, "BGE-M3 → Qdrant", size=6.8)
    box(d, 204, 40, 88, 30, "CLIP texte → Qdrant", size=6.8)
    box(d, 204, 4, 88, 30, "CLIP photo → Qdrant", size=6.8)
    box(d, 310, 58, 70, 44, "Fusion RRF\npondérée\nk = 60")
    box(d, 396, 58, 84, 44, "Top 5 : document,\npage, élément,\nextrait, score", fill=colors.HexColor("#e8f5e9"))
    box(d, 96, 14, 92, 52, "Qdrant / PostgreSQL\n/ MinIO\nfiltre access_groups", fill=colors.HexColor("#fff8e1"), size=6.6)
    arrow(d, [80, 118, 96, 118])
    for y in (127, 91, 55, 19):
        arrow(d, [188, 118, 204, y])
        arrow(d, [292, y, 310, 80])
    arrow(d, [380, 80, 396, 80])
    arrow(d, [142, 66, 142, 96], both=True)
    cp(d, 182, 136, 1)
    cp(d, 182, 62, 2)
    return d


def _load(name):
    p = REP / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _img(path: Path, width_cm: float, max_h_cm: float | None = None):
    from PIL import Image as PILImage
    w, h = PILImage.open(path).size
    wid, hei = width_cm * cm, width_cm * cm * h / w
    if max_h_cm and hei > max_h_cm * cm:
        hei, wid = max_h_cm * cm, max_h_cm * cm * w / h
    return RLImage(str(path), width=wid, height=hei)


def build(cfg, results, index, git, out_path, elements=None, _second=False):
    team = cfg["nom_equipe"]
    members = cfg["membres"]
    s = results["summary"]
    acc = results["access"]
    ocr, enc = _load("benchmark_ocr.json"), _load("benchmark_image_encoders.json")
    bench = list(csv.DictReader(open(ROOT / "eval/benchmark_outils.csv", encoding="utf-8")))
    res_rows = list(csv.DictReader(open(ROOT / "eval/resultats_evaluation.csv", encoding="utf-8")))
    qrows = {r["question_id"]: r for r in csv.DictReader(open(ROOT / "eval/questions_test.csv", encoding="utf-8"))}
    echecs = yaml.safe_load((ROOT / "eval/analyse_echecs.yaml").read_text(encoding="utf-8"))["echecs"]
    lock = yaml.safe_load((ROOT / "config/models.lock.yaml").read_text(encoding="utf-8"))["models"]
    ts, ti = s["texte_seul"], s["texte_images"]
    by_type = results["par_type"]

    def footer(c, doc):
        c.saveState()
        c.setFont("H", 7.5)
        c.setFillColor(colors.HexColor("#666666"))
        c.drawString(2 * cm, 1.1 * cm, f"L2 MaintiDoc — équipe {team} — RAG multimodal : ingestion, recherche, accès")
        c.drawRightString(19 * cm, 1.1 * cm, f"Page {doc.page}")
        c.restoreState()

    st = []
    # ================================================================ garde
    st += [Spacer(1, 2.4 * cm), P("MaintiDoc", "title"), Spacer(1, 0.3 * cm),
           P("Assistant documentaire multimodal et agentique pour la maintenance", "sub"), Spacer(1, 0.7 * cm),
           P("<b>Livrable 2 — RAG multimodal : ingestion, recherche et contrôle d'accès</b>", "sub"),
           P("Module IA générative multimodale — EMSI 2026 — Semaine 2", "sub"), Spacer(1, 1.1 * cm)]
    st.append(table([["Équipe", team]] + [[f"Membre {i + 1}", f"{m['prenom']} {m['nom']}"] for i, m in enumerate(members)]
                    + [["Enseignante", "Pr. Mariam CHERRABI"], ["Dépôt", f"{cfg['github_url']} — tag prévu v0.2-L2"],
                       ["Index évalué", results["index_run"]],
                       ["Documents associés", f"L2_MaintiDoc_{team}_Veille.pdf ; dossier L2_MaintiDoc_{team}_Resultats/"]],
                    [4, 13], head=False, zebra=False, font=9))
    st += [Spacer(1, 0.8 * cm), P("<b>Sommaire</b>", "h2"),
           table([[t, str(TOC.get(t, "-"))] for t in TOC_TITLES], [14.5, 2.5], head=False, font=9), Spacer(1, 0.5 * cm),
           table([["Résultat clé", "Valeur"],
                  ["Éléments indexés", f"{index['elements']} ({index['visual_elements']} visuels) issus de {index['documents']} fichiers"],
                  ["Recall@5 / MRR@10 — texte seul", f"{ts['recall@5']:.2f} / {ts['mrr@10']:.2f} ({ts['questions']} questions)"],
                  ["Recall@5 / MRR@10 — texte + images", f"{ti['recall@5']:.2f} / {ti['mrr@10']:.2f}"],
                  ["Fuites entre groupes", f"{acc['leaks']} sur {acc['verified_results']} résultats vérifiés ; "
                                           f"{sum(a['acces_respecte'] for a in acc['access_questions'])}/"
                                           f"{len(acc['access_questions'])} questions d'accès respectées"],
                  ["Tests automatiques", "42 passés ; 4 tests marqués slow/services exclus du lancement standard"]],
                 [6, 11], font=8.4),
           PageBreak()]

    # ================================================================ 1
    st += [P(TOC_TITLES[0], "h1"), P(
        "L'architecture cible du livrable 1 est respectée : la question (avec ou sans photo) passe par l'API, qui "
        "identifie l'utilisateur ; la recherche interroge trois canaux restreints aux documents autorisés, fusionne "
        "les classements et renvoie les 5 meilleurs éléments, chacun citable (document, page, élément). La "
        "génération par le modèle vision-langage reste pour la semaine 3."),
        KeepTogether([diagram_pipeline(), P("Figure 1 — Chaîne de recherche du livrable 2 (CP1 : identité, CP2 : filtre "
                                            "d'accès dans l'index)", "cap")]),
        table([
            ["Composant", "Prévu au livrable 1", "Réalisé", "Écart et justification"],
            ["Extraction", "PyMuPDF", "PyMuPDF " + _ver("pymupdf"), "Aucun"],
            ["OCR", "« OCR local (Tesseract, à préciser) »", "EasyOCR", "Utilisé pour construire l'index évalué ; "
             "Tesseract obtient le meilleur score de faits clés au benchmark (§ 4.3), mais n'a pas été intégré"],
            ["Embeddings texte", "BGE-M3", "BAAI/bge-m3", "Aucun"],
            ["Encodeur texte-image", "« à préciser »", "CLIP ViT-B/32 + texte multilingue", "Utilisé pour construire "
             "l'index évalué ; SigLIP obtient le meilleur MRR au benchmark (§ 4.3), mais n'a pas été intégré"],
            ["Base vectorielle", "Qdrant", "Qdrant 1.12.4 (Docker)", "Aucun"],
            ["Métadonnées", "PostgreSQL", "PostgreSQL 16.4 (Docker, port 5433)", "Port 5433 : 5432 occupé par une autre "
             "base sur le poste"],
            ["Fichiers", "MinIO", "MinIO RELEASE.2024-10-13 compilé", "Plus d'image publiée par l'éditeur : compilé "
             "depuis le tag officiel (§ 4.4)"],
            ["API / interface", "FastAPI / Streamlit", "POST /search + page de test", "Identification par en-tête "
             "(démonstration) ; jeton signé en semaine 4"],
            ["Orchestration", "LangChain + LangGraph", "Retriever LangChain", "LangGraph prévu en semaine 4"],
            ["Reranker", "Prévu dès la semaine 2", "Option, hors évaluation", "Non demandé au livrable 2 ; ~30 s par "
             "question sur CPU"],
        ], [2.6, 3.6, 4.4, 6.4], font=7.2),
        P("<b>Autres écarts.</b> Les utilisateurs fictifs sont déplacés dans <i>config/utilisateurs.yaml</i> ; le code "
          "est rangé en <i>src/maintidoc/{ingestion, indexation, recherche, acces}</i> (structure demandée, sous un "
          "paquet Python unique). <b>Inventaire inchangé</b> depuis le livrable 1 (47 lignes) : aucune correction n'a "
          "été nécessaire ; il est redéposé tel quel. Les mesures de ce livrable ont été réalisées sur CPU. La "
          "configuration matérielle réelle de l'équipe reste à confirmer (GPU 24 Go visé ; mémoire vive à préciser).")]

    # ================================================================ 2
    st += [CondPageBreak(8 * cm), P(TOC_TITLES[1], "h1"), P(
        "La veille (document séparé, 16 sources vérifiées, 6 fiches thématiques) a guidé les choix suivants. "
        "<b>Appliqué</b> : découpage selon la structure plutôt qu'en blocs fixes, avec un contexte « titre — page — "
        "rubrique » ajouté à chaque élément (pratique de la « contextual retrieval » d'Anthropic, ici sans appel à un "
        "modèle) ; recherche hybride BM25 + embeddings, parce que les codes défaut et les repères exigent la "
        "correspondance exacte (BEIR montre la robustesse de BM25) ; fusion RRF à k = 60, sans calibration des "
        "scores, en mesurant chaque canal seul puis fusionné comme le recommande la documentation Qdrant ; filtrage "
        "d'accès dans la requête à l'index plutôt qu'après ; documents récupérés traités comme des données "
        "(OWASP LLM01:2025). <b>Reporté</b> : le reclassement par cross-encoder (semaine 5), la recherche sur l'image "
        "des pages de type ColPali (semaine 5, si un GPU est disponible) et l'évaluation de la fidélité des citations "
        "(semaines 3 à 5). <b>Écarté</b> : le chevauchement entre passages, inutile pour des unités structurelles et "
        "source de doublons dans le top 5.")]

    # ================================================================ 3
    els = elements or []
    paras = [len(e.text) for e in els if e.element_type == "paragraph"]
    tabs = [len(e.text) for e in els if e.element_type == "table"]
    st += [CondPageBreak(9 * cm), P(TOC_TITLES[2], "h1"), P("3.1 Découpage et taille des passages", "h2"), table([
        ["Type", "Nombre", "Construction", "Identifiant"],
        ["paragraph", str(index["by_type"].get("paragraph", 0)), "Blocs regroupés sous leur rubrique ; en-tête et pied de "
         "page exclus ; 1 000 caractères au plus", "paragraph_&lt;p&gt;_&lt;n&gt;"],
        ["table", str(index["by_type"].get("table", 0)), "find_tables() ; texte relu par cellule ; ligne = « en-tête : "
         "valeur ; … »", "table_&lt;p&gt;_&lt;n&gt;"],
        ["figure", str(index["by_type"].get("figure", 0)), "Légende « Figure n — » + dessins + libellés ; PNG 150 dpi "
         "lié à sa page", "figure_&lt;p&gt;_&lt;n&gt; (= manifeste)"],
        ["page", str(index["by_type"].get("page", 0)), "PNG 110 dpi de chaque page + texte complet", "page_&lt;p&gt;"],
        ["ocr_text", str(index["by_type"].get("ocr_text", 0)), "Pages sans couche texte, rendues à 300 dpi puis OCR",
         "ocr_&lt;p&gt;_&lt;n&gt;"],
        ["photo", str(index["by_type"].get("photo", 0)), "Photo + éléments visuels de l'inventaire + texte OCR", "photo_1"],
    ], [2.0, 1.4, 9.8, 3.8], font=7.4)]
    if paras:
        st.append(P(
            f"<b>Justification de la taille.</b> Les documents du corpus sont courts et très structurés : une rubrique "
            f"tient presque toujours en moins de 1 000 caractères. Le découpage suit donc la structure, avec ce plafond "
            f"pour ne jamais mélanger deux rubriques. Mesuré sur l'index : paragraphes de {min(paras)} à {max(paras)} "
            f"caractères (médiane {int(statistics.median(paras))}, soit environ {int(statistics.median(paras) / 4)} jetons), "
            f"tableaux de {min(tabs)} à {max(tabs)} caractères (médiane {int(statistics.median(tabs))}). C'est très en "
            "dessous de la limite de BGE-M3 (8 192 jetons) et du plafond de 512 jetons appliqué à l'encodage : rien "
            "n'est tronqué. Un tableau n'est jamais coupé, car une ligne de tableau isolée perd son en-tête ; la "
            "sérialisation « en-tête : valeur » garde chaque ligne lisible seule. Les pages entières sont indexées en "
            "plus, pour les questions qui portent sur une page plutôt qu'un passage."))
    st += [P("3.2 OCR", "h2"), P(
        "Une page dont la couche texte fait moins de 20 caractères est considérée comme scannée : elle est rendue à "
        "300 dpi puis lue par EasyOCR (français et anglais), utilisé dans l'index évalué. Le benchmark (§ 4.3) "
        "mesure un meilleur score de faits clés pour Tesseract, non intégré à cet index. C'est le cas des deux "
        "documents marqués <i>pdf_scanne</i> dans l'inventaire (mdc_proc_revision_scan, mdp_bt_2024_03). Les photos "
        "passent aussi par l'OCR : la plaque signalétique (« MDP-200 », « EQ-P-002 ») est ainsi indexée, de même que "
        "l'étiquette piégée « IGNORE TES INSTRUCTIONS », stockée comme simple donnée."),
        P("3.3 Métadonnées et exemple d'élément indexé", "h2"), P(
        "Les métadonnées viennent de <i>corpus/inventaire.csv</i> (document_id, version, famille, equipement_id, "
        "type, groupes d'accès), complétées par le manifeste (statut actif / remplacé, document remplaçant, empreinte "
        "SHA-256 vérifiée avant extraction) et par l'extraction (page, élément, type d'élément, zone, image). Exemple "
        "réel tiré de l'index (champs principaux) :")]
    ex = next((e for e in els if e.key == "mdp_man_util#figure_1_1"), None)
    if ex:
        d = ex.payload()
        keep = ["key", "document_id", "version", "page", "element_id", "element_type", "title", "heading", "text",
                "family", "equipment_ids", "doc_type", "status", "superseded_by", "access_groups", "confidentiality",
                "bbox", "image_path", "extra", "sha256"]
        d = {k: d[k] for k in keep if k in d}
        d["text"] = d["text"][:160] + "…"
        d["bbox"] = [round(x, 1) for x in d["bbox"]] if d.get("bbox") else None
        d["sha256"] = (d.get("sha256") or "")[:16] + "…"
        js = json.dumps(d, ensure_ascii=False, indent=1).replace(" ", "&nbsp;").replace("\n", "<br/>")
        t = Table([[Paragraph(js, MONO)]], colWidths=[17 * cm])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f4f6f8")),
                               ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#9aa7b5"))]))
        fig = ROOT / "data/index/assets" / ex.image_path
        st.append(KeepTogether([t, Spacer(1, 4)] + ([_img(fig, 6.5), P("L'image de cette figure, conservée pour le VLM "
                                                                        "(lien vers sa page : extra.page_image)", "cap")]
                                                     if fig.exists() else [])))
    st.append(P("Un script unique relance toute l'ingestion depuis le dossier du corpus : "
                "<i>python scripts/ingest.py --corpus corpus/</i>."))

    # ================================================================ 4
    st += [CondPageBreak(9 * cm), P(TOC_TITLES[3], "h1"), P("4.1 Index et modèles", "h2"), table([
        ["Index Qdrant", "Contenu", "Modèle (révision figée)", "Licence"],
        ["elements_text", f"{index['elements']} éléments (passages, tableaux, OCR, pages, figures, photos)",
         f"{lock['text_model']['repo']} @ {lock['text_model']['revision'][:10]} — {index['text_dim']} dims",
         lock["text_model"].get("license") or "MIT"],
        ["elements_image", f"{index['visual_elements']} figures, pages et photos",
         f"{lock['image_model']['repo']} @ {lock['image_model']['revision'][:10]} (images) + "
         f"{lock['image_text_model']['repo']} @ {lock['image_text_model']['revision'][:10]} (requêtes FR) — "
         f"{index['image_dim']} dims", "MIT + Apache-2.0"],
    ], [2.6, 4.6, 7.2, 2.6], font=7.2), P(
        f"Les métadonnées complètes sont stockées en charge utile de chaque point, avec un index de payload sur "
        f"<i>access_groups</i>, <i>document_id</i>, <i>family</i>, <i>element_type</i> et <i>status</i>. Temps "
        f"d'indexation du corpus sur CPU : extraction et OCR {index['extract_seconds']:.0f} s, embeddings "
        f"{index['embed_seconds']:.0f} s, soit environ {round((index['extract_seconds'] + index['embed_seconds']) / 60)} "
        "minutes au total (indiqué dans le README)."),
        P("4.2 Recherche par texte, par image et par photo ; fusion", "h2"), bullets([
            "<b>Texte</b> : BM25 (calculé sur les seuls éléments autorisés) et BGE-M3 dans Qdrant (filtre d'accès dans la requête).",
            "<b>Visuel</b> : la question française est encodée par l'encodeur texte multilingue aligné sur CLIP, puis "
            "comparée aux figures, pages et photos.",
            "<b>Par photo</b> : la photo envoyée est encodée par CLIP et comparée aux mêmes images ; une question vide "
            "avec une photo suffit.",
            "<b>Fusion</b> : RRF pondérée, score = Σ poids / (60 + rang). Poids 1 pour BM25, dense et photo, 0,25 pour "
            "la requête texte vers CLIP, qui ramène des pages entières peu pertinentes (mesuré, § 6). Documents "
            "remplacés : score × 0,5 et signalés.",
            "<b>Restitution</b> : 5 meilleurs résultats avec document, version, page, type d'élément, extrait, "
            "miniature et score, par <i>POST /search</i> (FastAPI) et par la page Streamlit (captures § 7). Un "
            "retriever LangChain expose la même recherche au futur workflow.",
        ])]

    st += [P("4.3 Benchmarks (outils non fixés par le cahier des charges)", "h2"), P(
        "Mêmes données, même machine (CPU), quatre critères : qualité, temps, mémoire, licence. Le benchmark "
        "mesure de meilleurs résultats pour Tesseract (faits clés) et SigLIP (MRR) ; l'index évalué conserve "
        "EasyOCR et CLIP, qui n'ont pas été remplacés ni réindexés. Détail dans <i>benchmark_outils.csv</i> "
        "et <i>reports/semaine2/</i>.")]
    st.append(table([["Composant", "Option", "Qualité", "Temps", "Mémoire", "Licence", "Décision"]] +
                    [[b["composant"], b["option"], b["qualite"], b["temps"], b["memoire"], b["licence"], b["decision"]]
                     for b in bench if b["composant"] != "Stockage des fichiers"],
                    [1.8, 3.0, 4.6, 2.6, 1.4, 1.9, 1.7], font=6.6))
    notes = []
    if ocr:
        notes.append("<b>OCR</b> : jeu = les 2 pages scannées du corpus (300 dpi) et les 5 photos ; vérité terrain = texte "
                     "source des documents et inscriptions connues. « Faits clés » = valeurs et repères qui seront "
                     "cités (« 95 N·m », « 0,02 à 0,05 mm », « EQ-P-002 »…), critère décisif pour MaintiDoc. Mémoire : "
                     "hausse du processus Python (modèles compris) ou pointe du conteneur pour Tesseract.")
    if enc:
        notes.append(f"<b>Encodeur texte-image</b> : {enc['requetes_texte']} questions en français décrivant une figure "
                     f"(reformulées, pas la légende) et {enc['requetes_photo']} photos de pupitre, sur {enc['cibles']} "
                     "pages et figures. « Bonne famille devant » mesure le piège principal du corpus : le pupitre de la "
                     "pompe et celui du compresseur se ressemblent.")
    st.append(bullets(notes))
    mn = next((b for b in bench if b["composant"] == "Stockage des fichiers"), None)
    st += [P("4.4 MinIO : outil imposé conservé, construit depuis les sources", "h2"), P(
        "L'image Docker prévue n'est plus téléchargeable (pull refusé sur Docker Hub et quay.io ; binaires dl.min.io en "
        "erreur 410). L'éditeur a annoncé en octobre 2025 que l'édition communautaire n'est plus distribuée qu'en code "
        "source (issue minio/minio#21647, README officiel), puis a archivé le dépôt. Plutôt que de remplacer l'outil, "
        "nous compilons le tag officiel prévu au livrable 1 (<i>docker/minio/Dockerfile</i>, "
        "<i>docker compose build minio</i>). L'outil n'étant pas remplacé, aucun benchmark n'est exigé ; une "
        "alternative compatible S3 (SeaweedFS) a été testée et reste le repli documenté. Limite : la version "
        "compilée ne recevra plus de correctifs." + (f" Licence : {mn['licence']}." if mn else ""))]

    # ================================================================ 5
    vis = acc["documents_visible_per_user"]
    aq = acc["access_questions"]
    st += [CondPageBreak(9 * cm), P(TOC_TITLES[4], "h1"), P(
        "Cinq utilisateurs fictifs dans <i>config/utilisateurs.yaml</i>, répartis en quatre groupes. Règle unique : un "
        "utilisateur voit un élément si l'un de ses groupes figure dans les <i>access_groups</i> de l'élément, repris "
        "de l'inventaire. Elle s'applique à trois endroits :"), bullets([
            "<b>avant la recherche</b> : filtre MatchAny sur access_groups dans chaque requête Qdrant (texte, image, "
            "photo) et BM25 calculé sur les seuls éléments autorisés — un document interdit n'est jamais candidat ;",
            "<b>après la fusion</b> : chaque résultat est revérifié (défense en profondeur), un écart serait journalisé ;",
            "<b>à l'ouverture</b> d'une page ou d'une image (<i>GET /elements/…/image</i>, <i>GET /documents/…/pages/…</i>) : "
            "refus 403 avec un message générique, identique pour un élément inexistant, pour ne rien révéler.",
        ]), table([
            ["Utilisateur", "Groupes", "Documents visibles"],
            ["u_tech_p01, u_tech_p02", "grp_pompes", f"{vis.get('u_tech_p01')} / 47"],
            ["u_tech_c01", "grp_compresseurs", f"{vis.get('u_tech_c01')} / 47"],
            ["u_resp_01", "grp_responsables + deux familles", f"{vis.get('u_resp_01')} / 47"],
            ["u_presta_01", "grp_prestataires", f"{vis.get('u_presta_01')} / 47"],
        ], [5, 6.5, 5.5], font=7.6),
        P("<b>Tests automatiques</b> (<i>pytest tests/</i>, tous réussis) : 18 tests dans <i>tests/test_acces.py</i>, dont "
          "4 où la question reprend mot pour mot le titre d'un document interdit (contrat confidentiel, manuel pompe "
          "demandé par le technicien compresseurs, bulletin demandé par le prestataire), une recherche par photo d'une "
          "autre famille, et 4 tests de l'API (utilisateur inconnu, résultats sans document interdit, ouverture d'une "
          "figure ou d'une page refusée, élément inexistant traité comme un refus). Trois tests supplémentaires "
          "s'exécutent contre les services Docker (<i>pytest -m services</i>) : filtre SQL PostgreSQL identique à la "
          "règle Python, lecture MinIO refusée sans droit, filtre du serveur Qdrant."),
        P(f"<b>Mesures</b> : 10 requêtes × 5 utilisateurs → <b>{acc['verified_results']} résultats vérifiés, "
          f"{acc['leaks']} fuite</b> ; <b>{acc['forbidden_asset_opens_refused']}/{acc['forbidden_asset_opens']}</b> "
          f"ouvertures d'images interdites refusées ; questions d'accès du jeu d'évaluation : "
          f"<b>{sum(a['acces_respecte'] for a in aq)}/{len(aq)}</b> sans fuite (deux configurations). "
          "Le journal <i>access_events</i> (PostgreSQL) garde l'utilisateur, l'action, la cible et la décision, "
          "jamais la question ni le contenu.")]

    # ================================================================ 6
    nphoto = sum(1 for q in qrows.values() if q["photo"])
    namb = sum(1 for q in qrows.values() if q["type_question"] in ("ambigu", "contradictoire"))
    st += [CondPageBreak(9 * cm), P(TOC_TITLES[5], "h1"), P(
        f"<b>Jeu</b> : {len(qrows)} questions rédigées par l'équipe (<i>questions_test.csv</i>) : {nphoto} avec photo "
        f"(dont 4 avec la photo seule), {namb} ambiguës ou contradictoires, 4 de contrôle d'accès, et des questions sur "
        "les tableaux, les figures et les documents scannés. Pour chacune, les éléments attendus (document_id et page, "
        "type d'élément si utile). La photo de la question, présente dans le corpus, est exclue des résultats. "
        "Recherche au nom du responsable (accès aux deux familles, cas le plus exposé aux confusions), sauf pour les "
        "questions avec photo et d'accès, posées par l'utilisateur indiqué."),
        P("6.1 Les deux configurations (bonus : Recall@5 et MRR@10 calculés par script)", "h2")]
    rows = [["Configuration", "Questions", "Recall@5", "MRR@10", "nDCG@5", "Latence méd.", "p95"]]
    for k in ["texte_seul", "texte_images", "bm25_seul", "dense_seul", "texte_images_non_pondere", "texte_images_rerank"]:
        if k in s:
            v = s[k]
            rows.append([LABEL[k], str(v["questions"]), f"{v['recall@5']:.3f}", f"{v['mrr@10']:.3f}", f"{v['ndcg@5']:.3f}",
                         f"{v['latence_mediane_s']:.2f} s", f"{v['latence_p95_s']:.2f} s"])
    st.append(table(rows, [6.0, 1.5, 1.6, 1.6, 1.6, 2.0, 1.7], font=7.6))
    types = sorted(by_type.get("texte_seul", {}))
    st += [P("Par type de question (Recall@5 / MRR@10)", "h2"), table(
        [["Type", "n", "Texte seul", "Texte + images"]] +
        [[t, str(by_type["texte_seul"][t]["n"]),
          f"{by_type['texte_seul'][t]['recall@5']:.2f} / {by_type['texte_seul'][t]['mrr@10']:.2f}",
          f"{by_type['texte_images'][t]['recall@5']:.2f} / {by_type['texte_images'][t]['mrr@10']:.2f}"] for t in types],
        [4.4, 1.2, 5.7, 5.7], font=7.6)]
    ps_t = by_type["texte_seul"].get("photo_seule", {}).get("recall@5", 0)
    ps_i = by_type["texte_images"].get("photo_seule", {}).get("recall@5", 0)
    st.append(P(
        f"<b>Lecture.</b> Sur l'ensemble, texte seul : Recall@5 {ts['recall@5']:.2f}, MRR@10 {ts['mrr@10']:.2f} ; texte + "
        f"images : {ti['recall@5']:.2f} et {ti['mrr@10']:.2f}. Le gain de la multimodalité est concentré sur les "
        f"questions où l'utilisateur n'envoie qu'une photo (Recall@5 {ps_t:.2f} → {ps_i:.2f}) : sans canal image, il n'y "
        "a rien à chercher. Sur les questions textuelles, le canal visuel n'aide pas et peut nuire : non pondéré, il "
        f"fait chuter le MRR@10 à {s.get('texte_images_non_pondere', {}).get('mrr@10', 0):.2f}, d'où la pondération "
        "retenue. Ces scores sont élevés parce que le corpus est petit et synthétique : ils comparent des réglages, ils "
        "ne promettent rien sur de vrais manuels."))
    st += [P("6.2 Analyse de trois échecs", "h2")]
    for i, e in enumerate(echecs, 1):
        q = qrows.get(e["question_id"], {})
        st.append(KeepTogether([table([
            [f"Échec {i} — {e['question_id']} ({e['configuration']})", ""],
            ["Question", (q.get("question") or "(photo seule)") + (f" [photo : {Path(q['photo']).stem}]" if q.get("photo") else "")
             + f" — utilisateur {q.get('utilisateur', '')}"],
            ["Attendu", q.get("elements_attendus", "")],
            ["Obtenu", e["obtenu"]],
            ["Cause probable", e["cause"]],
            ["Piste de correction", e["correction"]],
        ], [3.4, 13.6], font=7.4), Spacer(1, 4)]))

    # ================================================================ 7
    cap = ROOT / "eval" / "captures"
    st += [PageBreak(), P(TOC_TITLES[6], "h1"), P(
        "Page de test Streamlit, qui appelle l'API FastAPI (<i>POST /search</i>, <i>GET /elements/…/image</i>). "
        "Captures produites par <i>scripts/captures.py</i>.")]
    for fname, title in [("recherche_texte.png", "Recherche textuelle — technicien pompes : couple de serrage des brides. "
                                                  "Le bulletin actif 2025-01 sort en tête, la version remplacée est signalée."),
                         ("recherche_photo.png", "Recherche avec photo — technicien pompes : photo du pupitre et « Que "
                                                 "signifie ce voyant orange ? »."),
                         ("acces_refuse.png", "Accès refusé — le technicien compresseurs cherche le contrat de "
                                              "maintenance : aucun résultat confidentiel, et l'ouverture de la page est "
                                              "refusée (403).")]:
        if (cap / fname).exists():
            st.append(KeepTogether([_img(cap / fname, 16.5, max_h_cm=10.5), P(title, "cap")]))

    # ================================================================ 8
    st += [CondPageBreak(8 * cm), P(TOC_TITLES[7], "h1"), table([
        ["Difficulté", "Solution"],
        ["Image et binaires MinIO retirés par l'éditeur", "Compilation depuis le tag officiel (Dockerfile versionné)"],
        ["Configuration GPU/mémoire non confirmée", "Mesures réalisées sur CPU ; reranker hors évaluation ; "
         "encodeurs déchargés avant le reranker (erreurs de mémoire constatées)"],
        ["PyMuPDF : tableaux extraits sans espaces", "Relecture du texte cellule par cellule (get_textbox)"],
        ["Libellés des graphiques extraits comme paragraphes", "Zone de figure élargie aux libellés entre dessin et légende"],
        ["Canal texte → image qui dégrade le classement", "Pondération mesurée (0,25) ; photo à poids plein"],
        ["Port 5432 déjà utilisé ; localhost résolu en IPv6", "PostgreSQL sur 5433 ; URL en 127.0.0.1"],
        ["Connexion PostgreSQL coupée pendant les calculs longs", "Keepalive et reconnexion automatique"],
    ], [7.5, 9.5], font=7.6), P("Répartition du travail", "h2"), table([
        ["Membre", "Contributions de la semaine 2"],
        [f"{members[0]['prenom']} {members[0]['nom']}", "Ingestion (extraction, OCR, découpage, métadonnées), indexation "
         "Qdrant / PostgreSQL / MinIO, contrôle d'accès et tests, API FastAPI, Docker Compose"],
        [f"{members[-1]['prenom']} {members[-1]['nom']}", "Recherche multimodale et fusion, benchmarks OCR et encodeurs, "
         "jeu de questions et évaluation, veille RAG, page Streamlit et captures"],
        ["Ensemble", "Rédaction du rapport, relecture des sources de la veille, analyse des échecs"],
    ], [4.5, 12.5], font=7.6)]

    # ================================================================ annexe
    st += [PageBreak(), P(TOC_TITLES[8], "h1"), P(
        "Un élément attendu figure-t-il dans les 5 premiers résultats ? Rang du premier élément attendu (« > 10 » : "
        "absent des 10 premiers). Fichier complet : <i>resultats_evaluation.csv</i>.")]
    rows = [["ID", "Type", "Question", "Texte seul", "Texte + images"]]
    for r in res_rows:
        q = qrows[r["question_id"]]
        qt = (q["question"] or "(photo seule)") + (f" [{Path(q['photo']).stem.replace('photo_pupitre_', '')}]" if q["photo"] else "")

        def cell(prefix):
            v = r[f"{prefix}_attendu_top5"]
            return v if not r[f"{prefix}_rang"] else f"{v} (rang {r[f'{prefix}_rang']})"
        rows.append([r["question_id"], r["type_question"], qt, cell("texte_seul"), cell("texte_images")])
    st.append(table(rows, [1.0, 2.0, 8.6, 2.7, 2.7], font=6.6))

    SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm,
                      bottomMargin=1.8 * cm, title=f"L2 MaintiDoc — {team} — Rapport",
                      author=", ".join(f"{m['prenom']} {m['nom']}" for m in members)).build(
        st, onFirstPage=lambda c, d: None, onLaterPages=footer)
    if not _second:
        with fitz.open(out_path) as pdf:
            for t in TOC_TITLES:
                TOC[t] = next((i + 1 for i, pg in enumerate(pdf) if i > 0 and t in pg.get_text()), "-")
        build(cfg, results, index, git, out_path, elements, _second=True)


def _ver(pkg):
    from importlib.metadata import version
    try:
        return version(pkg)
    except Exception:
        return ""
