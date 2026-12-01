"""Étape 01 — Synchronisation des personnes : toutes les personnalités des 4 branches institutionnelles.

Sources officielles :
  * Assemblée nationale — AMO30 (tous les acteurs depuis 1997 : députés, sénateurs, membres du Gouvernement)
    et AMO10 (députés en exercice) ;
  * Sénat — data.senat.fr, ODSEN_GENERAL (sénateurs en exercice et anciens) ;
  * Parlement européen — data.europarl.europa.eu, députés européens élus en France (depuis 1979) ;
  * data.gouv.fr — Répertoire National des Élus (RNE) pour le rapprochement des députés en exercice.
Les identités sont fusionnées sur nom + prénom + date de naissance (repli : nom compatible + même date).

Usage :
    python scripts/01_sync_personnes.py [--limit N] [--refresh] [--keep-db]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import database
from institutions import EP_API, SENAT_BASE, Index, load_an, load_pe, load_senat
from common import (AN_FICHE_URL, date_debut_effective, SOURCES, as_list, fetch, fetch_json, fetch_zip_dir, first_given_name,
                    is_official_url, iso, load_json_file, log, norm_name, parse_date, setup_logging,
                    text_of, utc_now_iso)



# ---------------------------------------------------------------------------
# Répertoire National des Élus
# ---------------------------------------------------------------------------
def rne_resources_meta(refresh: bool = False) -> Dict[str, dict]:
    """Renvoie {slug_fichier: {url, last_modified}} des ressources CSV du RNE publiées sur data.gouv.fr."""
    meta = fetch_json(SOURCES["RNE_DATASET_API"], ttl_hours=6, refresh=refresh)
    out = {}
    for r in meta.get("resources", []):
        url = r.get("url") or ""
        if url.endswith(".csv"):
            out[Path(url).stem] = {"url": url, "last_modified": (r.get("last_modified") or "")[:10] or None}
    return out


def rne_resources(refresh: bool = False) -> Dict[str, str]:
    """Renvoie {slug_fichier: url} des ressources CSV du RNE."""
    return {k: v["url"] for k, v in rne_resources_meta(refresh).items()}


def read_rne_csv(url: str, refresh: bool = False) -> List[dict]:
    path = fetch(url, refresh=refresh)
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    return list(csv.DictReader(io.StringIO(text), delimiter=";"))


def clean_nom(nom: Optional[str]) -> str:
    """Retire les mentions d'homonymie AN, ex. 'Martin (Gironde)' -> 'Martin'."""
    return re.sub(r"\s*\(.*?\)\s*", " ", nom or "").strip()


def rne_key(nom: Optional[str], prenom: Optional[str], dob: Optional[str]) -> str:
    return f"{norm_name(clean_nom(nom))}|{first_given_name(prenom)}|{dob or ''}"


def build_rne_index(rows: List[dict]) -> Tuple[Dict[str, dict], Dict[str, List[dict]]]:
    by_key, by_dob = {}, {}
    for r in rows:
        dob = iso(parse_date(r.get("Date de naissance")))
        k = rne_key(r.get("Nom de l'élu"), r.get("Prénom de l'élu"), dob)
        by_key[k] = r
        if dob:
            by_dob.setdefault(dob, []).append(r)
    return by_key, by_dob


def noms_compatibles(a: str, b: str) -> bool:
    """Noms composés / d'usage : 'FAVENNEC BECOT' ~ 'FAVENNEC', 'K BIDI' ~ 'KBIDI'."""
    ta, tb = set(a.split()), set(b.split())
    if ta & {t for t in tb if len(t) > 2}:
        return True
    ca, cb = a.replace(" ", ""), b.replace(" ", "")
    return bool(ca and cb and (ca in cb or cb in ca))


def match_rne(p: dict, by_key: Dict[str, dict], by_dob: Dict[str, List[dict]],
              all_rows: List[dict]) -> Tuple[Optional[str], str]:
    """Renvoie (clé RNE, méthode). Méthodes : exacte, date+prenom+nom_partiel, aucune."""
    k = rne_key(p["nom"], p["prenom"], p["date_naissance"])
    if k in by_key:
        return k, "exacte"
    nom = norm_name(clean_nom(p["nom"]))
    prenom = first_given_name(p["prenom"])
    cands = [r for r in by_dob.get(p["date_naissance"] or "", [])
             if first_given_name(r["Prénom de l'élu"]) == prenom
             and noms_compatibles(nom, norm_name(r["Nom de l'élu"]))]
    if len(cands) == 1:
        r = cands[0]
        return rne_key(r["Nom de l'élu"], r["Prénom de l'élu"], p["date_naissance"]), "date+prenom+nom_partiel"
    # Prénom d'usage différent (ex. 'Jean-Pierre' / 'Peter') : nom + date de naissance, candidat unique
    cands = [r for r in by_dob.get(p["date_naissance"] or "", [])
             if noms_compatibles(nom, norm_name(r["Nom de l'élu"]))]
    if len(cands) == 1:
        r = cands[0]
        return rne_key(r["Nom de l'élu"], r["Prénom de l'élu"], p["date_naissance"]), "date+nom"
    # Date de naissance divergente entre sources : nom + prénom + département, candidat unique
    dep = norm_name(p.get("departement"))
    cands = [r for r in all_rows
             if norm_name(r["Nom de l'élu"]) == nom and first_given_name(r["Prénom de l'élu"]) == prenom
             and norm_name(r.get("Libellé du département")) == dep] if dep else []
    if len(cands) == 1:
        r = cands[0]
        return (rne_key(r["Nom de l'élu"], r["Prénom de l'élu"], iso(parse_date(r["Date de naissance"]))),
                "nom+prenom+departement(date_divergente)")
    return None, "aucune"


# ---------------------------------------------------------------------------
PERSONNE_COLS = (
    "id_personne", "id_an", "id_senat", "id_pe", "id_rne", "civilite", "nom", "prenom", "nom_normalise",
    "date_naissance", "ville_naissance", "departement_naissance", "date_deces", "profession", "categorie_socio_pro",
    "en_exercice", "statut_exercice", "institutions", "fonction_actuelle", "chambre", "departement", "circonscription",
    "groupe_politique", "groupe_politique_abrege", "date_debut_mandat_courant", "url_fiche_officielle",
    "urls_officielles_json", "url_hatvp", "rne_rapproche", "source", "source_url", "date_maj",
)
INST_LIB = {"AN": "Assemblée nationale", "SENAT": "Sénat", "PE": "Parlement européen", "GOUV": "Gouvernement"}


def fusionner(an: List[dict], senat: List[dict], pe: List[dict]) -> List[dict]:
    """Fusion des identités AN → Sénat → PE (nom + prénom + date de naissance, repli sur nom compatible)."""
    idx = Index()
    personnes = []
    for p in an:
        p = dict(p, id_personne=f"AN:{p['id_an']}", _urls={"AN": p["_fiche"]} if "AN" in p["_institutions"] else {},
                 _sources=[p["_source_url"]])
        if p["_gouv"]:
            p["_institutions"] = p["_institutions"] | {"GOUV"}
            if p["_gouv_courant"]:
                p["_courant"] = p["_courant"] | {"GOUV"}
        if p.get("url_hatvp"):
            p["_urls"]["HATVP"] = p["url_hatvp"]
        idx.add(p)
        personnes.append(p)
    for src, key, prefix, inst in ((senat, "id_senat", "SEN", "SENAT"), (pe, "id_pe", "PE", "PE")):
        for q in src:
            p = idx.find(q["nom"], q["prenom"], q["date_naissance"])
            if p is None:
                p = dict(q, id_personne=f"{prefix}:{q[key]}", _urls={}, _sources=[], _institutions=set(), _courant=set(),
                         _gouv_courant=None, _suppleants=[])
                idx.add(p)
                personnes.append(p)
            p[key] = q[key]
            p["_institutions"] = p["_institutions"] | {inst}
            p["_courant"] = p["_courant"] | q["_courant"]
            p["_urls"][inst] = q["_fiche"]
            p["_sources"].append(q["_source_url"])
            for f in ("date_naissance", "date_deces", "profession", "categorie_socio_pro", "departement", "civilite"):
                if not p.get(f) and q.get(f):
                    p[f] = q[f]
            if inst == "SENAT" and not p.get("groupe_politique"):
                p["groupe_politique"] = p["groupe_politique_abrege"] = q.get("groupe_politique_senat")
            if inst == "PE":
                p["_pe_mandats"] = q["_pe_mandats"]
    return personnes


def fonction_actuelle(p: dict) -> str:
    fem = (p.get("civilite") or "").startswith("Mme")
    c = p["_courant"]
    if "AN" in c:
        return "Députée" if fem else "Député"
    if "SENAT" in c:
        return "Sénatrice" if fem else "Sénateur"
    if "PE" in c:
        return "Députée européenne" if fem else "Député européen"
    if "GOUV" in c:
        q = ((p.get("_gouv_courant") or {}).get("infosQualite") or {}).get("libQualite")
        return f"Membre du Gouvernement ({q})" if q else "Membre du Gouvernement"
    anciens = [INST_LIB[i] for i in ("AN", "SENAT", "PE", "GOUV") if i in p["_institutions"]]
    return ("Ancienne élue — " if fem else "Ancien élu — ") + ", ".join(anciens)


def run(limit: Optional[int], refresh: bool, keep_db: bool, only: Optional[List[str]] = None) -> dict:
    personnes = fusionner(load_an(refresh), load_senat(refresh), load_pe(refresh))
    personnes.sort(key=lambda p: (0 if p["_courant"] else 1, p["id_personne"]))
    if only:
        wanted = {norm_name(x) for x in only}
        personnes = [p for p in personnes if norm_name(p["nom"]) in wanted or norm_name(f"{p['prenom']} {p['nom']}") in wanted]
    if limit:
        personnes = personnes[:limit]
    log.info("personnes fusionnées : %d", len(personnes))

    resources = rne_resources_meta(refresh)
    if "elus-depute-dep" not in resources:
        raise RuntimeError("Ressource RNE 'elus-depute-dep' introuvable sur data.gouv.fr")
    rne_dep_url = resources["elus-depute-dep"]["url"]
    rne_date = resources["elus-depute-dep"]["last_modified"]
    snapshot = date.today().isoformat()
    rne_rows = read_rne_csv(rne_dep_url, refresh)
    by_key, by_dob = build_rne_index(rne_rows)

    conn = database.init_db(reset=not keep_db)
    now = utc_now_iso()
    for cid, url in (("AN_AMO30", SOURCES["AN_AMO30"]), ("AN_AMO10", SOURCES["AN_AMO10"]),
                     ("SENAT_ODSEN_GENERAL", SENAT_BASE + "ODSEN_GENERAL.csv"), ("PE_API_MEPS", EP_API),
                     ("RNE_DEPUTES", rne_dep_url)):
        database.audit(conn, "etl_source", cible_type="dataset", cible_id=cid, source_url=url, details={"etape": "01"})

    stats = {"personnes": 0, "en_exercice": 0, "rne_rapproches_deputes": 0}
    for p in personnes:
        deputé_courant = "AN" in p["_courant"]
        if deputé_courant:
            k, methode = match_rne(p, by_key, by_dob, rne_rows)
            stats["rne_rapproches_deputes"] += bool(k)
        else:  # clé standard ; le rapprochement effectif est constaté à l'étape 02
            k, methode = rne_key(p["nom"], p["prenom"], p["date_naissance"]) if p.get("date_naissance") else None, "cle_standard"
        prim = next((i for i in ("AN", "SENAT", "PE") if i in p["_courant"] and i in p["_urls"]), None) \
            or next((i for i in ("AN", "SENAT", "PE", "HATVP") if i in p["_urls"]), None)
        url = p["_urls"].get(prim) if prim else p.get("_fiche")
        rec = dict(p)
        rec.update({
            "id_rne": k, "rne_rapproche": 1 if (k and deputé_courant) else 0, "date_maj": now,
            "nom_normalise": norm_name(p["nom"]), "en_exercice": 1 if p["_courant"] else 0,
            "statut_exercice": "En exercice" if p["_courant"] else "Ancien mandat",
            "institutions": ",".join(i for i in ("AN", "SENAT", "PE", "GOUV") if i in p["_institutions"]),
            "fonction_actuelle": fonction_actuelle(p),
            "chambre": next((i for i in ("AN", "SENAT", "PE", "GOUV") if i in p["_courant"]), None),
            "url_fiche_officielle": url or SOURCES["AN_AMO30"],
            "urls_officielles_json": json.dumps(p["_urls"], ensure_ascii=False),
            "source": "+".join(i for i in ("AN", "SENAT", "PE") if i in p["_institutions"] or (i == "AN" and p.get("id_an"))),
            "source_url": p["_sources"][0] if p["_sources"] else SOURCES["AN_AMO30"],
        })
        code = {SOURCES["AN_AMO30"]: "AN_AMO30", SENAT_BASE + "ODSEN_GENERAL.csv": "SENAT_ODSEN_GENERAL"}.get(rec["source_url"])
        if code:
            database.register_source(conn, code, rec["source_url"])
            rec["source"], rec["source_url"] = code, None
        conn.execute(
            f"INSERT OR REPLACE INTO personnes ({','.join(PERSONNE_COLS)}) VALUES ({','.join('?' * len(PERSONNE_COLS))})",
            tuple(rec.get(c) for c in PERSONNE_COLS))
        insts = ", ".join(INST_LIB[i] for i in ("AN", "SENAT", "PE", "GOUV") if i in p["_institutions"])
        database.set_statut(conn, p["id_personne"], "an_fiche", "DISPONIBLE", date_donnee=snapshot, url_source=rec["url_fiche_officielle"],
                            message=f"Fiche officielle ({insts}) — jeux Open Data extraits le {database.date_fr(snapshot)}.")
        if deputé_courant:
            if k:
                database.set_statut(conn, p["id_personne"], "rne", "DISPONIBLE", date_donnee=rne_date, url_source=SOURCES["RNE_DATASET_PAGE"],
                                    message=f"Identité rapprochée du Répertoire national des élus (mise à jour du {database.date_fr(rne_date)}, méthode : {methode}).")
            else:
                database.set_statut(conn, p["id_personne"], "rne", "NON_PUBLIEE_OU_EN_COURS", date_donnee=rne_date,
                                    url_source=SOURCES["RNE_DATASET_PAGE"],
                                    message=f"Élu(e) non retrouvé(e) dans le fichier des députés du Répertoire national des élus mis à jour le "
                                            f"{database.date_fr(rne_date)} : mise à jour du RNE possiblement en cours. Les mandats locaux ne "
                                            f"peuvent pas être recensés pour cette personne.")
        for s_ in p.get("_suppleants") or []:
            database.audit(conn, "suppleant", id_personne=p["id_personne"], cible_type="acteur_an", cible_id=s_,
                           source_url=AN_FICHE_URL.format(uid=s_))
        stats["personnes"] += 1
        stats["en_exercice"] += bool(p["_courant"])
    conn.commit()
    conn.close()
    par_inst = {i: sum(1 for p in personnes if i in p["_institutions"]) for i in ("AN", "SENAT", "PE", "GOUV")}
    log.info("personnes insérées : %s ; par institution : %s", stats, par_inst)
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=None, help="ne traiter que les N premières personnes (en exercice d'abord)")
    ap.add_argument("--only", default=None, help="liste de noms séparés par des virgules (tests)")
    ap.add_argument("--refresh", action="store_true", help="ignorer le cache et retélécharger")
    ap.add_argument("--keep-db", action="store_true", help="ne pas réinitialiser la base")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    setup_logging(args.verbose)
    run(args.limit, args.refresh, args.keep_db, args.only.split(",") if args.only else None)


if __name__ == "__main__":
    main()
