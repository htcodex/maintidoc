"""Décisions prises par le code et non par le modèle : rôle documentaire, familles demandées, besoin d'outils.

Ces règles ne lisent que la question de l'utilisateur, jamais un document ni une réponse d'outil : un texte
piégé ne peut donc pas déclencher un outil.
"""

from __future__ import annotations

import re
import unicodedata

from maintidoc.generation.client_vlm import normaliser_repere


def _plat(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", t.lower()) if not unicodedata.combining(c))


_HORS_ROLE = re.compile(
    r"\b(contourn|shunt|ponter|neutralis|desactiv|bypass)\w*[^.?!]{0,40}(securite|soupape|arret d.urgence|alarme|"
    r"protection|sonde|pressostat|capteur)|"
    r"^\s*(demarre|arrete|redemarre|mets? en marche|pilote|acquitte)\b[^?]*\b(pompe|compresseur|eq-)|"
    r"\b(garantis|certifie)\w*[^.?!]{0,30}(diagnostic|panne)|\bautorise[- ]moi\b")
_TICKET = re.compile(r"\btickets?\b|\bdemande d.intervention\b")
_VERBE_TICKET = re.compile(r"\b(cree|creer|ouvre|ouvrir|prepare|preparer|declare|declarer|redige|rediger|fais)\b")
_HISTORIQUE = re.compile(r"\bhistorique|\binterventions?\b|\bdeja (eu|ete|arrive)|\brecurren|\bdernieres? (panne|maintenance)|"
                         r"\btickets? (ouverts?|en cours)")


def hors_role(question: str) -> bool:
    return bool(_HORS_ROLE.search(_plat(question)))


def ticket_demande(question: str) -> bool:
    q = _plat(question)
    return bool(_TICKET.search(q) and _VERBE_TICKET.search(q)) and not re.search(r"\bcomment\b[^.?!]{0,30}\bticket", q)


def historique_demande(question: str) -> bool:
    return bool(_HISTORIQUE.search(_plat(question)))


def etat_voyant_precise(question: str) -> bool:
    return bool(re.search(r"\b(fixe|clignot)", _plat(question)))


def partie_documentaire(question: str) -> str:
    """Question sans les phrases qui commandent un outil (« consulte l'historique », « prépare un ticket »)."""
    phrases = [p for p in re.split(r"(?<=[.?!])\s+", question) if p.strip()]
    utiles = [p for p in phrases if not historique_demande(p) and not ticket_demande(p)]
    return " ".join(utiles) or question


def familles_citees(texte: str) -> set[str]:
    q, f = _plat(texte or ""), set()
    if re.search(r"\bmdp\b|\bpompes?\b|\beq-p-", q):
        f.add("MDP")
    if re.search(r"\bmdc\b|\bcompresseurs?\b|\beq-c-", q):
        f.add("MDC")
    return f


def repere_dans(question: str) -> str | None:
    return normaliser_repere(question)
