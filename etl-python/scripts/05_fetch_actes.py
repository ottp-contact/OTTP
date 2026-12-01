"""Étape 05 — Actes officiels : décisions du Conseil constitutionnel.

Source : fonds CONSTIT de la DILA (https://echanges.dila.gouv.fr/OPENDATA/CONSTIT/), archive globale
+ archives incrémentales postérieures. Lien public de chaque décision : Légifrance (fonds CONS).

Rattachement prudent (aucune décision n'est attribuée sur la seule base d'une circonscription) :
  * nature AN (contentieux des élections législatives) : le député doit être NOMMÉ dans la décision ET la
    circonscription doit être l'une des siennes, décision rendue pendant ou peu après son mandat ;
  * natures I (incompatibilités) et D (déchéances) : le député doit être nommé, décision rendue pendant un
    mandat parlementaire (ou dans l'année qui suit) ;
  * nature SEN (contentieux sénatorial) : idem, si la personne a été sénateur.
La relation stockée est « mentionne_nominativement » : être nommé (requérant, élu dont l'élection est
contestée, candidat…) n'implique pas que la décision soit défavorable à la personne.

Les sanctions disciplinaires internes de l'Assemblée ne disposent pas d'un jeu Open Data structuré :
elles ne sont pas recensées et le message de transparence l'indique explicitement.

Usage :
    python scripts/05_fetch_actes.py [--limit N] [--refresh]
"""
from __future__ import annotations

import argparse
import re
import tarfile
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from lxml import etree

import database
from common import CACHE_DIR, fetch, log, norm_name, parse_date, session, setup_logging, strip_accents

DILA_CONSTIT = "https://echanges.dila.gouv.fr/OPENDATA/CONSTIT/"
LEGIFRANCE_CONS = "https://www.legifrance.gouv.fr/cons/id/{id}"
NATURES = {"AN": "contentieux_electoral_legislatif", "SEN": "contentieux_electoral_senatorial",
           "I": "incompatibilite_parlementaire", "D": "decheance_parlementaire"}
PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)


# ---------------------------------------------------------------------------
# Téléchargement / extraction sûre
# ---------------------------------------------------------------------------
def list_archives(refresh: bool) -> List[str]:
    html = session().get(DILA_CONSTIT, timeout=60).text
    names = sorted(set(re.findall(r'href="((?:Freemium_constit_global|CONSTIT)_[0-9-]+\.tar\.gz)"', html)))
    globals_ = [n for n in names if n.startswith("Freemium")]
    if not globals_:
        raise RuntimeError("Archive globale CONSTIT introuvable")
    g = globals_[-1]
    gdate = re.search(r"(\d{8})", g).group(1)
    incr = [n for n in names if n.startswith("CONSTIT_") and re.search(r"(\d{8})", n).group(1) > gdate]
    return [g] + incr


def safe_extract(tgz: Path, dest: Path) -> None:
    stamp = dest / ".extracted"
    if stamp.exists() and stamp.stat().st_mtime >= tgz.stat().st_mtime:
        return
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    with tarfile.open(tgz, "r:gz") as tf:
        members = []
        for m in tf.getmembers():
            target = (dest / m.name).resolve()
            if not str(target).startswith(str(root)) or m.issym() or m.islnk() or m.isdev():
                raise RuntimeError(f"Membre d'archive refusé : {m.name}")
            if m.isfile() and m.name.endswith(".xml"):
                members.append(m)
        tf.extractall(dest, members=members)
    stamp.touch()


# ---------------------------------------------------------------------------
# Lecture des décisions
# ---------------------------------------------------------------------------
def read_decision(path: Path) -> Optional[dict]:
    t = etree.parse(str(path), PARSER)
    nat = t.findtext(".//META_COMMUN/NATURE")
    if nat not in NATURES:
        return None
    contenu = " ".join(t.xpath("//CONTENU//text()"))
    return {
        "id": t.findtext(".//META_COMMUN/ID"), "nature": nat, "numero": t.findtext(".//NUMERO"),
        "date": t.findtext(".//DATE_DEC"), "solution": t.findtext(".//SOLUTION"),
        "titre": re.sub(r"\s+", " ", t.findtext(".//TITRE") or "").strip(),
        "ecli": t.findtext(".//ECLI"), "texte": contenu,
    }


def iter_decisions(dirs: Iterable[Path]) -> Dict[str, dict]:
    """{ID: décision} — les archives incrémentales remplacent la version globale."""
    out = {}
    for d in dirs:
        for f in d.rglob("*.xml"):
            try:
                dec = read_decision(f)
            except etree.XMLSyntaxError:
                continue
            if dec and dec["id"]:
                out[dec["id"]] = dec
    return out


# ---------------------------------------------------------------------------
# Rattachement (fonctions pures, testées)
# ---------------------------------------------------------------------------
def norm_text(s: str) -> str:
    return f" {norm_name(s)} "


def nomme(prenom: str, nom: str, texte_norm: str) -> bool:
    """Vrai si « Prénom NOM » (ou « NOM Prénom ») figure dans le texte normalisé."""
    nom_n = norm_name(re.sub(r"\(.*?\)", "", nom))
    pre_n = norm_name(prenom)
    if not nom_n or not pre_n:
        return False
    return f" {pre_n} {nom_n} " in texte_norm or f" {nom_n} {pre_n} " in texte_norm


CIRC_RE = re.compile(r"A\.?\s*N\.?\s*,\s*(.+?)\s*[,(]\s*(\d+)\s*(?:e|er|re|ère|ème)\b", re.I)


def circonscription_titre(titre: str) -> Optional[tuple]:
    m = CIRC_RE.search(strip_accents(titre or ""))
    if not m:
        return None
    return norm_name(m.group(1)), int(m.group(2))


def circonscription_mandat(territoire_libelle: Optional[str]) -> Optional[tuple]:
    """'Gironde (4e circ.)' -> ('GIRONDE', 4)."""
    m = re.match(r"(.+?)\s*\((\d+)", territoire_libelle or "")
    return (norm_name(m.group(1)), int(m.group(2))) if m else None


def rattacher(dec: dict, personne: dict, mandats: List[dict], today: date) -> Optional[str]:
    """Renvoie la relation si la décision doit être rattachée à la personne, sinon None."""
    texte = norm_text(dec["titre"] + " " + dec["texte"])
    if not nomme(personne["prenom"], personne["nom"], texte):
        return None
    d = parse_date(dec["date"])
    if not d:
        return None
    nationaux = [m for m in mandats if m["type_mandat"] in ("DEPUTE", "SENATEUR")]

    def pendant(m, avant=60, apres=365):
        deb = parse_date(m["date_debut"]) - timedelta(days=avant)
        fin = (parse_date(m["date_fin"]) or today) + timedelta(days=apres)
        return deb <= d <= fin

    if dec["nature"] == "AN":
        circ = circonscription_titre(dec["titre"])
        for m in nationaux:
            if m["type_mandat"] == "DEPUTE" and pendant(m) and circ and circonscription_mandat(m["territoire_libelle"]) == circ:
                return "mentionne_nominativement_contentieux_de_sa_circonscription"
        return None
    if dec["nature"] == "SEN":
        if any(m["type_mandat"] == "SENATEUR" and pendant(m) for m in nationaux):
            return "mentionne_nominativement_contentieux_senatorial"
        return None
    if any(pendant(m, avant=0) for m in nationaux):
        return "mentionne_nominativement_" + NATURES[dec["nature"]]
    return None


# ---------------------------------------------------------------------------
def run(limit: Optional[int], refresh: bool) -> dict:
    today = date.today()
    archives = list_archives(refresh)
    dirs = []
    for name in archives:
        tgz = fetch(DILA_CONSTIT + name, refresh=refresh, ttl_hours=24 * 7, timeout=600)
        dest = CACHE_DIR / "constit" / name.replace(".tar.gz", "")
        safe_extract(tgz, dest)
        dirs.append(dest)
    date_fonds = re.search(r"(\d{4})(\d{2})(\d{2})", archives[-1]).groups()
    date_donnee = "-".join(date_fonds)
    decisions = iter_decisions(dirs)
    log.info("CONSTIT : %d décisions retenues (natures %s), archives : %s", len(decisions), ",".join(NATURES), archives)

    conn = database.connect()
    personnes = conn.execute("SELECT id_personne, nom, prenom FROM personnes ORDER BY en_exercice DESC, id_personne").fetchall()
    if limit:
        personnes = personnes[:limit]
    conn.executemany("DELETE FROM actes_officiels WHERE id_personne = ?", [(p["id_personne"],) for p in personnes])
    database.audit(conn, "etl_source", cible_type="dataset", cible_id="DILA_CONSTIT", source_url=DILA_CONSTIT,
                   details={"etape": "05", "archives": archives, "decisions_retenues": len(decisions)})

    # pré-filtre : index inversé des mots présents dans chaque décision
    textes = {i: norm_text(d["titre"] + " " + d["texte"]) for i, d in decisions.items()}
    index_mots: Dict[str, set] = defaultdict(set)
    for i, t in textes.items():
        for w in set(t.split()):
            if len(w) > 2:
                index_mots[w].add(i)
    stats = defaultdict(int)
    for p in personnes:
        mandats = [dict(r) for r in conn.execute(
            "SELECT type_mandat, date_debut, date_fin, territoire_libelle FROM carriere_mandats WHERE id_personne = ?",
            (p["id_personne"],))]
        nom_n = norm_name(re.sub(r"\(.*?\)", "", p["nom"]))
        mots = [w for w in (nom_n + " " + norm_name(p["prenom"])).split() if len(w) > 2]
        cands = set.intersection(*(index_mots.get(w, set()) for w in mots)) if mots else set()
        found = []
        for i in cands:
            t = textes[i]
            if f" {nom_n} " not in t:
                continue
            dec = decisions[i]
            rel = rattacher(dec, dict(p), mandats, today)
            if rel:
                found.append((dec, rel))
        for dec, rel in found:
            url = LEGIFRANCE_CONS.format(id=dec["id"])
            conn.execute(
                """INSERT OR REPLACE INTO actes_officiels (id_acte, id_personne, juridiction, nature, numero, type_acte,
                       relation, date_acte, titre, solution, ecli, url_officielle, source_url)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (dec["id"], p["id_personne"], "Conseil constitutionnel", dec["nature"], dec["numero"],
                 NATURES[dec["nature"]], rel, dec["date"], dec["titre"], dec["solution"], dec["ecli"], url, DILA_CONSTIT))
        perimetre = ("contentieux des élections législatives de ses circonscriptions, incompatibilités, déchéances"
                     " et contentieux sénatorial")
        limite = ("Les sanctions disciplinaires internes de l'Assemblée nationale ne font pas l'objet d'un jeu Open Data "
                  "structuré et ne sont pas recensées.")
        if found:
            database.set_statut(
                conn, p["id_personne"], "actes_officiels", "DISPONIBLE", date_donnee=date_donnee,
                url_source=LEGIFRANCE_CONS.format(id=found[0][0]["id"]),
                message=f"{len(found)} décision(s) du Conseil constitutionnel ({perimetre}) mentionnent nominativement "
                        f"l'élu(e) (fonds CONSTIT de la DILA au {database.date_fr(date_donnee)}). Être nommé dans une "
                        f"décision n'implique pas qu'elle lui soit défavorable : consulter la solution. {limite}",
                details={"decisions": [{"numero": d["numero"], "date": d["date"], "solution": d["solution"]} for d, _ in found]})
            stats["DISPONIBLE"] += 1
        else:
            database.set_statut(
                conn, p["id_personne"], "actes_officiels", "AUCUN_ACTE_RECENSE", date_donnee=date_donnee,
                url_source=DILA_CONSTIT,
                message=f"Aucune décision du Conseil constitutionnel ({perimetre}) mentionnant nominativement l'élu(e) "
                        f"dans le fonds CONSTIT de la DILA au {database.date_fr(date_donnee)}. {limite}")
            stats["AUCUN_ACTE_RECENSE"] += 1
        stats["actes"] += len(found)
    conn.commit()
    conn.close()
    log.info("actes officiels : %s", dict(stats))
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
