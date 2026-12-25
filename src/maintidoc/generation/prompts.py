"""Prompts versionnés (prompts/*.yaml) rendus avec LangChain, et balisage des données non fiables."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

import yaml
from langchain_core.prompts import ChatPromptTemplate

from maintidoc.config import ROOT

DOSSIER = ROOT / "prompts"
NOMS = ("answer", "visual_analysis", "evidence_check", "ticket_draft")


@dataclass(frozen=True)
class Prompt:
    nom: str
    version: str
    empreinte: str          # change dès que le fichier change, même si la version a été oubliée
    gabarit: ChatPromptTemplate

    def messages(self, images: list[str] = (), **variables) -> list[dict]:
        """Messages au format OpenAI ; images = URL « data: » jointes au message utilisateur."""
        systeme, utilisateur = self.gabarit.format_messages(**variables)
        contenu = [{"type": "image_url", "image_url": {"url": u}} for u in images]
        contenu.append({"type": "text", "text": utilisateur.content})
        return [{"role": "system", "content": systeme.content}, {"role": "user", "content": contenu}]


def charger_prompts() -> dict[str, Prompt]:
    actifs = yaml.safe_load((DOSSIER / "actifs.yaml").read_text(encoding="utf-8"))
    out = {}
    for nom in NOMS:
        brut = (DOSSIER / f"{nom}_{actifs[nom]}.yaml").read_text(encoding="utf-8")
        d = yaml.safe_load(brut)
        gabarit = ChatPromptTemplate.from_messages([("system", d["systeme"]), ("human", d["utilisateur"])],
                                                   template_format="mustache")
        out[nom] = Prompt(d["nom"], d["version"],
                          hashlib.sha256(brut.replace("\r\n", "\n").encode()).hexdigest()[:12], gabarit)
    return out


_BALISE = re.compile(r"<\s*/?\s*donnees[^>]*>", re.IGNORECASE)


def donnees(identifiant: str, texte: str, origine: str = "", limite: int = 1200) -> str:
    """Encadre un contenu non fiable. Une balise de fermeture cachée dans le contenu est neutralisée."""
    propre = _BALISE.sub("[balise retirée]", str(texte))[:limite]
    return f'<donnees id="{identifiant}" origine="{origine}">\n{propre}\n</donnees>'
