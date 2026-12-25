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
    allume: bool


class AnalyseVisuelle(_Strict):
    lisible: bool
    modele: str | None = Field(max_length=30)
    repere_equipement: str | None = Field(max_length=30)
    voyants: list[Voyant] = Field(max_length=6)
    code_affiche: str | None = Field(max_length=20)
    autres_textes: list[str] = Field(max_length=6)

    @property
    def voyants_allumes(self) -> list[Voyant]:
        return [v for v in self.voyants if v.allume]


class Affirmation(_Strict):
    texte: str = Field(min_length=3, max_length=400)
    nature: Nature
    references: list[str] = Field(max_length=4)


class Contradiction(_Strict):
    sujet: str = Field(max_length=120)
    valeur_a: str = Field(max_length=60)
    reference_a: str
    valeur_b: str = Field(max_length=60)
    reference_b: str


class ReponseModele(_Strict):
    """L'ordre des champs compte : le décodage contraint les produit dans cet ordre, donc le statut est décidé en
    dernier, une fois les affirmations écrites."""

    affirmations: list[Affirmation] = Field(max_length=6)
    contradictions: list[Contradiction] = Field(max_length=2)
    incertitudes: list[str] = Field(max_length=3)
    question_precision: str | None
    statut: Literal["answered", "needs_clarification", "abstained"]


class Verdict(_Strict):
    numero: int
    extrait: str = Field(max_length=300)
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
