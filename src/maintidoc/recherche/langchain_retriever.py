"""Retriever LangChain (outil imposé par le cahier des charges) au-dessus de la recherche MaintiDoc.

Le workflow LangGraph (semaine 4) l'utilisera comme composant de récupération. L'utilisateur est fixé à la
construction du retriever : le filtre d'accès s'applique donc à chaque appel, sans dépendre du prompt.

    retriever = MaintiDocRetriever(engine=r, user=users["u_tech_p01"], k=5)
    docs = retriever.invoke("Que signifie le voyant V2 orange fixe ?")
    docs[0].metadata  # document_id, version, page, element_id, element_type, status, image_path…
"""

from __future__ import annotations

from typing import Any

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict

from maintidoc.catalog import User


class MaintiDocRetriever(BaseRetriever):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    engine: Any                       # maintidoc.recherche.search.Retriever
    user: User
    k: int = 5
    channels: tuple = ("bm25", "dense", "image")
    rerank: bool = False
    photo: Any = None                 # image PIL optionnelle (question avec photo)

    def _get_relevant_documents(self, query: str, *, run_manager: CallbackManagerForRetrieverRun) -> list[Document]:
        res = self.engine.search(self.user, query, photo=self.photo, k=self.k, channels=self.channels,
                                 rerank=self.rerank)
        docs = []
        for h in res.hits:
            e = h.element
            meta = {**h.citation(), "title": e.title, "family": e.family, "image_path": e.image_path,
                    "score_rrf": round(h.score, 5), "ranks": h.ranks, "ocr": e.ocr}
            if h.rerank_score is not None:
                meta["score_rerank"] = round(h.rerank_score, 4)
            docs.append(Document(page_content=e.text, metadata=meta))
        return docs
