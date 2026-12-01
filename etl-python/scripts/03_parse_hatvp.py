"""Étape 03 — Déclarations HATVP (Open Data officiel).

Sources :
  * https://www.hatvp.fr/livraison/opendata/liste.csv      (index des déclarations, statut de publication)
  * https://www.hatvp.fr/livraison/merge/declarations.xml  (contenu des déclarations publiées, ~80 Mo)

Le XML est lu en flux (`lxml.etree.iterparse` + `clear()`), sans jamais le charger en mémoire.
Rapprochement : `id_origine` du CSV (= identifiant acteur AN) puis nom + prénom + date de naissance pour le XML.

Rubriques retenues : activités professionnelles (5 dernières années), activités de conseil, participations
financières, fonctions dirigeantes, mandats électifs, fonctions bénévoles, biens immobiliers (si DSP publiée).
Rubriques volontairement NON importées : activités du conjoint et des collaborateurs (données de tiers
qui ne sont pas des élus), observations libres.

Usage :
    python scripts/03_parse_hatvp.py [--limit N] [--refresh]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from lxml import etree

import database
from common import fetch, first_given_name, log, norm_name, parse_date, setup_logging, source_date

HATVP_LISTE = "https://www.hatvp.fr/livraison/opendata/liste.csv"
HATVP_XML = "https://www.hatvp.fr/livraison/merge/declarations.xml"
HATVP_BASE = "https://www.hatvp.fr"
HATVP_DOSSIERS = "https://www.hatvp.fr/livraison/dossiers/"
HATVP_OPENDATA_PAGE = "https://www.hatvp.fr/open-data/"
NON_PUBLIE = "[Données non publiées]"

# balise XML → (rubrique OTTP, champ description, champ organisme)
RUBRIQUES = {
    "activProfCinqDerniereDto": ("activites_professionnelles", "description", "employeur"),
    "activConsultantDto": ("activites_conseil", "description", "nomEmployeur"),
    "participationFinanciereDto": ("participations_financieres", "nomSociete", None),
    "participationDirigeantDto": ("fonctions_dirigeantes", "activite", "nomSociete"),
    "mandatElectifDto": ("mandats_electifs", "descriptionMandat", None),
    "fonctionBenevoleDto": ("fonctions_benevoles", "descriptionActivite", "nomStructure"),
    "immeubleDto": ("biens_immobiliers", "nature", "localisation"),
}
LIBELLES = {
    "activites_professionnelles": "Activités professionnelles (5 dernières années)",
    "activites_conseil": "Activités de conseil",
    "participations_financieres": "Participations financières",
    "fonctions_dirigeantes": "Fonctions dirigeantes dans un organisme",
    "mandats_electifs": "Mandats électifs",
    "fonctions_benevoles": "Fonctions bénévoles",
    "biens_immobiliers": "Biens immobiliers",
}


# ---------------------------------------------------------------------------
# Parsing (fonctions pures, testées)
# ---------------------------------------------------------------------------
def clean_text(x: Optional[str]) -> Optional[str]:
    if x is None:
        return None
    t = re.sub(r"\s+", " ", x.replace(NON_PUBLIE, " ")).strip()
    if not t:
        return None
    return t


def is_non_publie(x: Optional[str]) -> bool:
    return x is not None and NON_PUBLIE in x


def parse_montant(x: Optional[str]) -> Tuple[Optional[float], str]:
    """'10 312' -> (10312.0, DECLARE) ; '[Données non publiées]' -> (None, NON_PUBLIE) ; '' -> (None, NON_CHIFFRE).

    Un « 0 » déclaré est conservé comme 0 mesuré.
    """
    if x is None:
        return None, "NON_CHIFFRE"
    if is_non_publie(x):
        return None, "NON_PUBLIE"
    t = re.sub(r"[\s  €]", "", x).replace(",", ".")
    if not t:
        return None, "NON_CHIFFRE"
    try:
        return float(t), "DECLARE"
    except ValueError:
        return None, "NON_CHIFFRE"


def parse_remuneration(item) -> Tuple[List[dict], Optional[str]]:
    rem = item.find("remuneration")
    if rem is None:
        return [], None
    nature = clean_text(rem.findtext("brutNet"))
    out = []
    for m in rem.findall("montant/montant"):
        val, st = parse_montant(m.findtext("montant"))
        annee = clean_text(m.findtext("annee"))
        out.append({"annee": int(annee) if annee and annee.isdigit() else None, "montant": val, "statut": st})
    if not out and rem.text and rem.text.strip():  # participations : <remuneration>0</remuneration>
        val, st = parse_montant(rem.text)
        out.append({"annee": None, "montant": val, "statut": st})
    return out, nature


def month_to_iso(x: Optional[str]) -> Optional[str]:
    """'05/2022' -> '2022-05'."""
    t = clean_text(x)
    if not t:
        return None
    m = re.fullmatch(r"(\d{2})/(\d{4})", t)
    return f"{m.group(2)}-{m.group(1)}" if m else t


def parse_items(decl) -> Tuple[List[dict], Dict[str, str]]:
    """Renvoie (items, etat_rubriques) où etat_rubriques[rubrique] ∈ {NEANT, DECLARE, ABSENTE}."""
    items, etat = [], {}
    for tag, (rub, f_desc, f_org) in RUBRIQUES.items():
        sec = decl.find(tag)
        if sec is None:
            etat[rub] = "ABSENTE"
            continue
        rows = sec.findall("items/items")
        if sec.findtext("neant") == "true" and not rows:
            etat[rub] = "NEANT"
            continue
        etat[rub] = "DECLARE" if rows else "NEANT"
        for it in rows:
            rems, nature = parse_remuneration(it)
            montant, annee, statut = None, None, "NON_CHIFFRE"
            if rub == "participations_financieres":
                montant, statut = parse_montant(it.findtext("evaluation"))
                nature = "evaluation"
            elif rems:
                known = [r for r in rems if r["statut"] == "DECLARE"]
                last = max(known, key=lambda r: r["annee"] or 0) if known else rems[-1]
                montant, annee, statut = last["montant"], last["annee"], last["statut"]
            items.append({
                "rubrique": rub,
                "description": clean_text(it.findtext(f_desc)) if f_desc else None,
                "organisme": clean_text(it.findtext(f_org)) if f_org else None,
                "date_debut": month_to_iso(it.findtext("dateDebut")),
                "date_fin": month_to_iso(it.findtext("dateFin")),
                "montant": montant, "montant_annee": annee, "montant_nature": nature, "montant_statut": statut,
                "remunerations": "|".join(f"{r['annee'] or ''}:{'np' if r['statut'] == 'NON_PUBLIE' else ('' if r['montant'] is None else int(r['montant']))}"
                                          for r in rems) or None,
            })
    return items, etat


def fmt_eur(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ") + " €"


def resume(items: List[dict], etat: Dict[str, str], date_depot: Optional[str], url_fiche: str) -> List[str]:
    """Synthèse factuelle et neutre, sans interprétation."""
    by = defaultdict(list)
    for it in items:
        by[it["rubrique"]].append(it)
    out = []
    for rub, lib in LIBELLES.items():
        st = etat.get(rub)
        if st in (None, "ABSENTE"):
            continue
        rows = by.get(rub, [])
        if st == "NEANT" or not rows:
            out.append(f"{lib} : néant déclaré.")
            continue
        phrase = f"{lib} : {len(rows)} déclaration(s)"
        chiffres = [r["montant"] for r in rows if r["montant_statut"] == "DECLARE" and r["montant"] is not None]
        if rub == "participations_financieres" and chiffres:
            phrase += f", valeur totale déclarée {fmt_eur(sum(chiffres))}"
        elif chiffres:
            phrase += f", dont {len(chiffres)} avec un montant déclaré"
        np_ = sum(1 for r in rows if r["montant_statut"] == "NON_PUBLIE")
        if np_:
            phrase += f" ; {np_} montant(s) non publié(s) par la HATVP"
        exemples = [r["organisme"] or r["description"] for r in rows if (r["organisme"] or r["description"])][:3]
        if exemples:
            phrase += " (" + " ; ".join(exemples) + ")"
        out.append(phrase + ".")
    out.append(f"Déclaration déposée le {database.date_fr(date_depot)} — fiche publique : {url_fiche}")
    return out


def famille(type_declaration: Optional[str]) -> str:
    """DIAM → dia, DIM → di, DSPM → dsp : déclaration initiale et modificatives d'une même famille."""
    t = (type_declaration or "").lower()
    return t[:-1] if t.endswith("m") else t


def iter_declarations(path: Path) -> Iterator:
    """Itère sur les <declaration> en libérant la mémoire au fur et à mesure."""
    for _, el in etree.iterparse(str(path), events=("end",), tag="declaration", huge_tree=True,
                                 resolve_entities=False, no_network=True):
        yield el
        el.clear()
        while el.getprevious() is not None:
            del el.getparent()[0]


def person_key(nom: Optional[str], prenom: Optional[str], dob: Optional[str]) -> str:
    return f"{norm_name(re.sub(r'[(].*?[)]', '', nom or ''))}|{first_given_name(prenom)}|{dob or ''}"


# ---------------------------------------------------------------------------
def load_liste(path: Path) -> Dict[str, List[dict]]:
    """{id_an (PAxxxx): [toutes les lignes de liste.csv de la personne, tous mandats confondus]}.

    Les lignes « député » portent `id_origine` (= acteur AN) ; les déclarations au titre d'autres mandats
    (maire, conseiller départemental…) sont rattachées par la même page nominative (`url_dossier`).
    """
    raw = path.read_bytes().decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(raw), delimiter=";"))
    slug_to_an: Dict[str, str] = {}
    for r in rows:
        if r.get("type_mandat") == "depute" and r.get("id_origine") and r.get("url_dossier"):
            slug_to_an[r["url_dossier"]] = f"PA{r['id_origine'].strip()}"
    out: Dict[str, List[dict]] = defaultdict(list)
    for r in rows:
        an = f"PA{r['id_origine'].strip()}" if (r.get("type_mandat") == "depute" and r.get("id_origine")) \
            else slug_to_an.get(r.get("url_dossier") or "")
        if an:
            out[an].append(r)
        # index secondaire par nom (sénateurs, eurodéputés, membres du Gouvernement) : « NOM|PRENOM »
        out["NOM:" + norm_name(r.get("nom")) + "|" + first_given_name(r.get("prenom"))].append(r)
    return out


def lignes_liste(liste: Dict[str, List[dict]], p) -> List[dict]:
    """Lignes de liste.csv d'une personne : par identifiant AN, sinon par nom si une seule page nominative."""
    if p["id_an"] and liste.get(p["id_an"]):
        return liste[p["id_an"]]
    rows = liste.get("NOM:" + norm_name(p["nom"]) + "|" + first_given_name(p["prenom"]), [])
    pages = {r.get("url_dossier") for r in rows}
    return rows if len(pages) == 1 else []


def run(limit: Optional[int], refresh: bool) -> dict:
    liste_path = fetch(HATVP_LISTE, refresh=refresh)
    xml_path = fetch(HATVP_XML, refresh=refresh, timeout=600)
    date_od = source_date(HATVP_XML) or date.today().isoformat()
    liste = load_liste(liste_path)

    conn = database.connect()
    personnes = conn.execute(
        "SELECT p.id_personne, p.id_an, p.nom, p.prenom, p.date_naissance, p.url_hatvp, p.date_debut_mandat_courant, "
        "p.en_exercice, p.chambre, (SELECT MAX(COALESCE(m.date_fin, '9999')) FROM carriere_mandats m "
        " WHERE m.id_personne = p.id_personne AND m.niveau IN ('national','europeen','gouvernement')) AS fin_dernier_mandat "
        "FROM personnes p ORDER BY p.en_exercice DESC, p.id_personne").fetchall()
    if limit:
        personnes = personnes[:limit]
    by_key = {person_key(p["nom"], p["prenom"], p["date_naissance"]): p for p in personnes}
    by_dob = defaultdict(list)
    for p in personnes:
        by_dob[p["date_naissance"]].append(p)
    ids = [p["id_personne"] for p in personnes]
    conn.executemany("DELETE FROM hatvp_declarations WHERE id_personne = ?", [(i,) for i in ids])

    database.audit(conn, "etl_source", cible_type="dataset", cible_id="HATVP_XML", source_url=HATVP_XML,
                   details={"etape": "03", "date_donnee": date_od})
    database.audit(conn, "etl_source", cible_type="dataset", cible_id="HATVP_LISTE", source_url=HATVP_LISTE,
                   details={"etape": "03"})

    # slug et fiche publique depuis la liste
    fiche = {}
    for p in personnes:
        rows = lignes_liste(liste, p)
        dossier = next((r["url_dossier"] for r in rows if r.get("url_dossier")), None)
        fiche[p["id_personne"]] = (HATVP_BASE + dossier) if dossier else p["url_hatvp"]
        if dossier:
            conn.execute("UPDATE personnes SET hatvp_slug = ? WHERE id_personne = ?",
                         (dossier.rstrip("/").split("/")[-1], p["id_personne"]))

    counters = {"decl": 0, "items": 0, "fichiers_individuels": 0}
    per_person: Dict[str, List[dict]] = defaultdict(list)
    seen = set()

    def ingest(decl, p, source_url: str) -> None:
        g = decl.find("general")
        uuid = decl.findtext("uuid")
        if g is None or not uuid or uuid in seen:
            return
        seen.add(uuid)
        typ = (g.findtext("typeDeclaration/id") or "").strip()
        if (g.findtext("declarationModificative") or "").strip() == "true" and not typ.endswith("M"):
            typ += "M"  # DIA → DIAM, DI → DIM, DSP → DSPM (codification de liste.csv)
        depot = parse_date((decl.findtext("dateDepot") or "")[:10])
        items, etat = parse_items(decl)
        url_f = fiche[p["id_personne"]] or HATVP_OPENDATA_PAGE
        # document officiel : rapprochement type + date de dépôt dans liste.csv
        doc = next((r for r in lignes_liste(liste, p)
                    if famille(r.get("type_document")) == famille(typ) and r.get("nom_fichier")
                    and depot and parse_date(r.get("date_depot")) and abs((parse_date(r["date_depot"]) - depot).days) <= 2),
                   None)
        if doc:
            typ = doc["type_document"].upper()  # codification officielle de liste.csv (DIA / DIAM / DI / DIM…)
        dm = parse_date(g.findtext("dateDebutMandat"))
        rec = {
            "id_declaration": uuid, "id_personne": p["id_personne"], "type_declaration": typ,
            "libelle_type": clean_text(g.findtext("typeDeclaration/label")),
            "type_mandat_hatvp": clean_text(g.findtext("qualiteMandat/codTypeMandatFichier"))
                                 or clean_text(g.findtext("qualiteMandat/typeMandat")),
            "mandat_concerne": clean_text(g.findtext("qualiteDeclarantForPDF")) or clean_text(g.findtext("mandat/label")),
            "date_depot": depot.isoformat() if depot else None,
            "date_publication": (doc.get("date_publication") or None) if doc else None,
            "date_debut_mandat": dm.isoformat() if dm else None,
            "nb_items": len(items),
            "resume_bullet_points": json.dumps(resume(items, etat, depot.isoformat() if depot else None, url_f),
                                               ensure_ascii=False),
            "url_fiche_hatvp": url_f,
            "url_document": HATVP_DOSSIERS + doc["nom_fichier"] if doc else None,
            "source_url": source_url,
        }
        cols = list(rec)
        decl_rowid = conn.execute(f"INSERT OR REPLACE INTO hatvp_declarations ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                                  tuple(rec.values())).lastrowid
        for i, it in enumerate(items):
            it = {"id_decl": decl_rowid, **it}
            c2 = list(it)
            conn.execute(f"INSERT OR REPLACE INTO hatvp_items ({','.join(c2)}) VALUES ({','.join('?' * len(c2))})",
                         tuple(it.values()))
        per_person[p["id_personne"]].append(rec)
        counters["decl"] += 1
        counters["items"] += len(items)

    # 1) fichier consolidé, lu en flux
    for decl in iter_declarations(xml_path):
        dec = decl.find("general/declarant")
        if dec is None:
            continue
        dob = parse_date(dec.findtext("dateNaissance"))
        p = by_key.get(person_key(dec.findtext("nom"), dec.findtext("prenom"), dob.isoformat() if dob else None))
        if p is None and dob:  # nom d'usage différent : date de naissance + prénom, candidat unique
            cands = [c for c in by_dob.get(dob.isoformat(), [])
                     if first_given_name(c["prenom"]) == first_given_name(dec.findtext("prenom"))]
            p = cands[0] if len(cands) == 1 else None
        if p is not None:
            ingest(decl, p, HATVP_XML)

    # 2) historique complet : toute déclaration publiée (« Livrée », fichier XML Open Data) listée dans liste.csv
    #    pour la personne — tous types et tous mandats — et absente du fichier consolidé est lue dans son fichier
    #    individuel officiel. Les DSP de parlementaires ne sont pas publiées (consultation en préfecture).
    todo = []
    for p in personnes:
        deja = {(r["type_declaration"].lower(), r["date_depot"]) for r in per_person.get(p["id_personne"], [])}
        for r in lignes_liste(liste, p):
            if not r.get("open_data", "").endswith(".xml"):
                continue
            if r.get("type_document", "").lower().startswith("dsp") and r.get("type_mandat") in ("depute", "senateur"):
                continue  # DSP de parlementaires : consultables en préfecture, jamais publiées en ligne
            d = parse_date(r.get("date_depot"))
            typ = famille(r.get("type_document"))
            if d and any(famille(t) == typ and dd and abs((parse_date(dd) - d).days) <= 2 for t, dd in deja):
                continue  # déjà lue dans le fichier consolidé (dates CSV/XML parfois décalées d'un jour)
            todo.append((p, HATVP_DOSSIERS + r["open_data"]))

    def _get(url):
        try:
            return fetch(url, refresh=refresh, ttl_hours=24 * 7)
        except RuntimeError:
            log.warning("fichier HATVP individuel indisponible : %s", url)
            return None

    log.info("historique HATVP : %d fichier(s) individuel(s) à lire", len(todo))
    with ThreadPoolExecutor(max_workers=6) as ex:  # téléchargements polis, en parallèle limité
        paths = list(ex.map(_get, [u for _, u in todo]))
    for (p, url), path in zip(todo, paths):
        if path is None:
            continue
        for decl in iter_declarations(path):
            ingest(decl, p, url)
            counters["fichiers_individuels"] += 1
    n_decl, n_items = counters["decl"], counters["items"]

    # historique trié du plus récent au plus ancien (rang 1 = plus récente), répercuté sur les items
    for pid, recs in per_person.items():
        ordre = sorted(recs, key=lambda r: (r["date_depot"] or "", r["date_publication"] or "", r["id_declaration"]),
                       reverse=True)
        for rang, r in enumerate(ordre, start=1):
            conn.execute("UPDATE hatvp_declarations SET rang_chronologique = ? WHERE id_declaration = ?",
                         (rang, r["id_declaration"]))
            conn.execute("UPDATE hatvp_items SET rang_declaration = ? WHERE id_decl = "
                         "(SELECT rowid FROM hatvp_declarations WHERE id_declaration = ?)", (rang, r["id_declaration"]))

    # dernière déclaration par famille (DIA/DIAM = parlementaire ; autres)
    for pid, recs in per_person.items():
        fams = defaultdict(list)
        for r in recs:
            fams["parlementaire" if r["type_declaration"].startswith("DIA") else r["type_declaration"]].append(r)
        for rs in fams.values():
            last = max(rs, key=lambda r: r["date_depot"] or "")
            conn.execute("UPDATE hatvp_declarations SET est_derniere = 1 WHERE id_declaration = ?", (last["id_declaration"],))
    # synthèse rédigée conservée pour la dernière déclaration de chaque famille (les autres sont détaillées par leurs items)
    conn.execute("UPDATE hatvp_declarations SET resume_bullet_points = NULL WHERE est_derniere = 0")

    stats = statuts_hatvp(conn, personnes, per_person, liste, fiche, date_od)
    stats.update({"declarations": n_decl, "items": n_items, "fichiers_individuels": counters["fichiers_individuels"]})
    conn.commit()
    conn.close()
    log.info("HATVP : %s", stats)
    return stats


def est_mandat_courant(decl: dict, debut_mandat: Optional[str]) -> bool:
    """Une DIA/DIAM relève du mandat en cours si elle a été déposée après son début (ou le vise, à 31 j près)."""
    if not debut_mandat:
        return False
    d0 = date.fromisoformat(debut_mandat[:10])
    dm = parse_date(decl.get("date_debut_mandat"))
    dd = parse_date(decl.get("date_depot"))
    return bool((dd and dd >= d0) or (dm and abs((dm - d0).days) <= 31))


def statuts_hatvp(conn, personnes, per_person, liste, fiche, date_od: str) -> dict:
    stats = defaultdict(int)
    for p in personnes:
        pid = p["id_personne"]
        rows = lignes_liste(liste, p)
        url = fiche[pid] or HATVP_OPENDATA_PAGE
        debut = p["date_debut_mandat_courant"] or ""
        parl = [r for r in per_person.get(pid, []) if r["type_declaration"].startswith("DIA")]
        depute_courant = bool(p["en_exercice"]) and p["chambre"] == "AN"
        courantes = [r for r in parl if est_mandat_courant(r, debut)] if depute_courant else per_person.get(pid, [])
        dsp = [r for r in rows if r.get("type_document", "").startswith("dsp") and r.get("type_mandat") == "depute"]
        details = {
            "declarations_publiees_open_data": len(per_person.get(pid, [])),
            "dsp": ("Déclaration de situation patrimoniale déposée le " + database.date_fr(max(r["date_depot"] for r in dsp))
                    + " : pour les parlementaires, consultable uniquement en préfecture (code électoral LO135-2), "
                      "non publiée en Open Data.") if dsp and any(r["date_depot"] for r in dsp) else
                   None,
        }
        details = {k: v for k, v in details.items() if v is not None}
        if courantes:
            last = max(courantes, key=lambda r: r["date_depot"] or "")
            database.set_statut(
                conn, pid, "hatvp_declaration", "DISPONIBLE", date_donnee=last["date_depot"], url_source=url,
                message=f"Déclaration {last['type_declaration']} déposée le "
                        f"{database.date_fr(last['date_depot'])}, publiée dans le jeu Open Data de la HATVP "
                        f"(version du {database.date_fr(date_od)}).", details=details)
            stats["DISPONIBLE"] += 1
            continue
        fin = p["fin_dernier_mandat"]
        if not rows and not p["en_exercice"] and fin and fin < "2014-01-01":
            database.set_statut(
                conn, pid, "hatvp_declaration", "NON_APPLICABLE", date_donnee=date_od, url_source=HATVP_OPENDATA_PAGE,
                message="Mandats achevés avant la création de la HATVP (loi du 11 octobre 2013) : pas de déclaration "
                        "publiée en Open Data.")
            stats["NON_APPLICABLE"] += 1
            continue
        dia_rows = [r for r in rows if r.get("type_document", "").startswith("dia")]
        recent = [r for r in dia_rows if (r.get("date_depot") or "") >= debut[:10]]
        if recent:
            r = max(recent, key=lambda r: r.get("date_depot") or "")
            statut_hatvp = r.get("statut_publication") or "non précisé"
            msg = (f"Déclaration HATVP ({r['type_document'].upper()}) déposée le {database.date_fr(r.get('date_depot'))} "
                   f"mais non encore publiée dans le jeu Open Data officiel au {database.date_fr(date_od)} "
                   f"(statut HATVP : « {statut_hatvp} »).")
        elif parl:
            last = max(parl, key=lambda r: r["date_depot"] or "")
            msg = (f"Déclaration HATVP pour le mandat en cours non encore publiée dans le jeu Open Data officiel au "
                   f"{database.date_fr(date_od)} ; la dernière déclaration publiée date du "
                   f"{database.date_fr(last['date_depot'])} (mandat précédent).")
        elif depute_courant or p["en_exercice"]:
            msg = (f"Déclaration HATVP non encore publiée dans le jeu Open Data officiel au {database.date_fr(date_od)}.")
        else:
            msg = (f"Aucune déclaration publiée dans le jeu Open Data de la HATVP au {database.date_fr(date_od)} pour cet "
                   f"ancien mandat (déclarations antérieures non republiées ou rapprochement impossible).")
        database.set_statut(conn, pid, "hatvp_declaration", "NON_PUBLIEE_OU_EN_COURS", date_donnee=date_od,
                            url_source=url, message=msg, details=details)
        stats["NON_PUBLIEE_OU_EN_COURS"] += 1
    return dict(stats)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    setup_logging(args.verbose)
    run(args.limit, args.refresh)


if __name__ == "__main__":
    main()
