"""Page de test de la recherche MaintiDoc (Streamlit) — appelle l'API FastAPI.

Lancer : uvicorn maintidoc.api.app:app --port 8000   puis   streamlit run app/streamlit_recherche.py
Paramètres d'URL (démonstration et captures) : ?user=u_tech_p01&q=...&photo=photo_pupitre_mdp_orange_nette
&mode=texte_images&open=document_id/element_id&auto=1
"""

import os
from pathlib import Path

import requests
import streamlit as st
import yaml

ROOT = Path(__file__).resolve().parents[1]
API = os.environ.get("MAINTIDOC_API_URL", "http://127.0.0.1:8000")
USERS = yaml.safe_load((ROOT / "config" / "utilisateurs.yaml").read_text(encoding="utf-8"))["users"]
PHOTOS = sorted(p.stem for p in (ROOT / "corpus" / "images").glob("*.png"))

st.set_page_config(page_title="MaintiDoc — recherche", layout="wide")
qp = st.query_params
st.title("MaintiDoc — recherche multimodale")
st.caption("Livrable 2 : la recherche renvoie les éléments sources (document, page, élément). "
           "La réponse rédigée par le modèle vision-langage arrive en semaine 3.")

ids = [u["user_id"] for u in USERS]
labels = {u["user_id"]: f"{u['user_id']} — {u['display_name']} ({', '.join(u['groups'])})" for u in USERS}
with st.sidebar:
    st.header("Utilisateur")
    user = st.selectbox("Identité (fictive)", ids, index=ids.index(qp.get("user", ids[0])) if qp.get("user") in ids else 0,
                        format_func=lambda u: labels[u])
    mode = st.radio("Configuration", ["texte_images", "texte_seul"],
                    index=1 if qp.get("mode") == "texte_seul" else 0,
                    format_func=lambda m: {"texte_images": "Texte + images (fusion RRF)", "texte_seul": "Texte seul"}[m])
    st.caption(f"API : {API}")

HEAD = {"X-Utilisateur": user}
c1, c2 = st.columns([3, 2])
with c1:
    question = st.text_input("Question", value=qp.get("q", ""), placeholder="Que signifie le voyant V2 orange fixe ?")
with c2:
    choix = st.selectbox("Photo du corpus (démo)", ["(aucune)"] + PHOTOS,
                         index=(PHOTOS.index(qp["photo"]) + 1) if qp.get("photo") in PHOTOS else 0)
    upload = st.file_uploader("…ou une photo à envoyer", type=["png", "jpg", "jpeg"])

photo_bytes, photo_name = None, None
if upload is not None:
    photo_bytes, photo_name = upload.getvalue(), upload.name
elif choix != "(aucune)":
    photo_bytes, photo_name = (ROOT / "corpus" / "images" / f"{choix}.png").read_bytes(), f"{choix}.png"

go = st.button("Rechercher", type="primary") or (qp.get("auto") == "1" and (question or photo_bytes))
if go:
    files = {"photo": (photo_name, photo_bytes, "image/png")} if photo_bytes else None
    try:
        r = requests.post(f"{API}/search", headers=HEAD, data={"question": question, "mode": mode, "k": 5},
                          files=files, timeout=120)
    except requests.RequestException as exc:
        st.error(f"API injoignable : {exc}")
        st.stop()
    if r.status_code != 200:
        st.error(f"Erreur {r.status_code} : {r.json().get('detail')}")
    else:
        data = r.json()
        left, right = st.columns([1, 4])
        if photo_bytes:
            left.image(photo_bytes, caption="Photo envoyée", use_container_width=True)
        right.markdown(f"**{len(data['resultats'])} résultats** pour `{data['utilisateur']}` "
                       f"(groupes : {', '.join(data['groupes'])}) — canaux : {', '.join(data['canaux'])} — "
                       f"{data['duree_s']:.2f} s")
        if not data["resultats"]:
            right.info("Aucun document autorisé ne correspond à la question.")
        for res in data["resultats"]:
            a, b = st.columns([1, 5])
            if res["miniature"]:
                img = requests.get(API + res["miniature"], headers=HEAD, timeout=30)
                if img.status_code == 200:
                    a.image(img.content, use_container_width=True)
            flag = f" — ⚠ remplacé par {res['remplace_par']}" if res["statut"] == "superseded" else ""
            b.markdown(f"**{res['rang']}. {res['document_id']}** v{res['version']} — **page {res['page']}** — "
                       f"`{res['element_id']}` ({res['element_type']}) — score {res['score']:.4f}{flag}")
            b.caption(res["extrait"].replace("\n", " · ")[:260])

st.divider()
st.subheader("Ouvrir un élément (contrôle d'accès)")
target = st.text_input("document_id/element_id", value=qp.get("open", ""), placeholder="trans_contrat_maint/page_1")
if (st.button("Ouvrir") or (qp.get("auto") == "1" and qp.get("open"))) and "/" in target:
    doc, elem = target.split("/", 1)
    r = requests.get(f"{API}/elements/{doc}/{elem}/image", headers=HEAD, timeout=30)
    if r.status_code == 200:
        st.image(r.content, caption=f"{doc} — {elem}", width=520)
    else:
        st.error(f"⛔ {r.status_code} — {r.json().get('detail')} L'utilisateur {user} n'a pas accès à cet élément.")
