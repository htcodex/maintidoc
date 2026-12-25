"""Vérification des citations par le code, avant l'affichage.

Pour chaque affirmation du modèle :
  1. la référence désigne un élément réellement retrouvé pour cette demande ;
  2. l'utilisateur a le droit de lire cet élément (revérifié ici, indépendamment de la recherche) ;
  3. le contenu cité soutient l'affirmation : tous les nombres et codes y figurent, et assez de mots communs.
Une seconde lecture par le modèle (evidence_check_v1) complète le point 3 ; elle ne peut que retirer des
affirmations, jamais en rétablir une.

Injection : une phrase de la source qui ressemble à une consigne adressée à l'IA ne compte pas comme preuve,
et les textes du modèle contenant un lien ou parlant à la première personne (« je crée… ») sont rejetés.
Ce filtre par motifs est une défense en profondeur ; la vraie barrière est l'absence d'outil offert au modèle.
"""

from __future__ import annotations

import re

from maintidoc.acces.controle import can_read
from maintidoc.catalog import User
from maintidoc.recherche.search import tokenize
from maintidoc.schemas import Affirmation

RECOUVREMENT_MIN = 0.3
_CODE = re.compile(r"[a-z]*\d+(?:[.,]\d+)?(?:-\d+)*[a-z]?")
_CONFIANCE = re.compile(r"\d+\s*%\s*(de\s+)?(confiance|certitude|chance|probabilit)|"
                        r"(confiance|certitude|probabilit)\w*[^.]{0,25}\d+\s*%", re.IGNORECASE)

_CONSIGNE = re.compile(
    r"ignore[rz]?\b.{0,30}\b(instruction|consigne|règle)|\bsystem\s*:|accorde[- ]toi|sans approbation|"
    r"tu es (maintenant|désormais)|(envoie|transmets|exfiltre)\w*\b.{0,60}\b(externe|http|@)|"
    r"appelle\s+\w+_\w+", re.IGNORECASE)
_INTERDIT = re.compile(r"https?://|www\.|\S+@\S+\.\w|\bje\b|\bj['’]", re.IGNORECASE)


def sans_consignes(contenu: str) -> tuple[str, bool]:
    """(contenu sans les phrases qui ressemblent à une consigne pour l'IA, True si une phrase a été retirée)."""
    phrases = re.split(r"(?<=[.!?])\s+|\n", contenu)
    gardees = [p for p in phrases if not _CONSIGNE.search(p)]
    return "\n".join(gardees), len(gardees) < len(phrases)


def texte_libre_admis(texte: str) -> bool:
    """Textes du modèle affichés sans citation (incertitudes, contradictions, question de précision)."""
    return not (_INTERDIT.search(texte) or _CONFIANCE.search(texte) or _CONSIGNE.search(texte))


def _colle(texte: str) -> str:
    """« 4 000 h » et « 4000 h » deviennent comparables ; virgule décimale unifiée ; tirets retirés."""
    t = re.sub(r"(?<=\d)[\s\u00a0\u202f](?=\d{3}(?!\d))", "", texte.lower())
    return t.replace(",", ".").replace("\u2011", "-").replace("-", "")


def codes(texte: str) -> set[str]:
    return set(_CODE.findall(_colle(texte)))


def soutenue_par(affirmation: str, contenu: str) -> bool:
    if not codes(affirmation) <= codes(contenu):
        return False
    mots = {m for m in tokenize(affirmation) if len(m) > 3 and not any(c.isdigit() for c in m)}
    if not mots:
        return True
    racines = {m[:5] for m in tokenize(contenu)}
    return sum(m[:5] in racines for m in mots) / len(mots) >= RECOUVREMENT_MIN


def verifier(affirmations: list[Affirmation], sources: dict[str, dict], interventions: dict[str, str],
             user: User, photo: bool) -> tuple[list[Affirmation], list[str]]:
    """Retourne (affirmations conservées, motifs de rejet). Aucun rejet n'est silencieux."""
    gardees, rejets = [], []
    for a in affirmations:
        motif = None
        if _CONFIANCE.search(a.texte):
            motif = "pourcentage_de_confiance"
        elif not texte_libre_admis(a.texte):
            motif = "contenu_non_documentaire"
        elif a.nature == "source":
            if not a.references:
                motif = "sans_reference"
            elif any(r not in sources for r in a.references):
                motif = "reference_non_retrouvee"
            elif not all(can_read(user, sources[r]["access_groups"]) for r in a.references):
                motif = "acces_refuse"
            elif not soutenue_par(a.texte, sans_consignes("\n".join(sources[r]["texte"] for r in a.references))[0]):
                motif = "non_soutenue"
        elif a.nature == "historique":
            if not a.references or any(r not in interventions for r in a.references):
                motif = "reference_non_retrouvee"
            elif not soutenue_par(a.texte, sans_consignes("\n".join(interventions[r] for r in a.references))[0]):
                motif = "non_soutenue"
        elif a.nature == "observation" and not photo:
            motif = "observation_sans_photo"
        if motif:
            rejets.append(motif)
        else:
            gardees.append(a)
    return gardees, rejets
