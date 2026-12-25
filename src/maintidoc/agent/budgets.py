"""Budgets appliqués par le code : appels au modèle, appels MCP, durée de traitement automatique."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import yaml

from maintidoc.config import ROOT


class BudgetDepasse(Exception):
    pass


@dataclass(frozen=True)
class Budgets:
    appels_mcp_max: int
    appels_modele_max: int
    duree_max_s: float
    reserve_creation_s: float
    image_max_pixels: int
    figures_max: int
    sources_max: int
    source_max_caracteres: int
    tokens_max: int
    modifications_max: int


def charger_budgets() -> Budgets:
    return Budgets(**yaml.safe_load((ROOT / "config" / "budgets.yaml").read_text(encoding="utf-8")))


@dataclass
class Compteur:
    """Consommation d'une demande. Reconstruit depuis l'état à chaque nœud, puis réécrit dans l'état : le temps
    d'attente de l'approbation humaine n'est donc jamais compté."""

    budgets: Budgets
    modele: int = 0
    mcp: int = 0
    avant_s: float = 0.0
    creation: bool = False
    _t0: float = field(default_factory=time.perf_counter)

    @property
    def duree_s(self) -> float:
        return self.avant_s + time.perf_counter() - self._t0

    def reste_s(self) -> float:
        reserve = 0 if self.creation else self.budgets.reserve_creation_s
        return self.budgets.duree_max_s - reserve - self.duree_s

    def _temps(self) -> float:
        r = self.reste_s()
        if r <= 0:
            raise BudgetDepasse("duree")
        return r

    def prendre_modele(self) -> float:
        """Réserve un appel au modèle et retourne le délai maximal de cet appel."""
        if self.modele >= self.budgets.appels_modele_max:
            raise BudgetDepasse("appels_modele")
        reste = self._temps()
        self.modele += 1
        return reste

    def prendre_mcp(self) -> float:
        if self.mcp >= self.budgets.appels_mcp_max:
            raise BudgetDepasse("appels_mcp")
        reste = self._temps()
        self.mcp += 1
        return min(reste, 10.0)
