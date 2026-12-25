"""Crée .env à partir de .env.example avec des secrets aléatoires. N'écrase jamais un .env existant :
les variables manquantes y sont ajoutées, les valeurs présentes sont gardées.

Usage : python scripts/creer_env.py
"""

import re
import secrets
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
SECRETS = {"POSTGRES_PASSWORD", "S3_SECRET_KEY", "APPROVAL_HMAC_SECRET", "MCP_IDENTITY_SECRET"}


def main():
    modele = (RACINE / ".env.example").read_text(encoding="utf-8")
    env = RACINE / ".env"
    actuel = env.read_text(encoding="utf-8") if env.exists() else ""
    presents = {m[1] for m in re.finditer(r"^([A-Z0-9_]+)=", actuel, re.M)}
    lignes = []
    for ligne in modele.splitlines():
        m = re.match(r"^([A-Z0-9_]+)=(.*)$", ligne)
        if m and m[1] in presents:
            continue
        if m and m[1] in SECRETS and not m[2]:
            ligne = f"{m[1]}={secrets.token_hex(32)}"
        if m or not actuel:
            lignes.append(ligne)
    if lignes:
        env.write_text(actuel.rstrip("\n") + ("\n" if actuel else "") + "\n".join(lignes) + "\n", encoding="utf-8")
    print(f".env prêt ({sum('=' in x and not x.startswith('#') for x in lignes)} variable(s) ajoutée(s))")


if __name__ == "__main__":
    main()
