"""Chargeurs des sources institutionnelles officielles (Assemblée nationale, Sénat, Parlement européen).

Chaque chargeur renvoie des « fiches personne » normalisées et les mandats bruts associés ; la fusion des
identités (clé nom + prénom + date de naissance) est faite par 01_sync_personnes.py.
"""
from __future__ import annotations

import csv
import io
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Dict, List, Optional

from common import (AN_FICHE_URL, SOURCES, as_list, date_debut_effective, fetch, fetch_json, fetch_zip_dir,
                    is_official_url, load_json_file, log, norm_name, parse_date, strip_accents, text_of)

SENAT_BASE = "https://data.senat.fr/data/senateurs/"
SENAT_PAGE = "https://data.senat.fr/les-senateurs/"
EP_API = "https://data.europarl.europa.eu/api/v2/meps"
EP_FICHE = "https://www.europarl.europa.eu/meps/fr/{id}"
EP_TERME_COURANT = 10


# ---------------------------------------------------------------------------
# Assemblée nationale (AMO30 : tous les acteurs depuis 1997 ; AMO10 : députés en exercice)
# ---------------------------------------------------------------------------
def load_organes(root) -> Dict[str, dict]:
    out = {}
    for f in (root / "json" / "organe").glob("*.json"):
        o = load_json_file(f)["organe"]
        out[text_of(o["uid"])] = {"libelle": o.get("libelle"), "abrege": o.get("libelleAbrege") or o.get("libelleAbrev"),
                                  "codeType": o.get("codeType")}
    return out


def load_an(refresh: bool = False) -> List[dict]:
    amo30 = fetch_zip_dir(SOURCES["AN_AMO30"], refresh=refresh)
    amo10 = fetch_zip_dir(SOURCES["AN_AMO10"], refresh=refresh)
    organes = load_organes(amo30)
    organes.update(load_organes(amo10))
    courants = {f.stem for f in (amo10 / "json" / "acteur").glob("PA*.json")}
    today = date.today().isoformat()
    out = []
    for f in sorted((amo30 / "json" / "acteur").glob("PA*.json"), key=lambda f: int(f.stem[2:])):
        src10 = amo10 / "json" / "acteur" / f.name
        a = load_json_file(src10 if f.stem in courants and src10.exists() else f)["acteur"]
        if f.stem in courants and src10.exists():  # AMO10 = mandats actifs ; l'historique vient d'AMO30
            hist = as_list((load_json_file(f)["acteur"].get("mandats") or {}).get("mandat"))
            actifs = as_list((a.get("mandats") or {}).get("mandat"))
            uids = {m["uid"] for m in hist}
            a["mandats"] = {"mandat": hist + [m for m in actifs if m["uid"] not in uids]}
        mandats = as_list((a.get("mandats") or {}).get("mandat"))
        types = {m.get("typeOrgane") for m in mandats}
        if not types & {"ASSEMBLEE", "SENAT", "MINISTERE", "GOUVERNEMENT", "PRESREP"}:
            continue
        uid = text_of(a["uid"])
        ec = a["etatCivil"]
        ident = ec["ident"]
        naiss = ec.get("infoNaissance") or {}

        def actif(m):
            return not m.get("dateFin") or m["dateFin"] >= today

        dep_courant = next((m for m in mandats if m.get("typeOrgane") == "ASSEMBLEE" and actif(m)), None)
        gouv_courant = next((m for m in mandats if m.get("typeOrgane") == "MINISTERE" and actif(m)
                             and ((m.get("infosQualite") or {}).get("libQualite") or "").lower() != "en mission"), None)
        gps = sorted([m for m in mandats if m.get("typeOrgane") == "GP"], key=lambda m: m.get("dateDebut") or "")
        gp = next((m for m in gps if actif(m)), gps[-1] if gps else None)
        gp_org = organes.get(((gp or {}).get("organes") or {}).get("organeRef"), {}) if gp else {}
        lieu = (((dep_courant or {}).get("election") or {}).get("lieu")) or {}
        if not lieu:
            last_dep = sorted([m for m in mandats if m.get("typeOrgane") == "ASSEMBLEE"], key=lambda m: m.get("dateDebut") or "")
            lieu = ((last_dep[-1].get("election") or {}).get("lieu") or {}) if last_dep else {}
        hatvp = a.get("uri_hatvp")
        hatvp = text_of(hatvp) if isinstance(hatvp, dict) else hatvp
        prof = a.get("profession") or {}
        a_ete_depute = "ASSEMBLEE" in types
        fiche = AN_FICHE_URL.format(uid=uid) if a_ete_depute else (hatvp if is_official_url(hatvp) else SOURCES["AN_AMO30"])
        circo = f"{lieu['numDepartement']}-{lieu['numCirco']}" if lieu.get("numDepartement") and lieu.get("numCirco") else None
        out.append({
            "id_an": uid, "civilite": ident.get("civ"), "nom": ident.get("nom"), "prenom": ident.get("prenom"),
            "date_naissance": text_of(naiss.get("dateNais")), "ville_naissance": text_of(naiss.get("villeNais")),
            "departement_naissance": text_of(naiss.get("depNais")), "date_deces": text_of(ec.get("dateDeces")),
            "profession": text_of(prof.get("libelleCourant")),
            "categorie_socio_pro": text_of((prof.get("socProcINSEE") or {}).get("catSocPro")),
            "departement": lieu.get("departement"), "circonscription": circo,
            "groupe_politique": gp_org.get("libelle"), "groupe_politique_abrege": gp_org.get("abrege"),
            "date_debut_mandat_courant": date_debut_effective(dep_courant) if dep_courant else None,
            "url_hatvp": hatvp if is_official_url(hatvp) else None,
            "_fiche": fiche, "_source_url": SOURCES["AN_AMO30"],
            "_institutions": {"AN"} if a_ete_depute else set(),
            "_gouv": bool(types & {"MINISTERE", "GOUVERNEMENT"}),
            "_courant": {"AN"} if dep_courant else set(),
            "_gouv_courant": gouv_courant,
            "_suppleants": [s.get("suppleantRef") for s in as_list(((dep_courant or {}).get("suppleants") or {}).get("suppleant"))
                            if s.get("suppleantRef")],
            "_an_senat": "SENAT" in types,
        })
    log.info("AN : %d acteurs (dont %d députés en exercice)", len(out), sum(1 for p in out if p["_courant"]))
    return out


# ---------------------------------------------------------------------------
# Sénat (data.senat.fr)
# ---------------------------------------------------------------------------
def read_senat_csv(name: str, refresh: bool = False) -> List[dict]:
    path = fetch(SENAT_BASE + name, refresh=refresh)
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    lines = [l for l in text.splitlines() if not l.startswith("%")]
    return list(csv.DictReader(io.StringIO("\n".join(lines))))


def senat_date(x: Optional[str]) -> Optional[str]:
    d = parse_date((x or "")[:10])
    return d.isoformat() if d else None


def senat_slug(nom: str, prenom: str, matricule: str) -> str:
    def s(x):
        x = strip_accents(x or "").lower()
        return re.sub(r"[^a-z0-9]+", "_", x).strip("_")
    return f"{s(nom)}_{s(prenom)}{matricule.lower()}"


def load_senat(refresh: bool = False) -> List[dict]:
    out = []
    for r in read_senat_csv("ODSEN_GENERAL.csv", refresh):
        mat = (r.get("Matricule") or "").strip()
        if not mat:
            continue
        actif = (r.get("État") or "").upper() == "ACTIF"
        out.append({
            "id_senat": mat, "civilite": r.get("Qualité"), "nom": r.get("Nom usuel"), "prenom": r.get("Prénom usuel"),
            "date_naissance": senat_date(r.get("Date naissance")), "date_deces": senat_date(r.get("Date de décès")),
            "profession": r.get("Description de la profession") or None,
            "categorie_socio_pro": r.get("Catégorie professionnelle") or None,
            "departement": r.get("Circonscription") or None,
            "groupe_politique_senat": r.get("Groupe politique") or None,
            "_fiche": f"https://www.senat.fr/senateur/{senat_slug(r.get('Nom usuel'), r.get('Prénom usuel'), mat)}.html",
            "_source_url": SENAT_BASE + "ODSEN_GENERAL.csv",
            "_institutions": {"SENAT"}, "_courant": {"SENAT"} if actif else set(),
        })
    log.info("Sénat : %d sénateurs (dont %d en exercice)", len(out), sum(1 for p in out if p["_courant"]))
    return out


def load_senat_mandats(refresh: bool = False) -> Dict[str, List[dict]]:
    """{matricule: [mandats bruts]} depuis ELUSEN (Sénat), ELUDEP (AN), ELUEUR (PE) et MANDAT_LOCAL (sans dates)."""
    out: Dict[str, List[dict]] = {}

    def add(mat, m):
        out.setdefault(mat, []).append(m)

    for r in read_senat_csv("ODSEN_ELUSEN.csv", refresh):
        if senat_date(r.get("Date de début de mandat")):
            add(r["Matricule"], {"type": "SENATEUR", "id": f"SEN:{r['Identifiant mandat']}", "debut": senat_date(r.get("Date de début de mandat")),
                                 "fin": senat_date(r.get("Date de fin de mandat")), "cause_fin": r.get("Motif fin de mandat") or None,
                                 "fichier": "ODSEN_ELUSEN.csv"})
    for r in read_senat_csv("ODSEN_ELUDEP.csv", refresh):
        if senat_date(r.get("Date de début de mandat")):
            add(r["Matricule"], {"type": "DEPUTE", "id": f"SENDEP:{r['Identifiant mandat']}", "debut": senat_date(r.get("Date de début de mandat")),
                                 "fin": senat_date(r.get("Date de fin de mandat")), "fichier": "ODSEN_ELUDEP.csv"})
    for r in read_senat_csv("ODSEN_ELUEUR.csv", refresh):
        if senat_date(r.get("Date de début de mandat")):
            add(r["Matricule"], {"type": "DEPUTE_EUROPEEN", "id": f"SENEUR:{r['Identifiant mandat']}", "debut": senat_date(r.get("Date de début de mandat")),
                                 "fin": senat_date(r.get("Date de fin de mandat")), "fichier": "ODSEN_ELUEUR.csv"})
    for r in read_senat_csv("ODSEN_MANDAT_LOCAL.csv", refresh):
        org = " ".join(x for x in (r.get("Article organisme"), r.get("Organisme")) if x).strip()
        add(r["Matricule"], {"type": "LOCAL_SANS_DATES", "id": f"SENLOC:{r['Identifiant mandat']}", "debut": None, "fin": None,
                             "fonction": r.get("Fonction"), "type_local": r.get("Type de mandat"), "organisme": r.get("Organisme"),
                             "libelle_organisme": org, "en_cours": (r.get("Mandat en cours") or "").upper() == "OUI",
                             "fichier": "ODSEN_MANDAT_LOCAL.csv"})
    return out


# ---------------------------------------------------------------------------
# Parlement européen (data.europarl.europa.eu — élus représentant la France)
# ---------------------------------------------------------------------------
def load_pe(refresh: bool = False) -> List[dict]:
    ids, off = [], 0
    while True:
        page = fetch_json(f"{EP_API}?country-of-representation=FR&format=application%2Fld%2Bjson&offset={off}&limit=500",
                          refresh=refresh, ttl_hours=24 * 7)
        data = page.get("data", [])
        ids += [d["identifier"] for d in data]
        off += 500
        if len(data) < 500:
            break

    def detail(i):
        try:
            return fetch_json(f"{EP_API}/{i}?format=application%2Fld%2Bjson", refresh=refresh, ttl_hours=24 * 7,
                              retries=6)["data"][0]
        except Exception as exc:  # noqa: BLE001
            log.warning("PE : fiche %s indisponible (%s)", i, exc)
            return None

    with ThreadPoolExecutor(max_workers=2) as ex:  # API publique : débit volontairement limité
        details = list(ex.map(detail, ids))
    manquants = sum(1 for d in details if d is None)
    if manquants:
        log.warning("PE : %d fiche(s) détaillée(s) indisponible(s) sur %d", manquants, len(ids))
    today = date.today().isoformat()
    out = []
    for d in details:
        if not d:
            continue
        mandats = []
        for m in d.get("hasMembership", []):
            org = m.get("organization") or ""
            if m.get("membershipClassification") == "def/ep-entities/EU_INSTITUTION" and org.startswith("org/ep-") \
                    and (m.get("role") or "").endswith("/MEMBER"):
                per = m.get("memberDuring") or {}
                if per.get("startDate"):
                    mandats.append({"type": "DEPUTE_EUROPEEN", "id": f"PE:{m['identifier']}", "debut": per["startDate"][:10],
                                    "fin": (per.get("endDate") or "")[:10] or None, "terme": org.split("-")[-1]})
        if not mandats:
            continue
        courant = any(m["fin"] is None or m["fin"] >= today for m in mandats)
        out.append({
            "id_pe": d["identifier"], "nom": d.get("familyName"), "prenom": d.get("givenName"),
            "civilite": "Mme" if (d.get("hasGender") or "").endswith("FEMALE") else "M.",
            "date_naissance": (d.get("bday") or "")[:10] or None,
            "_fiche": EP_FICHE.format(id=d["identifier"]),
            "_source_url": f"{EP_API}/{d['identifier']}?format=application%2Fld%2Bjson",
            "_institutions": {"PE"}, "_courant": {"PE"} if courant else set(), "_pe_mandats": mandats,
        })
    log.info("Parlement européen : %d élus français (dont %d en exercice)", len(out), sum(1 for p in out if p["_courant"]))
    return out


# ---------------------------------------------------------------------------
# Rapprochement d'identités
# ---------------------------------------------------------------------------
def cle(nom: Optional[str], prenom: Optional[str], dob: Optional[str]) -> str:
    nom = re.sub(r"\(.*?\)", "", nom or "")
    p = norm_name(prenom).split(" ")
    return f"{norm_name(nom)}|{p[0] if p else ''}|{dob or ''}"


def noms_compatibles(a: str, b: str) -> bool:
    ta, tb = set(a.split()), set(b.split())
    if ta & {t for t in tb if len(t) > 2}:
        return True
    ca, cb = a.replace(" ", ""), b.replace(" ", "")
    return bool(ca and cb and (ca in cb or cb in ca))


class Index:
    """Index des personnes fusionnées : clé exacte, puis date de naissance + nom compatible + prénom."""

    def __init__(self):
        self.by_key: Dict[str, dict] = {}
        self.by_dob: Dict[str, List[dict]] = {}

    def add(self, p: dict) -> None:
        self.by_key[cle(p["nom"], p["prenom"], p["date_naissance"])] = p
        if p.get("date_naissance"):
            self.by_dob.setdefault(p["date_naissance"], []).append(p)

    def find(self, nom, prenom, dob) -> Optional[dict]:
        p = self.by_key.get(cle(nom, prenom, dob))
        if p or not dob:
            return p
        n = norm_name(re.sub(r"\(.*?\)", "", nom or ""))
        pre = norm_name(prenom).split(" ")[0] if prenom else ""
        cands = [c for c in self.by_dob.get(dob, [])
                 if noms_compatibles(n, norm_name(re.sub(r"\(.*?\)", "", c["nom"]))) and
                 (norm_name(c["prenom"]).split(" ")[0] == pre or pre in norm_name(c["prenom"]).split(" "))]
        return cands[0] if len(cands) == 1 else None
