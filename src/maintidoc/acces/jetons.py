"""Jetons signés (HMAC-SHA256) : identité transmise au serveur MCP et approbation d'un ticket.

- Jeton d'identité : créé par l'API pour l'utilisateur de la requête, envoyé en en-tête HTTP au serveur MCP.
  Le modèle ne le voit pas et ne peut pas changer d'utilisateur.
- Jeton d'approbation : créé UNIQUEMENT par l'API quand l'utilisateur approuve (jamais par le graphe). Il lie
  l'utilisateur, l'empreinte du contenu exact et une clé d'idempotence, et il expire.
Deux secrets distincts : posséder l'un ne permet pas de fabriquer l'autre.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time

DUREE_IDENTITE_S = 300
DUREE_APPROBATION_S = 900


class JetonInvalide(Exception):
    """Jeton absent, falsifié, expiré ou ne correspondant pas à la demande."""


def _secret(nom: str) -> bytes:
    v = os.environ.get(nom, "")
    if len(v) < 32:
        raise RuntimeError(f"{nom} doit être défini (32 caractères au moins), voir .env.example")
    return v.encode()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _signer(secret: bytes, charge: dict) -> str:
    corps = _b64(json.dumps(charge, sort_keys=True, separators=(",", ":")).encode())
    return f"{corps}.{_b64(hmac.new(secret, corps.encode(), hashlib.sha256).digest())}"


def _lire(secret: bytes, jeton: str | None, type_attendu: str) -> dict:
    try:
        corps, signature = (jeton or "").split(".")
        attendu = _b64(hmac.new(secret, corps.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature.encode(), attendu.encode()):
            raise JetonInvalide("signature")
        charge = json.loads(base64.urlsafe_b64decode(corps + "=" * (-len(corps) % 4)))
    except (ValueError, UnicodeError) as exc:
        raise JetonInvalide("format") from exc
    if charge.get("typ") != type_attendu:
        raise JetonInvalide("type")
    if charge.get("exp", 0) < time.time():
        raise JetonInvalide("expiré")
    return charge


def empreinte_ticket(equipment_id: str, title: str, description: str) -> str:
    contenu = json.dumps([equipment_id, title, description], ensure_ascii=False)
    return hashlib.sha256(contenu.encode()).hexdigest()


def creer_identite(user_id: str) -> str:
    return _signer(_secret("MCP_IDENTITY_SECRET"),
                   {"typ": "identite", "sub": user_id, "exp": time.time() + DUREE_IDENTITE_S})


def lire_identite(jeton: str | None) -> str:
    return _lire(_secret("MCP_IDENTITY_SECRET"), jeton, "identite")["sub"]


def creer_approbation(user_id: str, empreinte: str, demande_id: str, duree_s: float = DUREE_APPROBATION_S) -> str:
    """La clé d'idempotence dépend de la demande et du contenu : approuver deux fois ne crée qu'un ticket."""
    cle = hashlib.sha256(f"{demande_id}|{user_id}|{empreinte}".encode()).hexdigest()
    return _signer(_secret("APPROVAL_HMAC_SECRET"),
                   {"typ": "approbation", "sub": user_id, "emp": empreinte, "idem": cle,
                    "exp": time.time() + duree_s})


def verifier_approbation(jeton: str | None, user_id: str, empreinte: str) -> str:
    """Retourne la clé d'idempotence si le jeton vaut pour cet utilisateur et ce contenu exact."""
    charge = _lire(_secret("APPROVAL_HMAC_SECRET"), jeton, "approbation")
    if charge["sub"] != user_id:
        raise JetonInvalide("utilisateur")
    if not hmac.compare_digest(charge["emp"], empreinte):
        raise JetonInvalide("contenu")
    return charge["idem"]
