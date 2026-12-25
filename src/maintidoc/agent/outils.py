"""Client MCP de l'agent. Liste blanche de trois outils ; l'identité signée voyage dans un en-tête HTTP."""

from __future__ import annotations

import asyncio
import json

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from maintidoc.acces.jetons import creer_identite

OUTILS = frozenset({"get_equipment_history", "get_open_tickets", "create_ticket"})


class OutilIndisponible(Exception):
    pass


class ClientMaintenance:
    def __init__(self, url: str):
        self.url = url

    def appeler(self, user_id: str, outil: str, arguments: dict, timeout_s: float) -> dict:
        if outil not in OUTILS:
            raise OutilIndisponible(f"outil non autorisé : {outil}")
        try:
            return asyncio.run(asyncio.wait_for(self._appel(user_id, outil, arguments), timeout_s))
        except Exception as exc:   # réseau, délai, protocole : l'agent continue sans l'outil
            raise OutilIndisponible(type(exc).__name__) from exc

    async def _appel(self, user_id: str, outil: str, arguments: dict) -> dict:
        en_tetes = {"X-Maintidoc-Identite": creer_identite(user_id)}
        async with httpx2.AsyncClient(headers=en_tetes) as http:
            async with Client(streamable_http_client(self.url, http_client=http)) as client:
                res = await client.call_tool(outil, arguments)
        if res.is_error:
            raise RuntimeError("erreur outil")
        data = res.structured_content or json.loads(res.content[0].text)
        if set(data) == {"result"}:
            data = data["result"]
        if not isinstance(data, dict) or "ok" not in data:
            raise RuntimeError("réponse inattendue")
        return data
