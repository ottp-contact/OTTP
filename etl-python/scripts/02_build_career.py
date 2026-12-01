"""Étape 02 — Reconstitution des carrières, détection des cumuls et estimations indemnitaires.

Pour chaque personne de la table `personnes` :
  1. Mandats nationaux et gouvernementaux depuis l'historique AN (AMO30, depuis 1997) :
     député (par législature), sénateur, membre du Gouvernement.
  2. Mandats locaux et européens en cours depuis le Répertoire National des Élus (data.gouv.fr),
     par rapprochement sur la clé RNE calculée à l'étape 01.
  3. Détection des chevauchements (`est_cumul_mandat`), application des plafonds de cumul
     (ordonnance 58-1210 art. 4 / CGCT L2123-20) et calcul de `indemnite_mensuelle_estimee`,
     `cumul_periode_estime`, `ecretement_estime` (estimations Vue B).

Usage :
    python scripts/02_build_career.py [--limit N] [--refresh]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional

import database
from career_engine import (Baremes, Mandat, cle_fonction_locale, cle_gouvernement, compute_indemnites,
                           detect_cumuls, type_epci)
from institutions import EP_API, SENAT_BASE, Index, load_pe, load_senat_mandats
from common import (CONFIG_DIR, date_debut_effective, SOURCES, as_list, fetch, fetch_json, fetch_zip_dir, iso, norm_name,
                    load_json_file, log, parse_date, setup_logging)

GEO = SOURCES["GEO_API"]
GEO_TTL = 24 * 30

# Fichiers RNE exploités : slug → (type_mandat, niveau, parlementaire)
RNE_FILES = {
    "elus-conseiller-municipal-cm": ("CONSEILLER_MUNICIPAL", "local", False),
    "elus-conseiller-communautaire-epci": ("CONSEILLER_COMMUNAUTAIRE", "local", False),
    "elus-conseiller-departemental-cd": ("CONSEILLER_DEPARTEMENTAL", "local", False),
    "elus-conseiller-regional-cr": ("CONSEILLER_REGIONAL", "local", False),
    "elus-membre-dune-assemblee-ma": ("MEMBRE_ASSEMBLEE_TERRITORIALE", "local", False),
    "elus-conseiller-darrondissement-ca": ("CONSEILLER_ARRONDISSEMENT", "local", False),
    "elus-conseillers-des-francais-de-letranger-cons": ("CONSEILLER_FRANCAIS_ETRANGER", "local", False),
    "elus-assemblee-des-francais-de-letranger-afe": ("MEMBRE_AFE", "local", False),
    "elus-senateur-sen": ("SENATEUR", "national", True),
    "elus-representant-parlement-europeen-rpe": ("DEPUTE_EUROPEEN", "europeen", False),
}

MANDAT_COLS = (
    "id_mandat", "id_personne", "type_mandat", "niveau", "est_parlementaire", "fonction", "fonction_cle",
    "libelle", "organe_ref", "territoire_code", "territoire_libelle", "population_reference", "legislature",
    "date_debut", "date_fin", "en_cours", "cause_fin", "source", "source_url", "est_cumul_mandat",
    "mandats_concurrents", "jours_en_cumul", "bareme_cle", "bareme_reference", "bareme_reference_url",
    "bareme_confiance", "duree_jours", "indemnite_mensuelle_estimee", "cumul_periode_estime",
    "ecretement_estime", "jours_sans_bareme", "indemnite_statut", "dates_connues", "detail_calcul",
    "remuneration_declaree",
)


# ---------------------------------------------------------------------------
# Populations légales (geo.api.gouv.fr — INSEE)
# ---------------------------------------------------------------------------
class Populations:
    def __init__(self, refresh: bool = False):
        self.refresh = refresh
        self._memo: Dict[str, Optional[int]] = {}

    def _get(self, key: str, url: str, agg: bool = False) -> Optional[int]:
        if key in self._memo:
            return self._memo[key]
        try:
            data = fetch_json(url, ttl_hours=GEO_TTL, refresh=self.refresh)
            if agg:
                val = sum(int(c.get("population") or 0) for c in data) or None
            else:
                val = data.get("population")
        except Exception as exc:  # noqa: BLE001 — population inconnue => indemnité non estimée
            log.warning("population indisponible (%s) : %s", key, exc)
            val = None
        self._memo[key] = val
        return val

    def commune(self, code: str) -> Optional[int]:
        return self._get(f"com:{code}", f"{GEO}/communes/{code}?fields=population") if code else None

    def epci(self, siren: str) -> Optional[int]:
        return self._get(f"epci:{siren}", f"{GEO}/epcis/{siren}?fields=population") if siren else None

    def departement(self, code: str) -> Optional[int]:
        return self._get(f"dep:{code}", f"{GEO}/communes?codeDepartement={code}&fields=population&format=json",
                         agg=True) if code else None

    def region(self, code: str) -> Optional[int]:
        return self._get(f"reg:{code}", f"{GEO}/communes?codeRegion={code}&fields=population&format=json",
                         agg=True) if code else None


def prefetch_populations(pops: "Populations", rne_rows: Dict[str, List[dict]]) -> None:
    """Précharge en parallèle (8 requêtes) les populations nécessaires : communes, EPCI, départements, régions."""
    from concurrent.futures import ThreadPoolExecutor
    taches = set()
    for rows in rne_rows.values():
        for r in rows:
            t = r["_type"]
            if t == "CONSEILLER_MUNICIPAL" and r.get("Code de la commune"):
                taches.add(("commune", r["Code de la commune"]))
            elif t == "CONSEILLER_COMMUNAUTAIRE" and r.get("N° SIREN"):
                taches.add(("epci", r["N° SIREN"]))
            elif t == "CONSEILLER_DEPARTEMENTAL" and r.get("Code du département"):
                taches.add(("departement", r["Code du département"]))
            elif t == "CONSEILLER_REGIONAL" and r.get("Code de la région"):
                taches.add(("region", r["Code de la région"]))
    log.info("populations INSEE : %d territoires à charger (cache compris)", len(taches))
    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(lambda t: getattr(pops, t[0])(t[1]), sorted(taches)))


# ---------------------------------------------------------------------------
# Mandats AN (AMO30)
# ---------------------------------------------------------------------------
def an_mandats(acteur: dict, organes_dir: Path, id_personne: str) -> List[dict]:
    out = []
    for m in as_list((acteur.get("mandats") or {}).get("mandat")):
        t = m.get("typeOrgane")
        q = (m.get("infosQualite") or {}).get("libQualite")
        deb = parse_date(date_debut_effective(m)) if t == "ASSEMBLEE" else parse_date(m.get("dateDebut"))
        if not deb:
            continue
        base = {
            "id_mandat": f"AN:{m['uid']}",
            "id_personne": id_personne,
            "organe_ref": (m.get("organes") or {}).get("organeRef"),
            "legislature": m.get("legislature"),
            "date_debut": deb,
            "date_fin": parse_date(m.get("dateFin")),
            "cause_fin": ((m.get("mandature") or {}).get("causeFin")),
            "source": "AN_AMO30",
            "source_url": SOURCES["AN_AMO30"],
            "fonction": q,
        }
        lieu = ((m.get("election") or {}).get("lieu")) or {}
        if t == "ASSEMBLEE":
            circo = f"{lieu.get('numDepartement')}-{lieu.get('numCirco')}" if lieu.get("numCirco") else None
            out.append({**base, "type_mandat": "DEPUTE", "niveau": "national", "est_parlementaire": True,
                        "libelle": f"Député(e) — {m.get('legislature')}e législature",
                        "territoire_code": circo,
                        "territoire_libelle": f"{lieu.get('departement')} ({lieu.get('numCirco')}e circ.)" if circo else None,
                        "bareme": "parlementaire", "fonction": "Député"})
        elif t == "SENAT" and (q or "").upper() == "SENATEUR":
            out.append({**base, "type_mandat": "SENATEUR", "niveau": "national", "est_parlementaire": True,
                        "libelle": "Sénateur / Sénatrice", "territoire_code": lieu.get("numDepartement"),
                        "territoire_libelle": lieu.get("departement"), "bareme": "parlementaire",
                        "fonction": "Sénateur"})
        elif t == "MINISTERE" and q and q.lower() != "en mission":
            org_file = organes_dir / f"{base['organe_ref']}.json"
            lib = None
            if org_file.exists():
                lib = load_json_file(org_file)["organe"].get("libelle")
            out.append({**base, "type_mandat": "MEMBRE_GOUVERNEMENT", "niveau": "gouvernement",
                        "est_parlementaire": False, "libelle": lib or q, "bareme": cle_gouvernement(q)})
    return out


# ---------------------------------------------------------------------------
# Mandats Sénat (data.senat.fr) et Parlement européen (data.europarl.europa.eu)
# ---------------------------------------------------------------------------
LIB_TYPE = {"SENATEUR": ("Sénateur / Sénatrice", "national", True, "parlementaire"),
            "DEPUTE": ("Député(e)", "national", True, "parlementaire"),
            "DEPUTE_EUROPEEN": ("Représentant(e) au Parlement européen", "europeen", False, "depute_europeen")}


def senat_rows(mandats: List[dict], id_personne: str) -> List[dict]:
    out = []
    for m in mandats:
        url = SENAT_BASE + m["fichier"]
        if m["type"] == "LOCAL_SANS_DATES":
            t = {"Municipales": "CONSEILLER_MUNICIPAL", "Cantonales": "CONSEILLER_DEPARTEMENTAL",
                 "Départementales": "CONSEILLER_DEPARTEMENTAL", "Régionales": "CONSEILLER_REGIONAL"}.get(m.get("type_local") or "",
                                                                                                      "MANDAT_LOCAL")
            out.append({"id_mandat": m["id"], "id_personne": id_personne, "type_mandat": t, "niveau": "local",
                        "est_parlementaire": False, "fonction": m.get("fonction"), "libelle": m.get("fonction") or "Mandat local",
                        "organe_ref": None, "territoire_code": None, "territoire_libelle": m.get("libelle_organisme"),
                        "population_reference": None, "legislature": None, "date_debut": None, "date_fin": None,
                        "cause_fin": None, "source": "SENAT:ODSEN_MANDAT_LOCAL", "source_url": url, "dates_connues": 0,
                        "_en_cours_declare": m.get("en_cours"), "base_cle": None, "fn_cle": None, "fonction_debut": None})
            continue
        lib, niveau, parl, bar = LIB_TYPE[m["type"]]
        out.append({"id_mandat": m["id"], "id_personne": id_personne, "type_mandat": m["type"], "niveau": niveau,
                    "est_parlementaire": parl, "fonction": lib.split(" ")[0], "libelle": lib, "organe_ref": None,
                    "territoire_code": None, "territoire_libelle": None, "population_reference": None, "legislature": None,
                    "date_debut": parse_date(m["debut"]), "date_fin": parse_date(m["fin"]), "cause_fin": m.get("cause_fin"),
                    "source": f"SENAT:{m['fichier'].replace('.csv', '')}", "source_url": url, "bareme": bar})
    return out


def pe_rows(mandats: List[dict], id_personne: str, id_pe: str) -> List[dict]:
    return [{"id_mandat": m["id"], "id_personne": id_personne, "type_mandat": "DEPUTE_EUROPEEN", "niveau": "europeen",
             "est_parlementaire": False, "fonction": "Député européen", "libelle": f"Député(e) européen(ne) — {m['terme']}e législature",
             "organe_ref": f"ep-{m['terme']}", "territoire_code": "FR", "territoire_libelle": "France", "population_reference": None,
             "legislature": m["terme"], "date_debut": parse_date(m["debut"]), "date_fin": parse_date(m["fin"]), "cause_fin": None,
             "source": "PE:API_MEPS", "source_url": f"{EP_API}/{id_pe}?format=application%2Fld%2Bjson", "bareme": "depute_europeen"}
            for m in mandats]


# ---------------------------------------------------------------------------
# Mandats déclarés à la HATVP (<mandatElectifDto>) — complètent l'historique
# ---------------------------------------------------------------------------
def classer_mandat_hatvp(desc: str) -> Optional[tuple]:
    """Libellé libre HATVP → (type_mandat, niveau, fonction_cle_locale, barème national)."""
    d = norm_name(desc)
    if re.search(r"PARLEMENT EUROPEEN|DEPUTE EUROPEEN|DEPUTEE EUROPEENNE|EURODEPUTE", d):
        return "DEPUTE_EUROPEEN", "europeen", None, "depute_europeen"
    if re.search(r"\bSENAT", d):
        return "SENATEUR", "national", None, "parlementaire"
    if re.search(r"\bDEPUTE", d):
        return "DEPUTE", "national", None, "parlementaire"
    if re.search(r"MINISTRE|SECRETAIRE D ETAT|PREMIER MINISTRE", d):
        return "MEMBRE_GOUVERNEMENT", "gouvernement", None, None
    if re.search(r"COMMUNAUT|METROPOL|AGGLOMERATION|INTERCOMMUN|EPCI|\bCC\b|\bCA\b", d):
        return "CONSEILLER_COMMUNAUTAIRE", "local", ("president" if "PRESIDENT" in d and "VICE" not in d else
                                                      "vice" if "VICE" in d else None), None
    if re.search(r"REGION|REGIONAL", d):
        return "CONSEILLER_REGIONAL", "local", ("president" if "PRESIDENT" in d and "VICE" not in d else
                                                 "vice" if "VICE" in d else None), None
    if re.search(r"DEPARTEMENT|GENERAL|CANTON", d):
        return "CONSEILLER_DEPARTEMENTAL", "local", ("president" if "PRESIDENT" in d and "VICE" not in d else
                                                      "vice" if "VICE" in d else None), None
    if re.search(r"ADJOINT", d):
        return "CONSEILLER_MUNICIPAL", "local", "adjoint", None
    if re.search(r"\bMAIRE\b", d):
        return "CONSEILLER_MUNICIPAL", "local", "maire", None
    if re.search(r"MUNICIPAL|ARRONDISSEMENT|CONSEIL DE PARIS", d):
        return "CONSEILLER_MUNICIPAL", "local", None, None
    return None


def mois_debut(x: Optional[str]) -> Optional[date]:
    m = re.fullmatch(r"(\d{2})/(\d{4})", (x or "").strip())
    return date(int(m.group(2)), int(m.group(1)), 1) if m else None


def mois_fin(x: Optional[str]) -> Optional[date]:
    d = mois_debut(x)
    if not d:
        return None
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def hatvp_mandats(personnes: List[dict], refresh: bool) -> Dict[str, List[dict]]:
    """{id_personne: [mandats déclarés]} — dédoublonnés entre déclarations successives."""
    h = _load_module("03_parse_hatvp.py", "hatvp03")
    xml = fetch(h.HATVP_XML, refresh=refresh, timeout=600)
    idx = Index()
    for p in personnes:
        idx.add(dict(p))
    out: Dict[str, List[dict]] = {}
    for decl in h.iter_declarations(xml):
        dec = decl.find("general/declarant")
        if dec is None:
            continue
        dob = parse_date(dec.findtext("dateNaissance"))
        p = idx.find(dec.findtext("nom"), dec.findtext("prenom"), dob.isoformat() if dob else None) if dob else None
        if p is None:
            continue
        uuid = decl.findtext("uuid")
        depot = parse_date((decl.findtext("dateDepot") or "")[:10])
        for it in decl.findall("mandatElectifDto/items/items"):
            desc = h.clean_text(it.findtext("descriptionMandat"))
            cls = classer_mandat_hatvp(desc or "")
            deb = mois_debut(h.clean_text(it.findtext("dateDebut")))
            if not cls or not deb:
                continue
            fin = mois_fin(h.clean_text(it.findtext("dateFin")))
            rems, nature = h.parse_remuneration(it)
            rem = "|".join(f"{r['annee']}:{int(r['montant'])}" for r in rems if r["statut"] == "DECLARE" and r["annee"]) or None
            out.setdefault(p["id_personne"], []).append({
                "desc": desc, "cls": cls, "debut": deb, "fin": fin, "depot": depot, "uuid": uuid,
                "remuneration": f"{nature or ''} {rem}".strip() if rem else None})
    return out


def hatvp_rows(decls: List[dict], id_personne: str) -> List[dict]:
    # fusion des mêmes mandats déclarés dans plusieurs déclarations (même type + même libellé + même début)
    fusion: Dict[tuple, dict] = {}
    for d in sorted(decls, key=lambda d: d["depot"] or date.min):
        k = (d["cls"][0], norm_name(d["desc"]), d["debut"])
        cur = fusion.get(k)
        if cur is None or (d["fin"] or date.max) > (cur["fin"] or date.max) or d["depot"] and cur["depot"] and d["depot"] > cur["depot"]:
            fusion[k] = d
    rows = []
    for d in fusion.values():
        t, niveau, fn, bar = d["cls"]
        fin, cause = d["fin"], None
        if fin is None and d["depot"]:  # en cours lors de la déclaration : fin inconnue après cette date
            fin, cause = d["depot"], f"Fin non déclarée — mandat en cours à la déclaration HATVP du {d['depot'].strftime('%d/%m/%Y')}"
        base_cle, fn_cle = None, None
        if niveau == "local":
            base_cle, fn_cle = {
                "CONSEILLER_MUNICIPAL": ("conseiller_municipal", {"maire": "maire", "adjoint": "adjoint_maire"}.get(fn or "")),
                "CONSEILLER_DEPARTEMENTAL": ("conseiller_departemental", {"president": "president_conseil_departemental", "vice": "vice_president_conseil_departemental"}.get(fn or "")),
                "CONSEILLER_REGIONAL": ("conseiller_regional", {"president": "president_conseil_regional", "vice": "vice_president_conseil_regional"}.get(fn or "")),
                "CONSEILLER_COMMUNAUTAIRE": ("conseiller_communautaire", None),
            }[t]
        uid = hashlib.sha256(f"{id_personne}|{t}|{d['desc']}|{d['debut']}".encode()).hexdigest()[:12]
        row = {"id_mandat": f"HATVP:{uid}", "id_personne": id_personne, "type_mandat": t, "niveau": niveau,
               "est_parlementaire": t in ("DEPUTE", "SENATEUR"), "fonction": d["desc"], "libelle": d["desc"],
               "organe_ref": None, "territoire_code": None, "territoire_libelle": None, "population_reference": None,
               "legislature": None, "date_debut": d["debut"], "date_fin": fin, "cause_fin": cause,
               "source": "HATVP:declaration", "source_url": f"https://www.hatvp.fr/livraison/merge/declarations.xml#{d['uuid']}",
               "remuneration_declaree": d["remuneration"]}
        if bar:
            row["bareme"] = bar
        elif t == "MEMBRE_GOUVERNEMENT":
            row["bareme"] = cle_gouvernement(d["desc"])
        else:
            row.update({"base_cle": base_cle, "fn_cle": fn_cle, "fonction_debut": None})
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# Dédoublonnage multi-sources
# ---------------------------------------------------------------------------
PRIORITE = {  # source la plus officielle pour chaque type de mandat
    "DEPUTE": {"AN": 3, "SENAT": 2, "RNE": 1.5, "HATVP": 1}, "SENATEUR": {"SENAT": 3, "AN": 2, "RNE": 1.5, "HATVP": 1},
    "DEPUTE_EUROPEEN": {"PE": 3, "SENAT": 2, "RNE": 1.5, "HATVP": 1}, "MEMBRE_GOUVERNEMENT": {"AN": 3, "HATVP": 1},
}


def famille_source(source: str) -> str:
    return source.split(":")[0].split("_")[0]


def recouvrement(a: dict, b: dict, today: date) -> float:
    """Part de la période la plus courte couverte par l'autre."""
    fa, fb = a["date_fin"] or today, b["date_fin"] or today
    inter = (min(fa, fb) - max(a["date_debut"], b["date_debut"])).days + 1
    duree = min((fa - a["date_debut"]).days, (fb - b["date_debut"]).days) + 1
    return inter / duree if duree > 0 else 0.0


def dedoublonner(rows: List[dict], today: date) -> List[dict]:
    dated = sorted([r for r in rows if r.get("date_debut")],
                   key=lambda r: -PRIORITE.get(r["type_mandat"], {}).get(famille_source(r["source"]), 3 if not r["source"].startswith("HATVP") else 1))
    kept: List[dict] = []
    for r in dated:
        pr = PRIORITE.get(r["type_mandat"], {}).get(famille_source(r["source"]), 3 if not r["source"].startswith("HATVP") else 1)
        doublon = False
        for k in kept:
            if k["type_mandat"] != r["type_mandat"]:
                continue
            pk = PRIORITE.get(k["type_mandat"], {}).get(famille_source(k["source"]), 3 if not k["source"].startswith("HATVP") else 1)
            if pk > pr and recouvrement(k, r, today) >= 0.5:
                doublon = True
                if r.get("remuneration_declaree") and not k.get("remuneration_declaree"):
                    k["remuneration_declaree"] = r["remuneration_declaree"]  # montant déclaré : fait complémentaire
                break
        if not doublon:
            kept.append(r)
    return kept + [r for r in rows if not r.get("date_debut")]


# ---------------------------------------------------------------------------
# Mandats RNE
# ---------------------------------------------------------------------------
def rne_index(resources: Dict[str, str], wanted_keys: set, refresh: bool) -> Dict[str, List[dict]]:
    """Parcourt les fichiers RNE et renvoie {clé_rne: [lignes enrichies]} pour les clés recherchées."""
    rne = _load_step01()
    out: Dict[str, List[dict]] = {}
    for slug, (type_mandat, niveau, parl) in RNE_FILES.items():
        url = resources.get(slug)
        if not url:
            log.warning("ressource RNE absente : %s", slug)
            continue
        rows = rne.read_rne_csv(url, refresh)
        n = 0
        for r in rows:
            dob = iso(parse_date(r.get("Date de naissance")))
            k = rne.rne_key(r.get("Nom de l'élu"), r.get("Prénom de l'élu"), dob)
            if k in wanted_keys:
                out.setdefault(k, []).append({"_slug": slug, "_url": url, "_type": type_mandat, "_niveau": niveau,
                                              "_parl": parl, **r})
                n += 1
        log.info("RNE %-48s %7d lignes, %d rapprochées", slug, len(rows), n)
    return out


def _load_module(fichier: str, nom: str):
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location(nom, Path(__file__).with_name(fichier))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[nom] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_step01():
    import importlib.util
    spec = importlib.util.spec_from_file_location("sync01", Path(__file__).with_name("01_sync_personnes.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def rne_to_mandat(r: dict, id_personne: str, pops: Populations) -> Optional[dict]:
    t = r["_type"]
    deb = parse_date(r.get("Date de début du mandat"))
    if not deb:
        return None
    fonction = (r.get("Libellé de la fonction") or "").strip() or None
    fdeb = parse_date(r.get("Date de début de la fonction"))
    code = lib = None
    population = None
    tepci = None
    if t in ("CONSEILLER_MUNICIPAL", "CONSEILLER_ARRONDISSEMENT"):
        code, lib = r.get("Code de la commune"), r.get("Libellé de la commune")
        population = pops.commune(code) if t == "CONSEILLER_MUNICIPAL" else None
    elif t == "CONSEILLER_COMMUNAUTAIRE":
        code, lib = r.get("N° SIREN"), r.get("Libellé de l'EPCI")
        tepci = type_epci(lib)
        population = pops.epci(code)
    elif t == "CONSEILLER_DEPARTEMENTAL":
        code, lib = r.get("Code du département"), r.get("Libellé du département")
        canton = r.get("Libellé du canton")
        lib = f"{lib} — canton {canton}" if canton else lib
        population = pops.departement(code)
    elif t == "CONSEILLER_REGIONAL":
        code, lib = r.get("Code de la région"), r.get("Libellé de la région")
        population = pops.region(code)
    elif t == "MEMBRE_ASSEMBLEE_TERRITORIALE":
        code = r.get("Code de la collectivité à statut particulier")
        lib = r.get("Libellé de la collectivité à statut particulier")
    elif t == "SENATEUR":
        code, lib = r.get("Code du département"), r.get("Libellé du département")

    if t in ("SENATEUR",):
        base_cle, fn_cle = "parlementaire", None
    elif t == "DEPUTE_EUROPEEN":
        base_cle, fn_cle = "depute_europeen", None
    else:
        base_cle, fn_cle = cle_fonction_locale(t, fonction, tepci)

    ident = hashlib.sha256(f"{r['_slug']}|{id_personne}|{code}|{deb}".encode()).hexdigest()[:16]
    labels = {
        "CONSEILLER_MUNICIPAL": "Conseiller(ère) municipal(e)", "CONSEILLER_COMMUNAUTAIRE": "Conseiller(ère) communautaire",
        "CONSEILLER_DEPARTEMENTAL": "Conseiller(ère) départemental(e)", "CONSEILLER_REGIONAL": "Conseiller(ère) régional(e)",
        "MEMBRE_ASSEMBLEE_TERRITORIALE": "Membre d'assemblée territoriale", "CONSEILLER_ARRONDISSEMENT": "Conseiller(ère) d'arrondissement",
        "CONSEILLER_FRANCAIS_ETRANGER": "Conseiller(ère) des Français de l'étranger", "MEMBRE_AFE": "Membre de l'Assemblée des Français de l'étranger",
        "SENATEUR": "Sénateur / Sénatrice", "DEPUTE_EUROPEEN": "Représentant(e) au Parlement européen",
    }
    return {
        "id_mandat": f"RNE:{ident}", "id_personne": id_personne, "type_mandat": t, "niveau": r["_niveau"],
        "est_parlementaire": r["_parl"], "fonction": fonction, "libelle": labels.get(t, t),
        "organe_ref": None, "territoire_code": code, "territoire_libelle": lib,
        "population_reference": population, "legislature": None, "date_debut": deb, "date_fin": None,
        "cause_fin": None, "source": f"RNE:{r['_slug']}", "source_url": r["_url"],
        "base_cle": base_cle, "fn_cle": fn_cle, "fonction_debut": fdeb,
    }


# ---------------------------------------------------------------------------
def build_person(rows: List[dict], baremes: Baremes, today: date) -> List[Mandat]:
    mandats = []
    for r in rows:
        if not r.get("date_debut"):
            continue  # dates non publiées : affiché, mais exclu des calculs
        if "bareme" in r:  # mandat national / gouvernemental / européen
            base_cle, fn_cle, fdeb = r["bareme"], None, None
        else:
            base_cle, fn_cle, fdeb = r["base_cle"], r["fn_cle"], r["fonction_debut"]
        m = Mandat(
            id_mandat=r["id_mandat"], type_mandat=r["type_mandat"], niveau=r["niveau"],
            date_debut=r["date_debut"], date_fin=r["date_fin"], est_parlementaire=bool(r["est_parlementaire"]),
            fonction=r.get("fonction"), fonction_cle=fn_cle, fonction_debut=fdeb, role_base_cle=base_cle,
            population=r.get("population_reference"),
        )
        mandats.append(m)
    detect_cumuls(mandats, today)
    compute_indemnites(mandats, baremes, today)
    return mandats


REGISTRE_CODES = {"AN_AMO30"}
INCOMPATIBILITE_DEPUIS = date(2017, 6, 18)  # LO 2014-125, premier renouvellement après le 31/03/2017


def flag_incompatibilites(conn, id_personne: str, mandats: List[Mandat], by_id: Dict[str, Mandat],
                          rows: List[dict], today: date) -> int:
    """Signale (sans conclure) un mandat parlementaire concomitant à une fonction exécutive locale.

    Le Code électoral (LO141-1) laisse un délai d'option après l'élection ; un décalage de mise à jour
    entre AN et RNE est aussi possible. L'alerte est donc un signal d'audit, pas un fait de Vue A.
    """
    src = {r["id_mandat"]: r["source_url"] for r in rows}  # (copie prise avant la mise en registre)
    n = 0
    parl = [m for m in mandats if m.est_parlementaire]
    rne_ids = {r["id_mandat"] for r in rows if r["source"].startswith("RNE")}
    # Seuls les mandats locaux du RNE (en cours, datés officiellement) déclenchent une alerte.
    for loc in (m for m in mandats if m.niveau == "local" and m.fonction_cle and m.id_mandat in rne_ids):
        fdeb = max(loc.fonction_debut or loc.date_debut, INCOMPATIBILITE_DEPUIS)
        for pm in parl:
            start = max(fdeb, pm.date_debut)
            end = min(loc.fin_effective(today), pm.fin_effective(today))
            if (end - start).days + 1 > 0:
                database.audit(conn, "alerte_incompatibilite_potentielle", id_personne=id_personne,
                               cible_type="mandat", cible_id=loc.id_mandat, cible_libelle=loc.fonction,
                               date_debut=iso(start), date_fin=iso(end), source_url=src.get(loc.id_mandat),
                               details={"mandat_parlementaire": pm.id_mandat, "jours": (end - start).days + 1,
                                        "regle": "Code électoral LO141-1 (LO 2014-125)",
                                        "statut": "a_verifier"})
                n += 1
    return n


def run(limit: Optional[int], refresh: bool) -> dict:
    today = date.today()
    baremes = Baremes.from_file(CONFIG_DIR / "baremes.json")
    conn = database.connect()
    personnes = [dict(r) for r in conn.execute(
        "SELECT id_personne, id_an, id_senat, id_pe, id_rne, nom, prenom, date_naissance, en_exercice, chambre "
        "FROM personnes ORDER BY en_exercice DESC, id_personne")]
    if limit:
        personnes = personnes[:limit]
    log.info("%d personnes à traiter", len(personnes))

    amo30 = fetch_zip_dir(SOURCES["AN_AMO30"], refresh=refresh)
    amo10 = fetch_zip_dir(SOURCES["AN_AMO10"], refresh=refresh)
    senat = load_senat_mandats(refresh)
    pe = {p["id_pe"]: p["_pe_mandats"] for p in load_pe(refresh)}
    hatvp = hatvp_mandats(personnes, refresh)
    rne = _load_step01()
    resources = rne.rne_resources(refresh)
    rne_meta = rne.rne_resources_meta(refresh)
    wanted = {p["id_rne"] for p in personnes if p["id_rne"]}
    rne_rows = rne_index(resources, wanted, refresh)
    pops = Populations(refresh)
    prefetch_populations(pops, rne_rows)
    rne_date = (rne_meta.get("elus-conseiller-municipal-cm") or {}).get("last_modified")

    for cid, url in (("AN_AMO30", SOURCES["AN_AMO30"]), ("SENAT_ODSEN_ELUSEN", SENAT_BASE + "ODSEN_ELUSEN.csv"),
                     ("SENAT_ODSEN_MANDAT_LOCAL", SENAT_BASE + "ODSEN_MANDAT_LOCAL.csv"), ("PE_API_MEPS", EP_API),
                     ("HATVP_MANDATS_DECLARES", "https://www.hatvp.fr/livraison/merge/declarations.xml")):
        database.audit(conn, "etl_source", cible_type="dataset", cible_id=cid, source_url=url, details={"etape": "02"})
    for slug in RNE_FILES:
        if resources.get(slug):
            database.audit(conn, "etl_source", cible_type="dataset", cible_id=f"RNE:{slug}",
                           source_url=resources[slug], details={"etape": "02"})

    ids = [p["id_personne"] for p in personnes]
    conn.executemany("DELETE FROM carriere_mandats WHERE id_personne = ?", [(i,) for i in ids])
    conn.executemany("DELETE FROM audit_et_reseau WHERE id_personne = ? AND type_lien = 'alerte_incompatibilite_potentielle'",
                     [(i,) for i in ids])

    stats = {"personnes": len(personnes), "mandats": 0, "mandats_cumul": 0, "personnes_cumul": 0,
             "mandats_hatvp_ajoutes": 0, "mandats_sans_dates": 0, "alertes_incompatibilite": 0, "rne_locaux": 0}
    for p in personnes:
        pid = p["id_personne"]
        rows: List[dict] = []
        if p["id_an"]:
            f = amo30 / "json" / "acteur" / f"{p['id_an']}.json"
            if not f.exists():
                f = amo10 / "json" / "acteur" / f"{p['id_an']}.json"
            if f.exists():
                rows += an_mandats(load_json_file(f)["acteur"], f.parent.parent / "organe", pid)
        if p["id_senat"]:
            rows += senat_rows(senat.get(p["id_senat"], []), pid)
        if p["id_pe"]:
            rows += pe_rows(pe.get(p["id_pe"], []), pid, p["id_pe"])
        locaux_rne = [m for m in (rne_to_mandat(r, pid, pops) for r in rne_rows.get(p["id_rne"], [])) if m]
        rows += locaux_rne
        rows += hatvp_rows(hatvp.get(pid, []), pid)
        avant = sum(1 for r in rows if r["source"].startswith("HATVP"))
        rows = dedoublonner(rows, today)
        stats["mandats_hatvp_ajoutes"] += sum(1 for r in rows if r["source"].startswith("HATVP"))
        stats["rne_locaux"] += bool(locaux_rne)
        _ = avant
        if not p["en_exercice"] or p["chambre"] != "AN":
            n = len(locaux_rne)
            database.set_statut(
                conn, pid, "rne", "DISPONIBLE", date_donnee=rne_date, url_source=SOURCES["RNE_DATASET_PAGE"],
                message=(f"{n} mandat(s) local(aux) en cours rapproché(s) du Répertoire national des élus (mise à jour du "
                         f"{database.date_fr(rne_date)}, rapprochement nom + prénom + date de naissance)." if n else
                         f"Aucun mandat local en cours trouvé au Répertoire national des élus (mise à jour du "
                         f"{database.date_fr(rne_date)}, rapprochement nom + prénom + date de naissance)."))

        mandats = build_person(rows, baremes, today)
        by_id = {m.id_mandat: m for m in mandats}
        any_cumul = False
        for r in rows:
            m = by_id.get(r["id_mandat"])
            if m is None:  # mandat sans dates publiées
                rec = {**r, "est_parlementaire": int(bool(r["est_parlementaire"])), "date_debut": None, "date_fin": None,
                       "en_cours": 1 if r.get("_en_cours_declare") else 0, "dates_connues": 0,
                       "indemnite_statut": "NON_APPLICABLE", "jours_sans_bareme": 0, "jours_en_cumul": 0, "est_cumul_mandat": 0}
                stats["mandats_sans_dates"] += 1
            else:
                fin = m.fin_effective(today)
                rec = {
                    **r,
                    "est_parlementaire": int(bool(r["est_parlementaire"])),
                    "fonction_cle": m.fonction_cle,
                    "date_debut": iso(r["date_debut"]),
                    "date_fin": iso(r["date_fin"]),
                    "en_cours": 1 if r["date_fin"] is None or r["date_fin"] >= today else 0,
                    "dates_connues": 1,
                    "est_cumul_mandat": 1 if m.concurrents else 0,
                    "mandats_concurrents": json.dumps(sorted(m.concurrents)) if m.concurrents else None,
                    "jours_en_cumul": m.jours_en_cumul,
                    "bareme_cle": m.bareme_cle,
                    "bareme_reference": m.bareme_reference,
                    "bareme_reference_url": None,  # résolue côté client depuis baremes.json (références légales)
                    "bareme_confiance": m.bareme_confiance,
                    "duree_jours": (fin - m.date_debut).days + 1,
                    "indemnite_mensuelle_estimee": m.indemnite_mensuelle,
                    # Transparence : pas de cumul affiché si une partie de la période n'a pas de barème connu.
                    "cumul_periode_estime": m.cumul_periode if m.indemnite_statut == "ESTIMEE" else None,
                    "ecretement_estime": m.ecretement if m.indemnite_statut == "ESTIMEE" else None,
                    "jours_sans_bareme": m.jours_sans_bareme,
                    "indemnite_statut": m.indemnite_statut,
                    "detail_calcul": json.dumps(m.segments, separators=(",", ":")) if m.segments else None,
                }
                stats["mandats_cumul"] += rec["est_cumul_mandat"]
                any_cumul |= bool(rec["est_cumul_mandat"])
            if rec["source"] in REGISTRE_CODES or rec["source"].startswith(("SENAT:", "RNE:")):
                database.register_source(conn, rec["source"], rec["source_url"])
                rec["source_url"] = None  # résolue via registre_sources
            conn.execute(
                f"INSERT OR REPLACE INTO carriere_mandats ({','.join(MANDAT_COLS)}) "
                f"VALUES ({','.join('?' * len(MANDAT_COLS))})",
                tuple(rec.get(c) for c in MANDAT_COLS),
            )
            stats["mandats"] += 1
        stats["personnes_cumul"] += any_cumul
        stats["alertes_incompatibilite"] += flag_incompatibilites(conn, pid, mandats, by_id, rows, today)
    conn.commit()
    conn.close()
    log.info("carrières : %s", stats)
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=None, help="ne traiter que les N premières personnes")
    ap.add_argument("--refresh", action="store_true", help="ignorer le cache et retélécharger")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    setup_logging(args.verbose)
    run(args.limit, args.refresh)


if __name__ == "__main__":
    main()
