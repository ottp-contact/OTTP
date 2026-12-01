"""Étape 04 — Participation aux scrutins publics et moyens officiels des députés.

Participation (Vue A, faits) :
  Source : archive Open Data des scrutins de la XVIIe législature (data.assemblee-nationale.fr).
  Pour chaque député, sur ses périodes effectives de mandat dans la législature :
    scrutins tenus, participations (pour, contre, abstention, non-votant), votes par délégation,
    taux_participation_scrutins = participations / scrutins tenus.
  Si moins de 10 scrutins publics depuis l'entrée en fonction : taux = NULL, statut DONNEES_INSUFFISANTES.
  Les « mises au point » (corrections a posteriori) ne modifient pas le décompte officiel et ne sont pas prises en compte.

Moyens (barèmes officiels AN, fiche de synthèse n° 7) :
  indemnité brute et nette, dotation de fonctionnement parlementaire (DFP), crédit collaborateurs.

Usage :
    python scripts/04_calc_moyens.py [--limit N] [--refresh]
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Iterable, List, Optional, Set, Tuple

import database
from common import CONFIG_DIR, as_list, fetch_zip_dir, load_config, load_json_file, log, parse_date, setup_logging, source_date

SCRUTINS_URL = ("https://data.assemblee-nationale.fr/static/openData/repository/17/loi/scrutins/Scrutins.json.zip")
SCRUTINS_PAGE = "https://data.assemblee-nationale.fr/travaux-parlementaires/votes"
LEGISLATURE = "17"
SEUIL_SCRUTINS = 10
POSITIONS = {"pours": "pour", "contres": "contre", "abstentions": "abstention", "nonVotants": "non_votant"}


@dataclass
class Scrutin:
    uid: str
    date: date
    type_vote: str
    votes: Dict[str, Tuple[str, bool]] = field(default_factory=dict)  # acteurRef -> (position, par_delegation)


def parse_scrutin(d: dict) -> Optional[Scrutin]:
    s = d.get("scrutin", d)
    dt = parse_date(s.get("dateScrutin"))
    if not dt:
        return None
    sc = Scrutin(uid=s["uid"], date=dt, type_vote=(s.get("typeVote") or {}).get("codeTypeVote") or "")
    groupes = as_list((((s.get("ventilationVotes") or {}).get("organe") or {}).get("groupes") or {}).get("groupe"))
    for g in groupes:
        nomi = ((g.get("vote") or {}).get("decompteNominatif")) or {}
        for key, pos in POSITIONS.items():
            bloc = nomi.get(key) or {}
            for v in as_list(bloc.get("votant") if isinstance(bloc, dict) else None):
                ref = v.get("acteurRef")
                if ref:
                    sc.votes[ref] = (pos, str(v.get("parDelegation")).lower() == "true")
    return sc


def load_scrutins(root) -> List[Scrutin]:
    out = []
    for f in (root / "json").glob("*.json"):
        sc = parse_scrutin(load_json_file(f))
        if sc:
            out.append(sc)
    out.sort(key=lambda s: (s.date, s.uid))
    return out


def in_periods(d: date, periods: Iterable[Tuple[date, date]]) -> bool:
    return any(a <= d <= b for a, b in periods)


def participation(id_an: str, periods: List[Tuple[date, date]], scrutins: List[Scrutin]) -> dict:
    """Calcul pur, testé unitairement."""
    tenus = [s for s in scrutins if in_periods(s.date, periods)]
    c = defaultdict(int)
    for s in tenus:
        v = s.votes.get(id_an)
        if v is None:
            continue
        pos, deleg = v
        c[pos] += 1
        c["participations"] += 1
        c["par_delegation"] += int(deleg)
        if s.type_vote == "SPS":
            c["participations_solennels"] += 1
    n = len(tenus)
    res = {
        "scrutins_tenus": n,
        "scrutins_solennels_tenus": sum(1 for s in tenus if s.type_vote == "SPS"),
        "participations": c["participations"],
        "pour": c["pour"], "contre": c["contre"], "abstention": c["abstention"], "non_votant": c["non_votant"],
        "par_delegation": c["par_delegation"],
        "participations_solennels": c["participations_solennels"],
    }
    exprimes = c["pour"] + c["contre"] + c["abstention"]
    res["votes_exprimes"] = exprimes
    if n < SEUIL_SCRUTINS:
        res["taux_participation_scrutins"] = None
        res["taux_vote_exprime"] = None
        res["statut"] = "DONNEES_INSUFFISANTES"
    else:
        res["taux_participation_scrutins"] = round(100.0 * c["participations"] / n, 2)
        res["taux_vote_exprime"] = round(100.0 * exprimes / n, 2)
        res["statut"] = "DISPONIBLE"
    # Non-votant de droit (présidence de séance) : la « participation » reflète la fonction, pas un vote.
    res["majoritairement_non_votant"] = bool(c["participations"]) and c["non_votant"] > c["participations"] / 2
    return res


def est_hors_metropole(departement: Optional[str], circonscription: Optional[str]) -> bool:
    dep = (departement or "").lower()
    code = (circonscription or "").split("-")[0]
    return "hors de france" in dep or code.startswith(("97", "98", "99", "ZZ"))


def _periode(periodes: List[dict], d: date, key: str = "date_debut") -> Optional[dict]:
    best = None
    for p in periodes:
        dd = parse_date(p.get(key))
        if dd and dd <= d and (best is None or dd > parse_date(best[key])):
            best = p
    return best


def run(limit: Optional[int], refresh: bool) -> dict:
    today = date.today()
    baremes = load_config("baremes.json")
    root = fetch_zip_dir(SCRUTINS_URL, refresh=refresh)
    date_donnee = source_date(SCRUTINS_URL) or today.isoformat()
    scrutins = load_scrutins(root)
    log.info("%d scrutins publics chargés (%s → %s)", len(scrutins), scrutins[0].date if scrutins else "-",
             scrutins[-1].date if scrutins else "-")

    conn = database.connect()
    personnes = conn.execute("SELECT id_personne, id_an, departement, circonscription, en_exercice, chambre "
                             "FROM personnes ORDER BY en_exercice DESC, id_personne").fetchall()
    if limit:
        personnes = personnes[:limit]
    ids = [p["id_personne"] for p in personnes]
    conn.executemany("DELETE FROM moyens_et_assiduite WHERE id_personne = ?", [(i,) for i in ids])
    database.audit(conn, "etl_source", cible_type="dataset", cible_id="AN_SCRUTINS_L17", source_url=SCRUTINS_URL,
                   details={"etape": "04", "scrutins": len(scrutins), "date_donnee": date_donnee})

    database.register_source(conn, "AN_SCRUTINS_L17", SCRUTINS_URL, "Scrutins publics de la XVIIe législature (AN)")
    database.register_source(conn, "AN_FICHE_7", baremes["references_legales"]["FICHE_AN_7"]["url"], "Fiche de synthèse AN n° 7")

    def put(pid, categorie, indicateur, valeur, unite, statut, source, url, *, debut=None, fin=None, note=None, estim=0):
        url = None  # sourcé par registre_sources[source]
        conn.execute(
            """INSERT OR REPLACE INTO moyens_et_assiduite (id_personne, periode_debut, periode_fin, categorie, indicateur,
                   valeur, unite, statut, note, est_estimation, source, source_url) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (pid, debut, fin, categorie, indicateur, valeur, unite, statut, note, estim, source, url))

    # barèmes officiels en vigueur à la date du snapshot
    parl = _periode(baremes["parlementaires"]["indemnite_parlementaire"]["periodes"], today)
    moy = baremes["parlementaires"]["moyens"]
    dfp = _periode(moy["dotation_fonctionnement_parlementaire"], today)
    collab = _periode(moy["credit_collaborateurs"], today)

    stats = defaultdict(int)
    for p in personnes:
        pid = p["id_personne"]
        rows = conn.execute("SELECT date_debut, date_fin FROM carriere_mandats WHERE id_personne = ? AND type_mandat = 'DEPUTE' "
                            "AND legislature = ? ORDER BY date_debut", (pid, LEGISLATURE)).fetchall()
        periods = [(parse_date(r["date_debut"]), min(parse_date(r["date_fin"]) or today, today)) for r in rows]
        if not periods or not p["id_an"]:
            database.set_statut(conn, pid, "an_scrutins", "NON_APPLICABLE", date_donnee=date_donnee, url_source=SCRUTINS_PAGE,
                                message="Pas de mandat de député dans la XVIIe législature : les scrutins publics de "
                                        "l'Assemblée nationale (Open Data depuis 2024) ne s'appliquent pas.")
            stats["NON_APPLICABLE"] += 1
            continue
        res = participation(p["id_an"], periods, scrutins)
        debut, fin = periods[0][0].isoformat(), periods[-1][1].isoformat()
        for ind in ("scrutins_tenus", "scrutins_solennels_tenus", "participations", "pour", "contre", "abstention",
                    "non_votant", "par_delegation", "participations_solennels", "votes_exprimes"):
            put(pid, "assiduite", ind, res[ind], "scrutins", "DISPONIBLE", "AN_SCRUTINS_L17", SCRUTINS_URL, debut=debut, fin=fin)
        put(pid, "assiduite", "taux_participation_scrutins", res["taux_participation_scrutins"], "%", res["statut"],
            "AN_SCRUTINS_L17", SCRUTINS_URL, debut=debut, fin=fin,
            note="Participation aux scrutins publics (pour, contre, abstention, non-votant), délégations incluses. "
                 "N'inclut ni le travail en commission ni l'activité en circonscription.")
        put(pid, "assiduite", "taux_vote_exprime", res["taux_vote_exprime"], "%", res["statut"], "AN_SCRUTINS_L17",
            SCRUTINS_URL, debut=debut, fin=fin, note="Votes pour, contre ou abstention / scrutins tenus (hors non-votants).")
        if res["statut"] == "DISPONIBLE":
            msg = (f"{res['participations']} participation(s) sur {res['scrutins_tenus']} scrutins publics tenus depuis le "
                   f"{database.date_fr(debut)} ({res['taux_participation_scrutins']:.1f} %), dont {res['par_delegation']} "
                   f"par délégation. Données de l'Assemblée nationale au {database.date_fr(date_donnee)}. Ce taux ne mesure "
                   f"pas le travail en commission ni l'activité en circonscription.")
            if res["majoritairement_non_votant"]:
                msg += (f" Attention : {res['non_votant']} de ces participations sont des « non-votant », position "
                        f"habituelle de la présidence de séance ; votes exprimés : {res['votes_exprimes']} "
                        f"({res['taux_vote_exprime']:.1f} %).")
        else:
            msg = (f"Taux de participation non calculable : moins de {SEUIL_SCRUTINS} scrutins publics depuis la prise de "
                   f"mandat ({res['scrutins_tenus']} scrutin(s) depuis le {database.date_fr(debut)}).")
        database.set_statut(conn, pid, "an_scrutins", res["statut"], date_donnee=date_donnee, url_source=SCRUTINS_PAGE,
                            message=msg, details={k: res[k] for k in ("scrutins_tenus", "participations", "par_delegation")})
        stats[res["statut"]] += 1

        continue  # moyens AN : barèmes identiques pour tous les députés, calculés par l'application depuis baremes.json
        # ---- moyens (barèmes officiels identiques pour tous les députés) ----
        ref_url = parl.get("source_url") or baremes["references_legales"]["FICHE_AN_7"]["url"]
        an = str(today.year)
        put(pid, "moyens", "indemnite_brute_mensuelle", parl["total_brut"], "EUR", "DISPONIBLE", "AN_FICHE_7", ref_url, debut=parl["date_debut"])
        put(pid, "moyens", "indemnite_nette_mensuelle", parl.get("net_mensuel"), "EUR",
            "DISPONIBLE" if parl.get("net_mensuel") is not None else "NON_DISPONIBLE", "AN_FICHE_7", ref_url, debut=parl["date_debut"])
        put(pid, "moyens", "indemnite_brute_annuelle", round(parl["total_brut"] * 12, 2), "EUR", "DISPONIBLE", "AN_FICHE_7", ref_url,
            debut=f"{an}-01-01", fin=f"{an}-12-31", note="12 × barème mensuel, pour une année complète de mandat.")
        if parl.get("net_mensuel") is not None:
            put(pid, "moyens", "indemnite_nette_annuelle", round(parl["net_mensuel"] * 12, 2), "EUR", "DISPONIBLE", "AN_FICHE_7",
                ref_url, debut=f"{an}-01-01", fin=f"{an}-12-31", note="12 × montant net mensuel publié, année complète.")
        if dfp and not est_hors_metropole(p["departement"], p["circonscription"]):
            put(pid, "moyens", "dfp_mensuelle", dfp["montant_mensuel"], "EUR", "DISPONIBLE", "AN_FICHE_7", dfp["source_url"],
                debut=dfp["date_debut"], note=dfp.get("note"))
            put(pid, "moyens", "dfp_annuelle", round(dfp["montant_mensuel"] * 12, 2), "EUR", "DISPONIBLE", "AN_FICHE_7",
                dfp["source_url"], debut=f"{an}-01-01", fin=f"{an}-12-31")
        else:
            put(pid, "moyens", "dfp_mensuelle", None, "EUR", "NON_DISPONIBLE", "AN_FICHE_7", ref_url,
                note="Montant publié uniquement pour les députés élus en métropole ; montant outre-mer / Français de "
                     "l'étranger non publié dans la fiche officielle." if dfp else
                     "Avant 2026 (AFM) : montant non recoupé sur source officielle.")
        if collab:
            put(pid, "moyens", "credit_collaborateurs_mensuel", collab["montant_mensuel"], "EUR", "DISPONIBLE", "AN_FICHE_7",
                collab["source_url"], debut=collab["date_debut"], note="Enveloppe maximale ; non versée au député.")
            put(pid, "moyens", "credit_collaborateurs_annuel", round(collab["montant_mensuel"] * 12, 2), "EUR", "DISPONIBLE",
                "AN_FICHE_7", collab["source_url"], debut=f"{an}-01-01", fin=f"{an}-12-31")
    conn.commit()
    conn.close()
    log.info("assiduité / moyens : %s", dict(stats))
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
