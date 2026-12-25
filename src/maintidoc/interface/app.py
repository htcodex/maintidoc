"""Interface Streamlit de MaintiDoc : question + photo, réponse sourcée, approbation d'un ticket.

Lancer : streamlit run src/maintidoc/interface/app.py   (l'API doit tourner, voir README)
Paramètres d'URL pour la démonstration : ?user=u_tech_p01&q=...&photo=photo_pupitre_mdp_orange_nette&auto=1
"""

import os
from pathlib import Path

import requests
import streamlit as st
import yaml

ROOT = Path(__file__).resolve().parents[3]
API = os.environ.get("MAINTIDOC_API_URL", "http://127.0.0.1:8000")
USERS = yaml.safe_load((ROOT / "config" / "utilisateurs.yaml").read_text(encoding="utf-8"))["users"]
IMAGES = ROOT / "corpus" / "images"
PHOTOS = sorted(p.stem for p in IMAGES.glob("*.png"))
STATUTS = {"answered": ("success", "Réponse sourcée"), "needs_clarification": ("warning", "Précision demandée"),
           "abstained": ("error", "Abstention"), "ticket_proposed": ("info", "Ticket proposé")}

st.set_page_config(page_title="MaintiDoc", layout="wide")
qp = st.query_params
ids = [u["user_id"] for u in USERS]
noms = {u["user_id"]: f"{u['display_name']} ({u['user_id']})" for u in USERS}


def appeler(methode: str, chemin: str, **kw):
    try:
        r = requests.request(methode, API + chemin, headers={"X-Utilisateur": st.session_state.user}, timeout=180, **kw)
    except requests.RequestException:
        st.error("API injoignable. Vérifiez que les services sont démarrés.")
        return None
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = ""
        st.error(f"{detail or 'Erreur du service'} ({r.status_code})")
        return None
    return r


def reinitialiser():
    st.session_state.pop("resultat", None)


with st.sidebar:
    st.header("Utilisateur")
    if "user" not in st.session_state and qp.get("user") in ids:
        st.session_state.user = qp["user"]
    st.selectbox("Identité fictive", ids, key="user", format_func=noms.get, on_change=reinitialiser)
    st.caption("Aide documentaire : ne pilote aucun équipement, ne garantit aucun diagnostic et ne remplace ni les "
               "consignes de sécurité ni un technicien habilité.")

st.title("MaintiDoc")
g, dr = st.columns([3, 2])
question = g.text_area("Question", value=qp.get("q", ""), height=100,
                       placeholder="Que signifie ce voyant orange ? Consulte l'historique et prépare un ticket si nécessaire.")
choix = dr.selectbox("Photo de démonstration", ["(aucune)"] + PHOTOS,
                     index=PHOTOS.index(qp["photo"]) + 1 if qp.get("photo") in PHOTOS else 0)
envoi = dr.file_uploader("ou votre photo", type=["png", "jpg", "jpeg"])
photo = envoi.getvalue() if envoi else (IMAGES / f"{choix}.png").read_bytes() if choix != "(aucune)" else None

auto = qp.get("auto") == "1" and not st.session_state.get("auto_fait")
if st.button("Demander", type="primary") or auto:
    st.session_state.auto_fait = True
    reinitialiser()
    if not question.strip() and not photo:
        st.warning("Écrivez une question ou ajoutez une photo.")
    else:
        with st.spinner("Recherche, rédaction et vérification des citations…"):
            r = appeler("POST", "/agent", data={"question": question},
                        files={"photo": ("photo.png", photo)} if photo else None)
        if r is not None:
            st.session_state.resultat, st.session_state.photo = r.json(), photo


def decider(decision: str, empreinte: str, **contenu):
    r = appeler("POST", f"/agent/{st.session_state.resultat['demande_id']}/decision",
                json={"decision": decision, "empreinte": empreinte, **contenu})
    if r is not None:
        st.session_state.resultat = r.json()
        st.rerun()


def afficher_ticket(res: dict, a: dict):
    st.subheader("Ticket de maintenance")
    if a["etat"] == "cree":
        st.success(f"Ticket {a['ticket_id']} créé après votre approbation.")
    elif a["etat"] == "refuse":
        st.warning("Ticket refusé. Rien n'a été créé.")
    elif a["etat"] == "erreur":
        st.error("Le ticket n'a pas été créé.")
    else:
        st.info("Rien n'est créé pour l'instant. Voici le contenu exact qui sera envoyé si vous approuvez.")
    with st.container(border=True):
        st.markdown(f"**Équipement :** {a['equipment_id']}")
        st.markdown("**Titre**")
        st.text(a["title"])
        st.markdown("**Description**")
        st.text(a["description"])
        st.caption(f"Empreinte du contenu : {a['empreinte'][:16]}…")
    if not res["en_attente"]:
        return
    c1, c2, _ = st.columns([1, 1, 3])
    if c1.button("Approuver et créer", type="primary"):
        decider("approuver", a["empreinte"])
    if c2.button("Refuser"):
        decider("refuser", a["empreinte"])
    with st.expander("Modifier le brouillon"):
        with st.form(f"modif-{a['empreinte']}"):
            titre = st.text_input("Titre", a["title"], max_chars=120)
            desc = st.text_area("Description", a["description"], max_chars=1500)
            if st.form_submit_button("Enregistrer la modification"):
                decider("modifier", a["empreinte"], titre=titre, description=desc)
        st.caption("Après une modification, le nouveau contenu s'affiche et doit être approuvé à son tour.")


if "resultat" in st.session_state:
    res = st.session_state.resultat
    rep, trace = res["reponse"], res["trace"]
    st.divider()
    niveau, titre = STATUTS[rep["status"]]
    getattr(st, niveau)(titre)
    a, b = st.columns([3, 2])
    with a:
        st.text(rep["answer"])
        if rep["clarification_question"]:
            st.markdown("**Question pour vous**")
            st.text(rep["clarification_question"])
        if rep["uncertainties"]:
            st.markdown("**À savoir**")
            for u in rep["uncertainties"]:
                st.text(f"• {u}")
        if rep["proposed_action"]:
            afficher_ticket(res, rep["proposed_action"])
    with b:
        if st.session_state.get("photo"):
            st.image(st.session_state.photo, caption="Votre photo", width=320)
        if rep["citations"]:
            st.markdown("**Sources citées et vérifiées**")
        for i, c in enumerate(rep["citations"], 1):
            st.markdown(f"[{i}] `{c['document_id']}` {c['version']}, page {c['page']}, `{c['element_id']}`")
            img = appeler("GET", f"/documents/{c['document_id']}/pages/{c['page']}")
            if img is not None:
                with st.expander(f"Voir la page {c['page']}"):
                    st.image(img.content)
    with st.expander("Trace technique"):
        st.json({k: trace[k] for k in ("outils", "appels_modele", "appels_mcp", "duree_s", "rejets", "erreur", "versions")})
