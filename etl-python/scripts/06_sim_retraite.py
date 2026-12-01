"""Étape 06 — Simulateur pédagogique de retraite multi-régimes (VUE B uniquement).

Estime, pour chaque député, les droits À DATE (mandats accomplis jusqu'au snapshot) dans les régimes visibles
en Open Data :
  * Caisse de pensions des députés (AN) — règlement de la caisse, art. 21 (valeur de l'annuité, plafond) ;
  * Caisse des retraites des anciens sénateurs — approximation (règles analogues, −20 %, plafond) ;
  * Cumul AN + Sénat plafonné (règlement AN, art. 51 : « écrêtement poly-pension ») ;
  * Parlement européen — statut des députés, art. 14 : 3,5 % / an, plafond 70 %, 63 ans ;
  * IRCANTEC — mandats locaux indemnisés et fonctions gouvernementales (tranches A/B, points).

Âge d'ouverture : table du code de la sécurité sociale modifiée par la LFSS 2026 (64 ans pour les générations
1969 et suivantes) ; 63 ans pour le Parlement européen.

LIMITES (affichées avec chaque résultat) : aucune visibilité sur les trimestres, cotisations et pensions issus
d'une carrière privée ou publique hors mandats ; règles antérieures à 2018 (base plus large, régime complémentaire
facultatif) non reconstituables ; montants bruts, avant prélèvements sociaux et impôt ; paramètres 2026
appliqués à toute la carrière.

Usage :
    python scripts/06_sim_retraite.py [--limit N]
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

import database
from common import load_config, log, parse_date, setup_logging, utc_now_iso

LIMITES = ("Estimation pédagogique non opposable (Vue B). Droits acquis à date au titre des seuls mandats visibles en "
           "Open Data (historique AN depuis 1997 : les mandats antérieurs ne sont pas comptés) ; aucune visibilité sur les trimestres et cotisations d'une carrière privée ou publique hors "
           "mandats, ni sur les rachats, bonifications familiales ou régimes antérieurs à 2018. Montants bruts mensuels, "
           "en euros 2026, avant prélèvements sociaux et impôt.")


# ---------------------------------------------------------------------------
# Fonctions pures (testées)
# ---------------------------------------------------------------------------
def fmt_eur(x: float) -> str:
    return f"{x:,.0f}".replace(",", "\u202f") + " €"


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    y += d.year
    m += 1
    last = [31, 29 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return date(y, m, min(d.day, last))


def age_legal_mois(naissance: date, table: List[dict]) -> int:
    for row in table:
        if row["ne_avant"] is None or naissance < date.fromisoformat(row["ne_avant"]):
            return row["age_mois"]
    return table[-1]["age_mois"]


def annuites(periodes: List[Tuple[date, date]]) -> float:
    """Durée en années ; toute fraction de trimestre compte pour trois mois (règlement AN, art. 21 §3)."""
    jours = sum((b - a).days + 1 for a, b in periodes if b >= a)
    trimestres = math.ceil(jours / (365.25 / 4) - 1e-9) if jours else 0
    return trimestres / 4


def parametres_annuite(table: List[dict], ref: date) -> Tuple[float, float]:
    """(valeur de l'annuité en %, nombre maximum d'annuités) en vigueur à la date de référence."""
    for row in table:
        if row["jusqu_a"] is None or ref <= date.fromisoformat(row["jusqu_a"]):
            return row["valeur_pct"], row["max"]
    return table[-1]["valeur_pct"], table[-1]["max"]


def date_reference_an(naissance: date, ouverture: date) -> date:
    """Art. 21 ter : paramètres à l'âge d'ouverture pour les générations 1949–1968, sinon au 64e anniversaire."""
    if 1949 <= naissance.year <= 1968:
        return ouverture
    return add_months(naissance, 64 * 12)


def pension_assemblee(base: float, n_annuites: float, valeur_pct: float, max_annuites: float, coefficient: float = 1.0) -> float:
    return round(base * min(n_annuites, max_annuites) * valeur_pct / 100 * coefficient, 2)


def ecretement_assemblees(pensions: Dict[str, float], plafond: float) -> Tuple[Dict[str, float], float]:
    """Art. 51 : le total des pensions d'assemblées est plafonné ; réduction au prorata."""
    total = sum(pensions.values())
    if total <= plafond or total <= 0:
        return dict(pensions), 0.0
    ratio = plafond / total
    return {k: round(v * ratio, 2) for k, v in pensions.items()}, round(total - plafond, 2)


def pension_pe(annees: float, salaire: float, taux: float = 3.5, plafond_pct: float = 70) -> float:
    return round(salaire * min(annees * taux, plafond_pct) / 100, 2)


def points_ircantec(montant_annuel: float, pass_annuel: float, p: dict) -> float:
    """Points acquis pour une année d'indemnités (cotisations réelles / taux d'appel / salaire de référence)."""
    ta = min(montant_annuel, pass_annuel)
    tb = max(0.0, montant_annuel - pass_annuel)
    t = p["taux_cotisation_pct"]
    cot = ta * (t["tranche_a"]["agent"] + t["tranche_a"]["employeur"]) / 100 + \
        tb * (t["tranche_b"]["agent"] + t["tranche_b"]["employeur"]) / 100
    return cot / (p["taux_appel_pct"] / 100) / p["salaire_reference_eur"]


# ---------------------------------------------------------------------------
def run(limit: Optional[int]) -> dict:
    today = date.today()
    cfg = load_config("baremes.json")
    R = cfg["retraite"]
    parl = sorted(cfg["parlementaires"]["indemnite_parlementaire"]["periodes"], key=lambda p: p["date_debut"])[-1]
    base_liq = parl["total_brut"]
    pe_sal = sorted(cfg["deputes_europeens"]["periodes"], key=lambda p: p["date_debut"])[-1]["montant_mensuel_brut"]
    irc = R["ircantec"]
    pe_cfg = R["parlement_europeen"]
    pe_debut = date.fromisoformat(pe_cfg["date_debut"])
    now = utc_now_iso()

    conn = database.connect()
    personnes = conn.execute("SELECT id_personne, date_naissance, en_exercice, chambre FROM personnes "
                             "ORDER BY en_exercice DESC, id_personne").fetchall()
    if limit:
        personnes = personnes[:limit]
    conn.executemany("DELETE FROM simulation_retraite WHERE id_personne = ?", [(p["id_personne"],) for p in personnes])

    def put(pid, regime, statut, *, annees=None, ouverture=None, age=None, pension=None, ecr=None, hyp=None,
            ref=None, url=None, limites=None):
        conn.execute(
            """INSERT OR REPLACE INTO simulation_retraite (id_personne, regime, statut, annees_validees,
                   date_ouverture_droits, age_ouverture_mois, pension_brute_mensuelle_estimee, ecretement_mensuel_estime,
                   hypotheses_json, limites, bareme_reference, source_url, generated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (pid, regime, statut, annees, ouverture, age, pension, ecr,
             json.dumps(hyp, ensure_ascii=False, separators=(",", ":")) if hyp else None, limites, ref,
             None,  # URL résolue depuis references_legales[bareme_reference]
             now if regime == "TOTAL" else ""))

    stats = defaultdict(int)
    for p in personnes:
        pid = p["id_personne"]
        naissance = parse_date(p["date_naissance"])
        if not naissance:
            put(pid, "TOTAL", "DONNEES_INSUFFISANTES", limites="Date de naissance non publiée : âge d'ouverture inconnu.")
            database.set_statut(conn, pid, "retraite_estimation", "DONNEES_INSUFFISANTES", date_donnee=today.isoformat(),
                                url_source=R["assemblee_nationale"]["source_url"],
                                message="Estimation de retraite impossible : date de naissance non publiée dans l'Open Data.")
            stats["DONNEES_INSUFFISANTES"] += 1
            continue
        mandats = conn.execute(
            "SELECT type_mandat, niveau, libelle, date_debut, date_fin, en_cours, cumul_periode_estime, indemnite_statut, "
            "duree_jours FROM carriere_mandats WHERE id_personne = ? AND dates_connues = 1", (pid,)).fetchall()
        age_m = age_legal_mois(naissance, R["age_legal_fr"]["table"])
        ouverture = add_months(naissance, age_m)
        atteint = ouverture <= today

        def periodes(t):
            return [(parse_date(m["date_debut"]), min(parse_date(m["date_fin"]) or today, today))
                    for m in mandats if m["type_mandat"] == t]

        def en_cours(t):
            return any(m["type_mandat"] == t and m["en_cours"] for m in mandats)

        # ---- Assemblée nationale & Sénat (caisses d'assemblée) ----
        an_cfg, se_cfg = R["assemblee_nationale"], R["senat"]
        ref_date = date_reference_an(naissance, ouverture)
        valeur, maxi = parametres_annuite(an_cfg["annuites"], ref_date)
        n_an, n_se = annuites(periodes("DEPUTE")), annuites(periodes("SENATEUR"))
        pensions = {}
        if n_an:
            pensions["AN"] = pension_assemblee(base_liq, n_an, valeur, maxi)
        if n_se:
            pensions["SENAT"] = pension_assemblee(base_liq, n_se, valeur, maxi, se_cfg["coefficient_vs_an"])
        plafond = pension_assemblee(base_liq, maxi, valeur, maxi)
        ecretees, ecr = ecretement_assemblees(pensions, plafond)
        suspendu_par = [lib for t, lib in (("DEPUTE", "mandat de député"), ("DEPUTE_EUROPEEN", "mandat européen"),
                                           ("MEMBRE_GOUVERNEMENT", "fonction gouvernementale")) if en_cours(t)]
        art51 = {"plafond_mensuel": plafond, "total_avant": round(sum(pensions.values()), 2), "ecretement": ecr} if len(pensions) > 1 else None
        if n_an:
            avant_2018 = annuites([(a, min(b, date(2017, 12, 31))) for a, b in periodes("DEPUTE") if a <= date(2017, 12, 31)])
            put(pid, "AN", "ESTIMEE", annees=n_an, ouverture=ouverture.isoformat(), age=age_m, pension=ecretees["AN"],
                ecr=round(pensions["AN"] - ecretees["AN"], 2) or None, ref="REGLEMENT_AN_PENSIONS", url=an_cfg["source_url"],
                hyp={"assiette_mensuelle": base_liq, "annuites": n_an, "max_annuites": maxi, "valeur_annuite_pct": valeur,
                     "date_reference_parametres": ref_date.isoformat(), "dont_avant_2018": avant_2018,
                     "art51": art51, "suspendue_art50": suspendu_par if (atteint and suspendu_par) else None})
        if n_se:
            put(pid, "SENAT", "ESTIMEE", annees=n_se, ouverture=ouverture.isoformat(), age=age_m, pension=ecretees["SENAT"],
                ecr=round(pensions["SENAT"] - ecretees["SENAT"], 2) or None, ref="REGLEMENT_SENAT_PENSIONS", url=se_cfg["source_url"],
                hyp={"assiette_mensuelle": base_liq, "annuites": n_se, "max_annuites": maxi, "valeur_annuite_pct": valeur,
                     "coefficient": se_cfg["coefficient_vs_an"],
                     "art51": art51, "suspendue": "mandat de sénateur" if (atteint and en_cours("SENATEUR")) else None},
                limites="Valeurs d'annuité du Sénat non publiées : approximation (barème AN × 0,8 après la réforme de 2023).")
        # ---- Parlement européen ----
        pe_all = periodes("DEPUTE_EUROPEEN")
        if pe_all:
            apres = [(max(a, pe_debut), b) for a, b in pe_all if b >= pe_debut]
            avant = [(a, min(b, pe_debut - timedelta(days=1))) for a, b in pe_all if a < pe_debut]
            mois = sum(((b - a).days + 1) // 30 for a, b in apres)
            annees_pe = round(mois / 12, 2)
            annees_avant = round(sum((b - a).days + 1 for a, b in avant) / 365.25, 2)
            ouv_pe = add_months(naissance, pe_cfg["age_ouverture"] * 12)
            if annees_pe > 0:
                taux = min(annees_pe * pe_cfg["taux_annuite_pct_salaire"], pe_cfg["plafond_pct_salaire"])
                pens = pension_pe(annees_pe, pe_sal)
                put(pid, "PE", "ESTIMEE", annees=annees_pe, ouverture=ouv_pe.isoformat(), age=pe_cfg["age_ouverture"] * 12,
                    pension=pens, ref="STATUT_DEPUTES_PE", url=pe_cfg["source_url"],
                    hyp={"assiette_mensuelle": pe_sal, "annees_depuis_2009": annees_pe, "annees_avant_2009_non_modelisees": annees_avant,
                         "taux_pct": round(taux, 2), "suspendue": "mandat européen" if en_cours("DEPUTE_EUROPEEN") and ouv_pe <= today else None},
                    limites=(f"{annees_avant:g} an(s) de mandat européen avant le 14/07/2009 (régime antérieur au statut commun) "
                             f"non modélisé(s)." if annees_avant else None))
            else:
                put(pid, "PE", "NON_MODELISE", annees=0, hyp={"annees_avant_2009_non_modelisees": annees_avant},
                    limites=f"{annees_avant:g} an(s) de mandat européen uniquement avant le 14/07/2009 : régime de pension antérieur au statut commun, non modélisé.")
        # ---- IRCANTEC (mandats locaux indemnisés, fonctions gouvernementales) ----
        pts, inconnus, detail = 0.0, 0, []
        for m in mandats:
            if m["niveau"] not in ("local", "gouvernement"):
                continue
            if m["indemnite_statut"] != "ESTIMEE" or m["cumul_periode_estime"] is None:
                if m["indemnite_statut"] in ("NON_DISPONIBLE", "PARTIELLE"):
                    inconnus += 1
                continue
            annees_m = max(m["duree_jours"] / 365.25, 1 / 365.25)
            annuel = m["cumul_periode_estime"] / annees_m
            p_m = points_ircantec(annuel, irc["pass_annuel_eur"], irc) * annees_m
            pts += p_m
            detail.append([m["libelle"][:60], round(annees_m, 2), round(annuel), round(p_m, 1)])
        if pts > 0:
            pens = round(pts * irc["valeur_point_eur"] / 12, 2)
            put(pid, "IRCANTEC", "ESTIMEE", ouverture=ouverture.isoformat(), age=age_m, pension=pens, ref="IRCANTEC_PARAMETRES",
                url=irc["source_url"],
                hyp={"points": round(pts, 1), "valeur_point": irc["valeur_point_eur"], "salaire_reference": irc["salaire_reference_eur"],
                     "taux_appel_pct": irc["taux_appel_pct"], "detail": detail[:12], "mandats_sans_bareme": inconnus},
                limites=(f"{inconnus} mandat(s) sans indemnité estimable non compté(s)." if inconnus else None))
        elif inconnus:
            put(pid, "IRCANTEC", "DONNEES_INSUFFISANTES", limites=f"{inconnus} mandat(s) local(aux) sans indemnité estimable.")
        # ---- total ----
        total = sum(r[0] or 0 for r in conn.execute(
            "SELECT pension_brute_mensuelle_estimee FROM simulation_retraite WHERE id_personne = ? AND statut = 'ESTIMEE'", (pid,)))
        regimes = [r[0] for r in conn.execute("SELECT regime FROM simulation_retraite WHERE id_personne = ? AND statut = 'ESTIMEE'", (pid,))]
        put(pid, "TOTAL", "ESTIMEE" if regimes else "NON_APPLICABLE", ouverture=ouverture.isoformat(), age=age_m,
            pension=round(total, 2) if regimes else None, ecr=ecr or None, hyp={"regimes": regimes}, ref="LFSS_2026_ART105",
            url=R["age_legal_fr"]["source_url"])
        if not regimes:
            database.set_statut(conn, pid, "retraite_estimation", "DONNEES_INSUFFISANTES", date_donnee=today.isoformat(),
                                url_source=R["assemblee_nationale"]["source_url"],
                                message="Aucun droit estimable dans les régimes d'assemblée, européen ou IRCANTEC à partir des mandats "
                                        "visibles en Open Data (barèmes antérieurs à 1997 non disponibles).")
            stats["DONNEES_INSUFFISANTES"] += 1
            continue
        quand = (f"âge d'ouverture ({age_m // 12} ans {age_m % 12} mois) déjà atteint en {ouverture.strftime('%m/%Y')}"
                 + (f" ; pension d'assemblée suspendue pendant le {', '.join(suspendu_par)} (règlement AN, art. 50)" if suspendu_par else "")
                 if atteint else f"à partir de {ouverture.strftime('%m/%Y')} (âge d'ouverture {age_m // 12} ans {age_m % 12} mois)")
        database.set_statut(
            conn, pid, "retraite_estimation", "DISPONIBLE", date_donnee=today.isoformat(), url_source=R["assemblee_nationale"]["source_url"],
            # message volontairement générique (dédoublonné) : montant et âge figurent dans simulation_retraite
            message=("Estimation pédagogique (Vue B) des droits acquis à date au titre des mandats publics visibles"
                     + (" ; âge d'ouverture déjà atteint" + (" — pension d'assemblée suspendue pendant le mandat en cours "
                        "(règlement AN, art. 50)" if suspendu_par else "") if atteint else "")
                     + ". Carrière privée et autres régimes non visibles : ce montant n'est pas la pension totale de la personne."))
        stats["DISPONIBLE"] += 1
    conn.commit()
    conn.close()
    log.info("retraite : %s", dict(stats))
    return dict(stats)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    setup_logging(args.verbose)
    run(args.limit)


if __name__ == "__main__":
    main()
