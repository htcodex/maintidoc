"""Schémas Pydantic : ce que le modèle doit produire, et ce que l'application renvoie.

Les deux sont distincts exprès. Le modèle écrit des affirmations avec des références courtes (S1, INT-0002) ;
le code les vérifie, puis construit la réponse finale et ses citations (document_id, page, element_id).
Le modèle ne peut donc ni inventer une page, ni déclarer un ticket créé.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Statut = Literal["answered", "needs_clarification", "abstained", "ticket_proposed"]
Nature = Literal["source", "historique", "observation", "hypothese"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------ sorties attendues du modèle

class Voyant(_Strict):
    repere: str = Field(max_length=10)
    couleur: Literal["vert", "orange", "rouge", "autre"]


class AnalyseVisuelle(_Strict):
    lisible: bool
    modele: str | None = Field(max_length=30)
    repere_equipement: str | None = Field(max_length=30)
    voyants_allumes: list[Voyant] = Field(max_length=6)
    code_affiche: str | None = Field(max_length=20)
    autres_textes: list[str] = Field(max_length=6)


class Affirmation(_Strict):
    texte: str = Field(min_length=3, max_length=400)
    nature: Nature
    references: list[str] = Field(max_length=4)


class ReponseModele(_Strict):
    statut: Literal["answered", "needs_clarification", "abstained"]
    affirmations: list[Affirmation] = Field(max_length=8)
    incertitudes: list[str] = Field(max_length=5)
    contradictions: list[str] = Field(max_length=3)
    question_precision: str | None


class Verdict(_Strict):
    numero: int
    soutenue: bool


class VerificationPreuves(_Strict):
    verdicts: list[Verdict] = Field(max_length=10)


class BrouillonModele(_Strict):
    titre: str = Field(min_length=5, max_length=120)
    description: str = Field(min_length=10, max_length=1500)


# ------------------------------------------------------------------ réponse de l'application

class Citation(_Strict):
    document_id: str
    page: int
    element_id: str
    version: str = ""


class ActionProposee(_Strict):
    type: Literal["create_ticket"] = "create_ticket"
    equipment_id: str
    title: str
    description: str
    empreinte: str                       # SHA-256 du contenu exact montré à l'utilisateur
    etat: Literal["en_attente", "cree", "refuse", "erreur"] = "en_attente"
    ticket_id: str | None = None


class ReponseMaintiDoc(_Strict):
    status: Statut
    answer: str
    citations: list[Citation] = []
    uncertainties: list[str] = []
    clarification_question: str | None = None
    proposed_action: ActionProposee | None = None
    affirmations: list[Affirmation] = []  # détail : source / observation / historique / hypothèse
    motif: str = ""                       # raison codée d'une abstention ou d'une précision
