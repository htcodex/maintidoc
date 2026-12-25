"""Données de maintenance FICTIVES : PostgreSQL (docker compose) ou SQLite (tests), même code SQL.

Une connexion par opération : pas d'état partagé entre threads, et une coupure de la base ne bloque pas la suite.
Les tables sont remplies au premier démarrage depuis data/fixtures/ (mêmes equipment_id que l'inventaire).
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import yaml

SCHEMA = [
    "CREATE TABLE IF NOT EXISTS mnt_equipements (equipment_id TEXT PRIMARY KEY, family TEXT NOT NULL, model TEXT, "
    "site TEXT, location TEXT)",
    "CREATE TABLE IF NOT EXISTS mnt_interventions (intervention_id TEXT PRIMARY KEY, equipment_id TEXT NOT NULL, "
    "date TEXT, type TEXT, summary TEXT, description TEXT)",
    "CREATE TABLE IF NOT EXISTS mnt_tickets (ticket_id TEXT PRIMARY KEY, equipment_id TEXT NOT NULL, created TEXT, "
    "title TEXT NOT NULL, description TEXT, status TEXT NOT NULL, created_by TEXT NOT NULL, "
    "idempotency_key TEXT UNIQUE)",
    "CREATE TABLE IF NOT EXISTS mnt_evenements (ts TIMESTAMP DEFAULT CURRENT_TIMESTAMP, user_id TEXT, outil TEXT, "
    "equipment_id TEXT, decision TEXT)",
]


class BaseMaintenance:
    def __init__(self, url: str):
        """url : « postgresql://… » ou chemin d'un fichier SQLite."""
        self.url = url
        self.pg = url.startswith("postgres")

    @contextmanager
    def _cnx(self):
        if self.pg:
            import psycopg
            con = psycopg.connect(self.url, connect_timeout=5)
        else:
            con = sqlite3.connect(self.url, timeout=5)
        try:
            yield con
            con.commit()
        finally:
            con.close()

    def _exec(self, con, sql: str, params=()):
        cur = con.cursor()
        cur.execute(sql.replace("?", "%s") if self.pg else sql, params)
        return cur

    def _lignes(self, sql: str, params=()) -> list[dict]:
        with self._cnx() as con:
            cur = self._exec(con, sql, params)
            noms = [d[0] for d in cur.description]
            return [dict(zip(noms, r)) for r in cur.fetchall()]

    def initialiser(self, fixtures: Path):
        parc = yaml.safe_load((fixtures / "equipment.yaml").read_text(encoding="utf-8"))["equipment"]
        hist = json.loads((fixtures / "interventions.json").read_text(encoding="utf-8"))
        with self._cnx() as con:
            for ddl in SCHEMA:
                self._exec(con, ddl)
            for e in parc:
                self._exec(con, "INSERT INTO mnt_equipements VALUES (?,?,?,?,?) ON CONFLICT DO NOTHING",
                           (e["equipment_id"], e["family"], e["model"], e["site"], e["location"]))
            for i in hist["interventions"]:
                self._exec(con, "INSERT INTO mnt_interventions VALUES (?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                           (i["intervention_id"], i["equipment_id"], i["date"], i["type"], i["summary"],
                            i["description"]))
            for t in hist["open_tickets"]:
                self._exec(con, "INSERT INTO mnt_tickets VALUES (?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                           (t["ticket_id"], t["equipment_id"], t["created"], t["title"], "", t["status"],
                            t["created_by"], None))

    def famille(self, equipment_id: str) -> str | None:
        r = self._lignes("SELECT family FROM mnt_equipements WHERE equipment_id = ?", (equipment_id,))
        return r[0]["family"] if r else None

    def historique(self, equipment_id: str) -> list[dict]:
        return self._lignes("SELECT intervention_id, date, type, summary, description FROM mnt_interventions "
                            "WHERE equipment_id = ? ORDER BY date DESC LIMIT 10", (equipment_id,))

    def tickets_ouverts(self, equipment_id: str) -> list[dict]:
        return self._lignes("SELECT ticket_id, created, title, status FROM mnt_tickets "
                            "WHERE equipment_id = ? AND status = 'open' ORDER BY created DESC", (equipment_id,))

    def creer_ticket(self, equipment_id: str, title: str, description: str, user_id: str, cle: str) -> tuple[str, bool]:
        """Retourne (ticket_id, créé). La contrainte UNIQUE sur la clé rend le second envoi sans effet, même en
        cas d'appels simultanés."""
        ticket_id = "TCK-" + cle[:8].upper()
        with self._cnx() as con:
            cur = self._exec(con, "INSERT INTO mnt_tickets VALUES (?,?,?,?,?,'open',?,?) ON CONFLICT DO NOTHING",
                             (ticket_id, equipment_id, date.today().isoformat(), title, description, user_id, cle))
            cree = cur.rowcount == 1
            r = self._exec(con, "SELECT ticket_id FROM mnt_tickets WHERE idempotency_key = ?", (cle,)).fetchone()
        if r is None:   # collision d'identifiant court avec une autre clé : ne jamais annoncer un ticket non créé
            raise RuntimeError("création impossible")
        return r[0], cree

    def compter_tickets(self) -> int:
        return self._lignes("SELECT count(*) AS n FROM mnt_tickets")[0]["n"]

    def journaliser(self, user_id: str, outil: str, equipment_id: str, decision: str):
        """Événement d'accès : qui, quel outil, quel équipement, quelle décision. Jamais le contenu."""
        with self._cnx() as con:
            self._exec(con, "INSERT INTO mnt_evenements (user_id, outil, equipment_id, decision) VALUES (?,?,?,?)",
                       (user_id[:64], outil, equipment_id[:32], decision))
