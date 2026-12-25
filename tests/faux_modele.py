"""Faux modèle pour les tests : rejoue des sorties choisies et garde les messages reçus."""

from maintidoc.generation.client_vlm import ModeleIndisponible, SortieNonConforme
from maintidoc.schemas import AnalyseVisuelle, BrouillonModele, ReponseModele, VerificationPreuves


def visuel(**kw):
    return AnalyseVisuelle(**{"lisible": True, "modele": "MDP-200", "repere_equipement": "EQ-P-002",
                              "voyants": [{"repere": "V2", "couleur": "orange", "allume": True}], "code_affiche": None,
                              "autres_textes": [], **kw})


def reponse(*affirmations, statut="answered", **kw):
    return ReponseModele(**{"statut": statut, "incertitudes": [], "contradictions": [], "question_precision": None,
                            "affirmations": [{"texte": t, "nature": n, "references": list(r)} for t, n, r in affirmations],
                            **kw})


class FauxModele:
    modele = "faux-modele"

    def __init__(self, visuel=None, reponse=None, brouillon=None, verdict=True, pannes=0, non_conformes=0):
        self.sorties = {AnalyseVisuelle: visuel, ReponseModele: reponse, BrouillonModele: brouillon or BrouillonModele(
            titre="Préalarme palier récurrente", description="Voyant V2 orange constaté. Contrôler le graissage.")}
        self.verdict, self.pannes, self.non_conformes = verdict, pannes, non_conformes
        self.recus = []

    def generer(self, messages, schema, delai_s, tokens_max):
        assert delai_s > 0
        self.recus.append((schema.__name__, messages))
        if self.pannes:
            self.pannes -= 1
            raise ModeleIndisponible("panne")
        if self.non_conformes:
            self.non_conformes -= 1
            raise SortieNonConforme(schema.__name__)
        if schema is VerificationPreuves:
            return VerificationPreuves(verdicts=[{"numero": i, "extrait": "", "soutenue": self.verdict} for i in range(1, 9)])
        s = self.sorties[schema]
        return s(messages) if callable(s) else s

    def texte(self, schema: str) -> str:
        """Texte utilisateur du dernier appel fait avec ce schéma."""
        return next(m[1]["content"][-1]["text"] for n, m in reversed(self.recus) if n == schema)
