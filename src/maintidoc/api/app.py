"""API MaintiDoc (FastAPI) : recherche, agent et décision humaine sur les tickets.

Lancer : uvicorn maintidoc.api.app:app --port 8000
Points d'entrée :
  GET  /health
  POST /search                         question (texte, facultatif si photo), photo (fichier, facultatif),
                                       mode (texte_images | texte_seul), k (défaut 5)
  GET  /elements/{document_id}/{element_id}/image   miniature d'une figure, page ou photo (droits vérifiés)
  GET  /documents/{document_id}/pages/{page}        image d'une page (droits vérifiés)

  POST /agent                          question et/ou photo -> réponse sourcée, précision, abstention ou brouillon
  POST /agent/{demande_id}/decision    approuver | modifier | refuser le brouillon affiché

Identification : en-tête « X-Utilisateur » (identifiant de config/utilisateurs.yaml). C'est une identification
de démonstration, sans mot de passe : une authentification réelle devra la remplacer avant tout usage.
Au-delà de l'API, l'identité transmise au serveur MCP et l'approbation d'un ticket sont des jetons signés.
Le filtrage par groupe est fait par le moteur de recherche AVANT la récupération ; l'ouverture d'une image
est refusée (403, message générique) si l'utilisateur n'y a pas accès.
"""

import io
from threading import Lock
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel

from maintidoc.acces.controle import AccessDenied, AccessLog, open_asset
from maintidoc.catalog import User, load_users

MODES = {"texte_images": ("bm25", "dense", "image"), "texte_seul": ("bm25", "dense")}
MAX_PIXELS = 8_000_000
MAX_OCTETS = 10_000_000


class Decision(BaseModel):
    decision: Literal["approuver", "modifier", "refuser"]
    empreinte: str            # empreinte du contenu affiché à l'utilisateur
    titre: str = ""
    description: str = ""


def construire_agent(moteur, users, assets):
    """Agent de production : modèle distant (VLM_BASE_URL) et serveur MCP (MCP_URL)."""
    import os

    from maintidoc.agent.budgets import charger_budgets
    from maintidoc.agent.graphe import Dependances
    from maintidoc.agent.outils import ClientMaintenance
    from maintidoc.agent.service import ServiceAgent
    from maintidoc.generation.client_vlm import ClientVLM
    from maintidoc.generation.prompts import charger_prompts
    return ServiceAgent(Dependances(
        moteur=moteur, fichiers=assets, vlm=ClientVLM(), utilisateurs=users, prompts=charger_prompts(),
        mcp=ClientMaintenance(os.environ.get("MCP_URL", "http://127.0.0.1:8100/mcp")),
        budgets=charger_budgets()), index_run=(moteur.store.last_run() or {}).get("run_id", ""))


def create_app(engine=None, users: dict | None = None, assets=None, journal: AccessLog | None = None,
               agent=None) -> FastAPI:
    """`engine` : maintidoc.recherche.search.Retriever. Sans argument, tout est construit depuis la configuration."""
    app = FastAPI(title="MaintiDoc", version="0.3.0")
    state = {"engine": engine, "users": users, "assets": assets, "journal": journal, "agent": agent}
    verrou = Lock()

    def _lazy():
        with verrou:      # un seul chargement des modèles, même avec deux requêtes simultanées
            return _charger()

    def _charger():
        if state["engine"] is None:
            from maintidoc.config import get_settings
            from maintidoc.indexation.encoders import build_encoders
            from maintidoc.indexation.stockage import open_asset_store
            from maintidoc.recherche.search import Retriever
            s = get_settings()
            text_enc, image_enc = build_encoders(s)
            state["journal"] = AccessLog(s.index_dir / "access_log.jsonl")
            state["engine"] = Retriever(s, text_enc, image_enc, None, state["journal"])
            state["journal"].store = state["engine"].store
            state["assets"] = open_asset_store(s)
        if state["users"] is None:
            state["users"] = load_users()
        return state

    def current_user(x_utilisateur: Annotated[str | None, Header()] = None) -> User:
        users = _lazy()["users"]
        if not x_utilisateur or x_utilisateur not in users:
            raise HTTPException(401, "Utilisateur inconnu.")
        return users[x_utilisateur]

    async def _lire_photo(photo) -> bytes | None:
        if photo is None or not photo.filename:
            return None
        octets = await photo.read(MAX_OCTETS + 1)
        if len(octets) > MAX_OCTETS:
            raise HTTPException(413, "Photo trop volumineuse (10 Mo max).")
        try:
            Image.open(io.BytesIO(octets)).convert("RGB")
        except Exception:
            raise HTTPException(422, "Photo illisible.")
        return octets

    def _agent():
        st = _lazy()
        with verrou:
            if st["agent"] is None:
                st["agent"] = construire_agent(st["engine"], st["users"], st["assets"])
        return st["agent"]

    @app.post("/agent")
    async def demander(user: Annotated[User, Depends(current_user)], question: Annotated[str, Form()] = "",
                       photo: Annotated[UploadFile | None, File()] = None):
        octets = await _lire_photo(photo)
        if not question.strip() and octets is None:
            raise HTTPException(422, "Question ou photo requise.")
        return await run_in_threadpool(lambda: _agent().demander(user.user_id, question, octets))

    @app.post("/agent/{demande_id}/decision")
    def decider(demande_id: str, d: Decision, user: Annotated[User, Depends(current_user)]):
        from maintidoc.agent.service import DecisionRefusee
        try:
            return _agent().decider(user.user_id, demande_id, d.decision, d.empreinte, d.titre, d.description)
        except DecisionRefusee as exc:
            raise HTTPException(409, str(exc))

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/search")
    async def search(user: Annotated[User, Depends(current_user)],
                     question: Annotated[str, Form()] = "",
                     mode: Annotated[str, Form()] = "texte_images",
                     k: Annotated[int, Form()] = 5,
                     photo: Annotated[UploadFile | None, File()] = None):
        st = _lazy()
        if mode not in MODES:
            raise HTTPException(422, f"mode inconnu : {mode}")
        img = None
        octets = await _lire_photo(photo)
        if octets:
            img = Image.open(io.BytesIO(octets)).convert("RGB")
            if img.width * img.height > MAX_PIXELS:
                img.thumbnail((2800, 2800))
        if not question.strip() and img is None:
            raise HTTPException(422, "Question ou photo requise.")
        if mode == "texte_seul" and not question.strip():
            raise HTTPException(422, "En mode texte seul, une question est requise.")
        channels = MODES[mode]
        res = st["engine"].search(user, question, photo=img if mode == "texte_images" else None,
                                  k=max(1, min(k, 20)), channels=channels)
        out = []
        for i, h in enumerate(res.hits, 1):
            e = h.element
            out.append({
                "rang": i, "document_id": e.document_id, "version": e.version, "titre": e.title, "page": e.page,
                "element_id": e.element_id, "element_type": e.element_type,
                "extrait": e.text[:300], "score": round(h.score, 5), "canaux": h.ranks,
                "statut": e.status, "remplace_par": e.superseded_by,
                "miniature": f"/elements/{e.document_id}/{e.element_id}/image" if e.image_path else None,
                "page_image": f"/documents/{e.document_id}/pages/{e.page}",
            })
        return {"utilisateur": user.user_id, "groupes": list(user.groups), "mode": mode,
                "canaux": list(res.channels), "duree_s": round(res.timings["total"], 3), "resultats": out}

    def _asset(user: User, key: str):
        st = _lazy()
        e = st["engine"].by_key.get(key)   # éléments chargés en mémoire au démarrage
        if e is None or not e.image_path:
            # même réponse qu'un refus : ne pas révéler l'existence d'un élément
            raise HTTPException(403, "Accès refusé.")
        try:
            data = open_asset(user, e.access_groups, e.image_path, journal=st["journal"], store=st["assets"])
        except AccessDenied:
            raise HTTPException(403, "Accès refusé.")
        return Response(content=data, media_type="image/png")

    @app.get("/elements/{document_id}/{element_id}/image")
    def element_image(document_id: str, element_id: str, user: Annotated[User, Depends(current_user)]):
        return _asset(user, f"{document_id}#{element_id}")

    @app.get("/documents/{document_id}/pages/{page}")
    def page_image(document_id: str, page: int, user: Annotated[User, Depends(current_user)]):
        return _asset(user, f"{document_id}#page_{page}")

    app.state.precharger = _agent     # charge modèles et index avant la première requête
    return app


app = create_app()
