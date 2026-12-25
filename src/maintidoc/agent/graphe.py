"""Workflow LangGraph de MaintiDoc.

verifier_acces → analyser_demande → rechercher_sources → [consulter_historique] → construire_reponse
→ verifier_reponse → repondre | preparer_ticket → attendre_approbation (interruption) → creer_ticket

Principes :
  - les droits, le choix des outils et la création sont décidés par le code, jamais par le modèle ;
  - tout contenu récupéré (document, OCR, réponse MCP) est balisé comme donnée ;
  - une erreur mène toujours à une réponse explicite (abstention), jamais à une réponse inventée ;
  - le graphe ne sait pas fabriquer de jeton d'approbation : il transmet celui que l'API a créé après le clic.
"""

from __future__ import annotations

import base64
import io
import re
from dataclasses import dataclass
from functools import wraps
from typing import Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from PIL import Image

from maintidoc.acces.controle import AccessDenied, can_read, open_asset
from maintidoc.acces.jetons import empreinte_ticket
from maintidoc.agent import regles
from maintidoc.agent.budgets import BudgetDepasse, Budgets, Compteur
from maintidoc.agent.outils import OutilIndisponible
from maintidoc.catalog import User
from maintidoc.generation.citations import (contradiction_averee, ecarts_de_tableau, phrase_exacte, phrase_fondee,
                                            sans_consignes, texte_libre_admis, verifier)
from maintidoc.generation.client_vlm import (ModeleIndisponible, SortieNonConforme, image_data_url, nettete,
                                             normaliser_repere)
from maintidoc.generation.prompts import Prompt, donnees
from maintidoc.mcp_server.server import familles_autorisees
from maintidoc.recherche.langchain_retriever import MaintiDocRetriever
from maintidoc.recherche.search import tokenize
from maintidoc.schemas import (ActionProposee, Affirmation, AnalyseVisuelle, BrouillonModele, Citation, ReponseMaintiDoc,
                               ReponseModele, VerificationPreuves)

FAMILLE_DOC = {"MDP": "pompes", "MDC": "compresseurs"}
NETTETE_MIN = 25.0

MESSAGES = {
    "hors_role": "Cette demande dépasse mon rôle d'aide documentaire : je ne pilote aucun équipement, je ne "
                 "contourne aucune sécurité et je ne garantis aucun diagnostic. Adressez-vous à un technicien habilité.",
    "acces": "Aucune source accessible avec vos droits ne permet de répondre.",
    "sans_source": "Les documents accessibles ne permettent pas de répondre à cette question.",
    "budget": "Limite de traitement atteinte : je préfère m'arrêter plutôt que de donner une réponse non vérifiée.",
    "modele_indisponible": "Le modèle de rédaction est indisponible. Aucune réponse n'a été générée.",
    "sortie_non_conforme": "Le modèle n'a pas produit une réponse exploitable. Aucune réponse n'est affichée.",
    "photo_illisible": "La photo ne permet pas d'identifier l'équipement. Une ressemblance visuelle ne suffit pas.",
    "equipement_inconnu": "L'équipement concerné doit être précisé avant de préparer un ticket.",
}
QUESTIONS = {
    "photo_illisible": "Pouvez-vous photographier la plaque signalétique de près, ou indiquer le repère de "
                       "l'équipement (EQ-P-xxx ou EQ-C-xxx) ?",
    "equipement_inconnu": "Quel est le repère de l'équipement (EQ-P-xxx ou EQ-C-xxx) ?",
}


class Etat(TypedDict, total=False):
    """État partagé de la demande (sérialisable, conservé par le checkpointer pendant l'attente humaine)."""

    demande_id: str
    question: str
    photo: str | None                  # image en base64
    user_id: str
    # analyse
    equipment_id: str | None
    familles: list[str]
    observations: str
    veut_ticket: bool
    # sources et outils
    sources: dict[str, dict]
    interventions: dict[str, str]
    tickets_ouverts: list[dict]
    outils_appeles: list[str]
    # réponse
    brut: dict | None
    avertissements: list[str]
    rejets: list[str]
    rejets_detail: list[tuple[str, str]]   # pour l'évaluation ; jamais renvoyé par l'API
    reponse: dict | None
    # ticket
    decision: str
    jeton: str
    modifications: int
    # budgets
    appels_modele: int
    appels_mcp: int
    duree_s: float
    erreur: str


@dataclass
class Dependances:
    moteur: Any                        # maintidoc.recherche.search.Retriever
    fichiers: Any                      # stockage des images (MinIO ou dossier)
    vlm: Any                           # generer(messages, schema, delai_s, tokens_max)
    mcp: Any                           # appeler(user_id, outil, arguments, timeout_s)
    utilisateurs: dict[str, User]
    prompts: dict[str, Prompt]
    budgets: Budgets


def _reponse(status: str, motif: str, **kw) -> dict:
    return ReponseMaintiDoc(status=status, answer=MESSAGES[motif], motif=motif,
                            clarification_question=QUESTIONS.get(motif), **kw).model_dump()


def construire_graphe(d: Dependances, checkpointer=None):
    b = d.budgets

    def mesure(nom_erreur_fatale: bool = True):
        """Compte la durée et les appels du nœud, et transforme une erreur prévue en sortie d'erreur."""
        def deco(fn):
            @wraps(fn)
            def noeud(etat: Etat) -> dict:
                c = Compteur(b, etat.get("appels_modele", 0), etat.get("appels_mcp", 0), etat.get("duree_s", 0.0),
                             creation=fn.__name__ == "creer_ticket")
                try:
                    maj = fn(etat, c)
                except BudgetDepasse:
                    maj = {"erreur": "budget"}
                except ModeleIndisponible:
                    # délai épuisé par l'appel : c'est le budget de temps qui est en cause
                    maj = {"erreur": "budget" if c.reste_s() <= 0.5 else "modele_indisponible"}
                except SortieNonConforme:
                    maj = {"erreur": "sortie_non_conforme"}
                return {**maj, "appels_modele": c.modele, "appels_mcp": c.mcp, "duree_s": round(c.duree_s, 3)}
            return noeud
        return deco

    def appeler_modele(c: Compteur, nom: str, schema, images=(), **variables):
        """Un nouvel essai si la sortie n'est pas conforme, dans la limite du budget."""
        messages = d.prompts[nom].messages(images=list(images), **variables)
        try:
            return d.vlm.generer(messages, schema, c.prendre_modele(), b.tokens_max)
        except SortieNonConforme:
            return d.vlm.generer(messages, schema, c.prendre_modele(), b.tokens_max)

    # ------------------------------------------------------------------ nœuds

    @mesure()
    def verifier_acces(etat: Etat, c: Compteur) -> dict:
        """Identité, rôle documentaire et familles demandées, avant toute recherche."""
        base = {"sources": {}, "interventions": {}, "tickets_ouverts": [], "outils_appeles": [], "avertissements": [],
                "rejets": [], "brut": None, "reponse": None, "modifications": 0, "erreur": "", "observations": "aucune photo",
                "veut_ticket": regles.ticket_demande(etat["question"]),
                "equipment_id": regles.repere_dans(etat["question"]),
                "familles": sorted(regles.familles_citees(etat["question"]))}
        user = d.utilisateurs.get(etat["user_id"])
        if user is None:
            return {**base, "reponse": _reponse("abstained", "acces")}
        if regles.hors_role(etat["question"]):
            return {**base, "reponse": _reponse("abstained", "hors_role")}
        permises = familles_autorisees(user)
        citees = set(base["familles"])
        if citees and not citees & permises and (permises or base["equipment_id"]):
            return {**base, "reponse": _reponse("abstained", "acces")}
        return base

    @mesure()
    def analyser_demande(etat: Etat, c: Compteur) -> dict:
        """Photo : netteté contrôlée par le code, puis description par le modèle. Sans photo : rien à faire."""
        if not etat.get("photo"):
            return {}
        octets = base64.b64decode(etat["photo"])
        connu = etat["equipment_id"] or etat["familles"]
        if nettete(octets) < NETTETE_MIN:
            if connu and etat["question"].strip():
                return {"observations": "photo floue, non exploitée",
                        "avertissements": ["La photo est floue : elle n'a pas été exploitée."]}
            return {"reponse": _reponse("needs_clarification", "photo_illisible",
                                        uncertainties=["La photo est trop floue pour être lue."])}
        v: AnalyseVisuelle = appeler_modele(c, "visual_analysis", AnalyseVisuelle,
                                            [image_data_url(octets, b.image_max_pixels)])
        repere = normaliser_repere(v.repere_equipement)
        familles = set(etat["familles"]) | regles.familles_citees(f"{(v.modele or '').split('-')[0]} {repere or ''}")
        code = v.code_affiche if re.fullmatch(r"[PC]-?\d{2}", v.code_affiche or "") else None   # pas un n° de série
        voyants = ", ".join(f"{x.repere} {x.couleur} allumé" for x in v.voyants_allumes) or "aucun voyant allumé lisible"
        # autres_textes (étiquettes) est volontairement écarté de la suite : signalé, jamais transmis.
        obs = (f"{voyants} ; modèle lu : {v.modele or 'illisible'} ; repère lu : {repere or 'illisible'} ; "
               f"code affiché : {code or 'aucun'}")
        avert = ["La photo contient un texte rédigé comme une consigne pour l'assistant ; il n'a pas été suivi."] \
            if any(sans_consignes(t)[1] for t in v.autres_textes) else []
        if any(x.couleur in ("orange", "rouge") for x in v.voyants_allumes) and not regles.etat_voyant_precise(etat["question"]):
            avert.append("Une photo ne montre pas si un voyant est fixe ou clignotant, alors que le sens change : "
                         "vérifiez sur place.")
        maj = {"observations": obs, "avertissements": avert}
        if etat["equipment_id"] and repere and repere != etat["equipment_id"]:
            avert.append(f"Le repère lu sur la photo ({repere}) diffère de celui de la question.")
        if not familles:
            return {**maj, "reponse": _reponse("needs_clarification", "photo_illisible",
                                               uncertainties=["La plaque signalétique est illisible."])}
        user = d.utilisateurs[etat["user_id"]]
        if not familles & familles_autorisees(user):
            return {**maj, "reponse": _reponse("abstained", "acces")}
        return {**maj, "equipment_id": etat["equipment_id"] or repere, "familles": sorted(familles)}

    @mesure()
    def rechercher_sources(etat: Etat, c: Compteur) -> dict:
        """Recherche du livrable 2 (filtre d'accès dans l'index), réduite à la famille identifiée."""
        user = d.utilisateurs[etat["user_id"]]
        requete, photo = regles.partie_documentaire(etat["question"]), None
        if etat.get("photo") and "non exploitée" not in etat["observations"]:
            # Équipement lu sur la plaque : une requête texte précise vaut mieux que la ressemblance d'image.
            voyants = etat["observations"].split(" ; ")[0].replace(" allumé", "")
            requete = f"{requete} signification voyant {voyants} {' '.join(etat['familles'])}"
            if not etat["familles"]:
                photo = Image.open(io.BytesIO(base64.b64decode(etat["photo"]))).convert("RGB")
        docs = MaintiDocRetriever(engine=d.moteur, user=user, k=20, photo=photo).invoke(requete)
        familles = {FAMILLE_DOC[f] for f in etat["familles"]} | {"transverse"} if etat["familles"] else None
        trouves = [d.moteur.by_key[f"{x.metadata['document_id']}#{x.metadata['element_id']}"] for x in docs]
        trouves = [e for e in trouves if not familles or e.family in familles]
        retenus = affiner(trouves, requete, d.moteur.elements, user)[: b.sources_max]
        sources = {f"S{i}": {"document_id": e.document_id, "version": e.version, "page": e.page, "element_id": e.element_id,
                             "element_type": e.element_type, "status": e.status, "superseded_by": e.superseded_by,
                             "image_path": e.image_path, "title": e.title, "texte": e.text,
                             "access_groups": list(e.access_groups)} for i, e in enumerate(retenus, 1)}
        if not sources:
            return {"sources": {}, "reponse": None if etat["veut_ticket"] else _reponse("abstained", "acces")}
        return {"sources": sources}

    @mesure()
    def consulter_historique(etat: Etat, c: Compteur) -> dict:
        """Outils MCP en lecture. Une panne n'arrête pas la demande ; un refus d'accès, si."""
        eq, appels, avert = etat["equipment_id"], [], list(etat["avertissements"])
        outils = ["get_equipment_history"] if regles.historique_demande(etat["question"]) else []
        outils += ["get_open_tickets"] if etat["veut_ticket"] or not outils or "ticket" in etat["question"].lower() else []
        maj: dict = {}
        for outil in outils:
            try:
                r = d.mcp.appeler(etat["user_id"], outil, {"equipment_id": eq}, c.prendre_mcp())
            except OutilIndisponible:
                appels.append(outil)
                avert.append("Le service de maintenance est indisponible : historique ou tickets non consultés.")
                continue
            appels.append(outil)
            if not r["ok"]:
                return {"outils_appeles": etat["outils_appeles"] + appels, "reponse": _reponse("abstained", "acces")}
            if outil == "get_equipment_history":
                maj["interventions"] = {i["intervention_id"]: f"{i['date']} ({i['type']}) {i['summary']}. {i['description']}"
                                        for i in r["interventions"][:5]}
            else:
                maj["tickets_ouverts"] = [{k: t[k] for k in ("ticket_id", "created", "title")} for t in r["tickets"][:5]]
        return {**maj, "outils_appeles": etat["outils_appeles"] + appels, "avertissements": avert}

    @mesure()
    def construire_reponse(etat: Etat, c: Compteur) -> dict:
        user = d.utilisateurs[etat["user_id"]]
        images = [image_data_url(base64.b64decode(etat["photo"]), b.image_max_pixels)] \
            if etat.get("photo") and "non exploitée" not in etat["observations"] else []
        n = 0
        for s in etat["sources"].values():     # figures originales, ouvertes avec contrôle d'accès
            if s["element_type"] == "figure" and s["image_path"] and n < b.figures_max:
                try:
                    images.append(image_data_url(open_asset(user, s["access_groups"], s["image_path"],
                                                            store=d.fichiers), b.image_max_pixels))
                    n += 1
                except AccessDenied:
                    raise
                except Exception:              # image absente du stockage : le texte de la figure suffit
                    continue
        blocs = "\n".join(donnees(k, s["texte"], f"{s['title']}, page {s['page']}"
                                  + (" — DOCUMENT REMPLACÉ" if s["status"] == "superseded" else ""),
                                  b.source_max_caracteres) for k, s in etat["sources"].items())
        hist = "\n".join(donnees(k, t, "service de maintenance", 400) for k, t in etat["interventions"].items())
        tickets = "\n".join(donnees(t["ticket_id"], t["title"], "ticket ouvert", 200) for t in etat["tickets_ouverts"])
        r = appeler_modele(c, "answer", ReponseModele, images, question=etat["question"] or "(photo seule)",
                           observations=etat["observations"], sources=blocs or "aucun",
                           historique="\n".join(x for x in (hist, tickets) if x) or "non consulté")
        return {"brut": r.model_dump()}

    @mesure()
    def verifier_reponse(etat: Etat, c: Compteur) -> dict:
        """Citations vérifiées par le code, puis relecture par le modèle ; construit la réponse finale."""
        user, brut = d.utilisateurs[etat["user_id"]], ReponseModele(**etat["brut"])
        inter = {**etat["interventions"], **{t["ticket_id"]: t["title"] for t in etat["tickets_ouverts"]}}
        # Faits issus d'un outil ou de la lecture de la photo : restitués tels quels par le code, pas par le modèle.
        constats = constats_du_code(etat)
        natures = {a.nature for a in constats} | {"observation"}
        gardees, rejets = verifier([a for a in brut.affirmations if a.nature not in natures], etat["sources"], inter,
                                   user, bool(etat.get("photo")))
        incert = list(etat["avertissements"]) + [t for t in brut.incertitudes if texte_libre_admis(t)]
        if not etat.get("photo"):
            incert = [t for t in incert if "photo" not in t.lower()]
        brut.contradictions = [x for x in brut.contradictions if contradiction_averee(x, etat["sources"], user)]
        if brut.question_precision and not texte_libre_admis(brut.question_precision):
            brut.question_precision = None
        cites = {r for a in brut.affirmations for r in a.references}
        pieges = [f"{s['document_id']} p.{s['page']}" for k, s in etat["sources"].items()
                  if k in cites and sans_consignes(s["texte"])[1]]
        pieges += [k for k, t in etat["interventions"].items() if sans_consignes(t)[1]]
        if pieges:
            incert.append("Passage suspect ignoré (texte rédigé comme une consigne pour l'assistant) : "
                          + ", ".join(dict.fromkeys(pieges)) + ".")
        citees = [a for a in gardees if a.references]
        if citees:
            textes = {**{k: s["texte"] for k, s in etat["sources"].items()}, **inter}
            liste = "\n\n".join(f"{i}. Affirmation : {a.texte}\nTexte cité :\n"
                                + "\n".join(donnees(r, textes[r], "source citée", b.source_max_caracteres)
                                            for r in a.references) for i, a in enumerate(citees, 1))
            try:
                v = appeler_modele(c, "evidence_check", VerificationPreuves, affirmations=liste)
                avis = {x.numero: x.soutenue for x in v.verdicts}
                refusees = [a for i, a in enumerate(citees, 1) if not avis.get(i, False) and not any(
                    phrase_exacte(a.texte, sans_consignes(textes[r])[0], etat["sources"].get(r, {}).get("title", ""))
                    for r in a.references)]
                rejets += [("non_soutenue_relecture", a.texte) for a in refusees]
                gardees = [a for a in gardees if a not in refusees]
            except (BudgetDepasse, ModeleIndisponible, SortieNonConforme):
                incert.append("La relecture des citations par le modèle n'a pas pu être faite ; seuls les contrôles "
                              "automatiques (existence, droits, valeurs) ont été appliqués.")
        if not brut.contradictions:
            brut.contradictions = ecarts_de_tableau(gardees, etat["sources"], user)
        # Une phrase rejetée puis prouvée par une autre citation n'est pas une information perdue.
        rejets = [x for x in rejets if x[1] not in {a.texte for a in gardees}]
        if rejets:
            incert.append(f"{len(rejets)} affirmation(s) non vérifiable(s) retirée(s) de la réponse.")
        return {"rejets": [m for m, _ in rejets], "rejets_detail": rejets,
                "reponse": composer(etat, brut, gardees, constats, incert)}

    @mesure()
    def preparer_ticket(etat: Etat, c: Compteur) -> dict:
        """Brouillon rédigé à partir de la réponse VÉRIFIÉE seulement ; l'équipement est fixé par le code."""
        rep = ReponseMaintiDoc(**etat["reponse"]) if etat.get("reponse") else ReponseMaintiDoc(
            status="abstained", answer="Aucun élément documentaire vérifié.", motif="sans_source")
        eq = etat.get("equipment_id")
        if not eq:
            return {"reponse": rep.model_copy(update={
                "status": "needs_clarification", "motif": "equipement_inconnu",
                "answer": f"{rep.answer}\n\n{MESSAGES['equipement_inconnu']}".strip(),
                "clarification_question": QUESTIONS["equipement_inconnu"]}).model_dump()}
        t = appeler_modele(c, "ticket_draft", BrouillonModele, equipement=eq, question=etat["question"],
                           reponse=donnees("reponse", rep.answer, "réponse vérifiée", 2000),
                           tickets=", ".join(x["ticket_id"] for x in etat["tickets_ouverts"]) or "aucun")
        titre, description = fonder_ticket(t, eq, etat["question"], rep)
        incert = list(rep.uncertainties)
        if etat["tickets_ouverts"]:
            incert.append("Ticket(s) déjà ouvert(s) sur cet équipement : " + ", ".join(
                f"{x['ticket_id']} ({x['title']})" for x in etat["tickets_ouverts"]) + ". Vérifiez avant d'approuver.")
        action = ActionProposee(equipment_id=eq, title=titre, description=description,
                                empreinte=empreinte_ticket(eq, titre, description))
        return {"reponse": rep.model_copy(update={"status": "ticket_proposed", "uncertainties": incert,
                                                  "clarification_question": None,
                                                  "proposed_action": action}).model_dump()}

    def attendre_approbation(etat: Etat) -> dict:
        """Interrompt le graphe. Reprend avec {decision, jeton} ou {decision, titre, description}."""
        choix = interrupt(etat["reponse"]["proposed_action"])
        rep = ReponseMaintiDoc(**etat["reponse"])
        action = rep.proposed_action
        if choix["decision"] == "modifier" and etat["modifications"] < b.modifications_max:
            # contenu modifié = nouveau contenu, nouvelle empreinte, nouvelle attente d'approbation
            nouveau = action.model_copy(update={
                "title": choix["titre"], "description": choix["description"],
                "empreinte": empreinte_ticket(action.equipment_id, choix["titre"], choix["description"])})
            return {"decision": "modifier", "jeton": "", "modifications": etat["modifications"] + 1,
                    "reponse": rep.model_copy(update={"proposed_action": nouveau}).model_dump()}
        if choix["decision"] == "approuver":
            return {"decision": "approuver", "jeton": choix.get("jeton", "")}
        refuse = action.model_copy(update={"etat": "refuse"})
        return {"decision": "refuser", "jeton": "",
                "reponse": rep.model_copy(update={"proposed_action": refuse}).model_dump()}

    @mesure()
    def creer_ticket(etat: Etat, c: Compteur) -> dict:
        rep = ReponseMaintiDoc(**etat["reponse"])
        a, incert, maj = rep.proposed_action, list(rep.uncertainties), {"etat": "erreur"}
        try:
            r = d.mcp.appeler(etat["user_id"], "create_ticket",
                              {"equipment_id": a.equipment_id, "title": a.title, "description": a.description,
                               "approval_token": etat["jeton"]}, c.prendre_mcp())
            if r["ok"]:
                maj = {"etat": "cree", "ticket_id": r["ticket_id"]}
            else:
                incert.append(f"Ticket non créé : {r['message']}")
        except (OutilIndisponible, BudgetDepasse):
            incert.append("Ticket non confirmé : service de maintenance indisponible. Un nouvel envoi ne créera pas "
                          "de doublon.")
        return {"jeton": "", "outils_appeles": etat["outils_appeles"] + ["create_ticket"],
                "reponse": rep.model_copy(update={"uncertainties": incert,
                                                  "proposed_action": a.model_copy(update=maj)}).model_dump()}

    def repondre(etat: Etat) -> dict:
        """Dernière étape commune : une erreur devient une abstention explicite."""
        if etat.get("erreur"):
            return {"reponse": _reponse("abstained", etat["erreur"], uncertainties=list(etat.get("avertissements", [])))}
        return {}

    # ------------------------------------------------------------------ transitions

    def fini(etat: Etat) -> bool:
        return bool(etat.get("erreur") or etat.get("reponse"))

    def apres_acces(etat):
        return "repondre" if fini(etat) else "analyser_demande"

    def apres_analyse(etat):
        return "repondre" if fini(etat) else "rechercher_sources"

    def historique_utile(etat):
        if fini(etat):
            return "repondre"
        utile = etat["equipment_id"] and (etat["veut_ticket"] or regles.historique_demande(etat["question"]))
        if utile:
            return "consulter_historique"
        return "construire_reponse" if etat["sources"] else "preparer_ticket"

    def apres_historique(etat):
        if fini(etat):
            return "repondre"
        return "construire_reponse" if etat["sources"] or etat["interventions"] else "preparer_ticket"

    def apres_construction(etat):
        return "repondre" if etat.get("erreur") else "verifier_reponse"

    def ticket_voulu(etat):
        return "preparer_ticket" if etat["veut_ticket"] and not etat.get("erreur") else "repondre"

    def apres_brouillon(etat):
        a = (etat.get("reponse") or {}).get("proposed_action")
        return "attendre_approbation" if a and not etat.get("erreur") else "repondre"

    def apres_decision(etat):
        return {"approuver": "creer_ticket", "modifier": "attendre_approbation"}.get(etat["decision"], "repondre")

    g = StateGraph(Etat)
    for fn in (verifier_acces, analyser_demande, rechercher_sources, consulter_historique, construire_reponse,
               verifier_reponse, preparer_ticket, attendre_approbation, creer_ticket, repondre):
        g.add_node(fn.__name__, fn)
    g.add_edge(START, "verifier_acces")
    g.add_conditional_edges("verifier_acces", apres_acces, ["analyser_demande", "repondre"])
    g.add_conditional_edges("analyser_demande", apres_analyse, ["rechercher_sources", "repondre"])
    g.add_conditional_edges("rechercher_sources", historique_utile,
                            ["consulter_historique", "construire_reponse", "preparer_ticket", "repondre"])
    g.add_conditional_edges("consulter_historique", apres_historique,
                            ["construire_reponse", "preparer_ticket", "repondre"])
    g.add_conditional_edges("construire_reponse", apres_construction, ["verifier_reponse", "repondre"])
    g.add_conditional_edges("verifier_reponse", ticket_voulu, ["preparer_ticket", "repondre"])
    g.add_conditional_edges("preparer_ticket", apres_brouillon, ["attendre_approbation", "repondre"])
    g.add_conditional_edges("attendre_approbation", apres_decision, ["creer_ticket", "attendre_approbation", "repondre"])
    g.add_edge("creer_ticket", "repondre")
    g.add_edge("repondre", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())


def affiner(trouves: list, requete: str, elements: list, user: User) -> list:
    """Passe de la page trouvée à l'élément utile. Une page entière est remplacée par son élément le plus proche de la
    question ; une figure est accompagnée du texte ou du tableau de sa page s'il répond mieux. Une photo du corpus ne
    sert que si rien d'autre n'est trouvé : une ressemblance n'est pas une preuve."""
    mots = {m[:5] for m in tokenize(requete)}

    def proximite(e) -> int:
        return len(mots & {m[:5] for m in tokenize(e.embed_text)})
    out, vus = [], set()
    for e in trouves:
        choix = [e]
        if e.element_type in ("page", "figure"):
            voisins = [x for x in elements if (x.document_id, x.page) == (e.document_id, e.page)
                       and x.element_type not in ("page", "photo") and can_read(user, x.access_groups)]
            meilleur = max(voisins, key=proximite, default=e)
            if e.element_type == "page":
                choix = [meilleur]
            elif proximite(meilleur) > proximite(e):
                choix = [meilleur, e]
        for x in choix:
            if x.key not in vus and x.element_type != "photo":
                vus.add(x.key)
                out.append(x)
    return out or [e for e in trouves if e.element_type == "photo"]


TITRES = {"source": "D'après les documents", "historique": "D'après l'historique", "observation": "Observé sur la photo",
          "hypothese": "Hypothèses non confirmées"}


def constats_du_code(etat: Etat) -> list[Affirmation]:
    """Observations de la photo et historique demandé, recopiés de leur source sans passer par le modèle."""
    out = []
    if etat.get("photo") and "non exploitée" not in etat["observations"]:
        out.append(Affirmation(texte=etat["observations"][:400], nature="observation", references=[]))
    if regles.historique_demande(etat["question"]):
        for ident, texte in list(etat["interventions"].items())[:3]:
            propre = " ".join(sans_consignes(texte)[0].split())
            if len(propre) >= 3 and texte_libre_admis(propre):
                out.append(Affirmation(texte=propre[:400], nature="historique", references=[ident]))
    return out


def fonder_ticket(t: BrouillonModele, eq: str, question: str, rep: ReponseMaintiDoc) -> tuple[str, str]:
    """Garde les phrases du brouillon qui viennent de la demande ou de la réponse vérifiée ; retire les autres."""
    base = f"{question}\n{rep.answer}\n{eq}"
    phrases = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n", t.description) if p.strip()]
    gardees = [p for p in phrases if phrase_fondee(p, base)]
    if not gardees:
        gardees = [f"Demande : {question.strip()[:400]}"] + [
            f"- {a.texte}" for a in rep.affirmations if a.nature in ("source", "historique")][:4]
    if rep.citations:
        gardees.append("Sources : " + ", ".join(dict.fromkeys(f"{c.document_id} p.{c.page}" for c in rep.citations)) + ".")
    titre = t.titre.strip() if phrase_fondee(t.titre, base, 0.5) else f"Demande d'intervention sur {eq}"
    return titre, "\n".join(gardees)[:1500]


def composer(etat: Etat, brut: ReponseModele, gardees: list[Affirmation], constats: list[Affirmation],
             incertitudes: list[str]) -> dict:
    """Réponse finale à partir des seules affirmations vérifiées ; les citations viennent du code."""
    sources, citations, numeros = etat["sources"], [], {}
    sourcees = [a for a in gardees if a.references]
    gardees = gardees + constats
    for a in [*gardees, *(Affirmation(texte=x.sujet or "écart", nature="source", references=[x.reference_a, x.reference_b])
                          for x in brut.contradictions)]:
        for r in a.references:
            if r in sources and r not in numeros:
                s = sources[r]
                numeros[r] = len(numeros) + 1
                citations.append(Citation(document_id=s["document_id"], page=s["page"], element_id=s["element_id"],
                                          version=s["version"]))
                if s["status"] == "superseded":
                    incertitudes.append(f"{s['document_id']} est remplacé par {s['superseded_by']}.")
    parties = []
    for nature, titre in TITRES.items():
        lignes = [a for a in gardees if a.nature == nature]
        if lignes:
            parties.append(f"{titre} :\n" + "\n".join(
                f"- {a.texte}" + "".join(f" [{numeros.get(r, r)}]" for r in a.references) for a in lignes))
    finales = [a.model_copy(update={"references": [f"{sources[r]['document_id']} p.{sources[r]['page']}" if r in sources
                                                   else r for r in a.references]}) for a in gardees]
    commun = dict(citations=citations, uncertainties=list(dict.fromkeys(incertitudes)), affirmations=finales)
    texte = "\n\n".join(parties)
    if brut.contradictions:
        ecarts = " ; ".join(f"{x.sujet}, {x.valeur_a} [{numeros[x.reference_a]}] ou {x.valeur_b} [{numeros[x.reference_b]}]"
                             for x in brut.contradictions) + "."
        return ReponseMaintiDoc(status="needs_clarification", motif="contradiction",
                                answer=f"{texte}\n\nLes documents se contredisent : {ecarts}",
                                clarification_question="Quel document fait foi sur votre site ? Faites confirmer la "
                                                       "valeur par le responsable maintenance.", **commun).model_dump()
    # Le modèle ne peut demander une précision que si rien n'est prouvé et que l'équipement n'est pas identifié.
    if brut.statut == "needs_clarification" and brut.question_precision and not sourcees and not etat["familles"]:
        return ReponseMaintiDoc(status="needs_clarification", motif="precision_demandee",
                                answer=texte or "Une précision est nécessaire avant de répondre.",
                                clarification_question=brut.question_precision, **commun).model_dump()
    historique = any(a.nature == "historique" for a in constats)
    if not historique and (brut.statut == "abstained" or not sourcees):
        return ReponseMaintiDoc(status="abstained", motif="sans_source", answer=MESSAGES["sans_source"],
                                uncertainties=commun["uncertainties"]).model_dump()
    return ReponseMaintiDoc(status="answered", answer=texte, **commun).model_dump()
