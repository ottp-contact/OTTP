"""Moteur de calcul des carrières : barèmes, chevauchements, plafonds de cumul.

Module pur (aucun accès réseau ni base) pour être testable unitairement.
Tous les montants sont des bruts mensuels ; les cumuls sont proratisés au jour (mois moyen = 365,25/12 j).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import combinations
from typing import Dict, List, Optional, Tuple

from common import parse_date

DAYS_PER_MONTH = 365.25 / 12
CUMUL_MIN_OVERLAP_DAYS = 35  # chevauchements ≤ ~1 mois = transitions légales (ex. remplacement d'un ministre)


@dataclass
class Mandat:
    id_mandat: str
    type_mandat: str
    niveau: str
    date_debut: date
    date_fin: Optional[date]               # None = en cours
    est_parlementaire: bool = False
    fonction: Optional[str] = None
    fonction_cle: Optional[str] = None     # clé barème de la fonction (maire, ...)
    fonction_debut: Optional[date] = None  # date d'entrée dans la fonction (sinon rôle de base)
    role_base_cle: Optional[str] = None    # clé barème du rôle de base (ex. conseiller_municipal)
    population: Optional[int] = None
    # résultats
    concurrents: List[str] = field(default_factory=list)
    jours_en_cumul: int = 0
    cumul_periode: float = 0.0
    ecretement: float = 0.0
    jours_sans_bareme: int = 0
    segments: List[list] = field(default_factory=list)  # [début, fin, clé, mensuel brut, écrêtement mensuel]
    indemnite_mensuelle: Optional[float] = None
    bareme_cle: Optional[str] = None
    bareme_reference: Optional[str] = None
    bareme_confiance: Optional[str] = None
    indemnite_statut: Optional[str] = None

    def fin_effective(self, today: date) -> date:
        return min(self.date_fin, today) if self.date_fin else today

    def actif(self, d: date, today: date) -> bool:
        return self.date_debut <= d <= self.fin_effective(today)


# ---------------------------------------------------------------------------
# Barèmes
# ---------------------------------------------------------------------------
def _periode_a(periodes: List[dict], d: date, **filtres) -> Optional[dict]:
    """Période en vigueur à la date d (plus récente date_debut ≤ d, date_fin éventuelle respectée)."""
    best = None
    for p in periodes:
        if any(p.get(k) != v for k, v in filtres.items()):
            continue
        deb = parse_date(p["date_debut"])
        fin = parse_date(p.get("date_fin"))
        if deb and deb <= d and (fin is None or d <= fin):
            if best is None or deb > parse_date(best["date_debut"]):
                best = p
    return best


def _taux_strate(strates: List[dict], population: Optional[int]) -> Optional[float]:
    if len(strates) == 1:
        return strates[0]["taux_ibt"]
    if population is None:
        return None
    taux = None
    for s in sorted(strates, key=lambda s: s["pop_min"]):
        if population >= s["pop_min"]:
            taux = s["taux_ibt"]
    return taux


class Baremes:
    def __init__(self, data: dict):
        self.data = data
        self.refs = data["references_legales"]

    @classmethod
    def from_file(cls, path) -> "Baremes":
        with open(path, encoding="utf-8") as fh:
            return cls(json.load(fh))

    def ref_url(self, ref: Optional[str]) -> Optional[str]:
        return (self.refs.get(ref) or {}).get("url") if ref else None

    def change_dates(self) -> List[date]:
        """Toutes les dates de changement de barème (bornes de segments)."""
        out = set()

        def walk(x):
            if isinstance(x, dict):
                for k in ("date_debut",):
                    if k in x and isinstance(x[k], str):
                        d = parse_date(x[k])
                        if d:
                            out.add(d)
                if isinstance(x.get("date_fin"), str):
                    d = parse_date(x["date_fin"])
                    if d:
                        out.add(d + timedelta(days=1))
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk({k: v for k, v in self.data.items() if k != "retraite"})
        return sorted(out)

    # -- montants -----------------------------------------------------------
    def ibt(self, d: date) -> Optional[float]:
        p = _periode_a(self.data["indice_brut_terminal"]["periodes"], d)
        return p["montant_mensuel_brut"] if p else None

    def parlementaire(self, d: date) -> Optional[dict]:
        return _periode_a(self.data["parlementaires"]["indemnite_parlementaire"]["periodes"], d)

    def base_parlementaire(self, d: date) -> Optional[float]:
        p = self.parlementaire(d)
        return p["base_brut"] if p else None

    def plafond_coefficient(self, d: date) -> float:
        p = _periode_a(self.data["parlementaires"]["plafond_cumul_indemnitaire"]["periodes"], d)
        return p["coefficient_base"] if p else 1.5

    def montant(self, cle: str, d: date, population: Optional[int] = None) -> Tuple[Optional[float], dict]:
        """Renvoie (montant mensuel brut, métadonnées {reference, confiance}) pour une clé barème."""
        if cle == "parlementaire":
            p = self.parlementaire(d)
            meta = {"reference": "ORD_58_1210", "confiance": p["confiance"] if p else None}
            return (p["total_brut"] if p else None), meta
        if cle.startswith("gouvernement:"):
            fonction = cle.split(":", 1)[1]
            gv = self.data["gouvernement"]
            c = _periode_a(gv.get("coefficients", []), d, fonction=fonction)
            if c is not None:  # depuis 2012 : indexé sur l'indemnité parlementaire de base
                base = self.base_parlementaire(d)
                meta = {"reference": gv["reference"], "confiance": c["confiance"]}
                mult = gv.get("multiplicateur_residence_fonction", 1.2875)
                return (round(base * c["coefficient_base"] * mult, 2) if base else None), meta
            p = _periode_a(gv["periodes"], d, fonction=fonction)
            meta = {"reference": gv["reference"], "confiance": p["confiance"] if p else None}
            return (p["montant_mensuel_brut"] if p else None), meta
        if cle == "depute_europeen" and d < date(2009, 7, 14):
            # Avant le statut commun (14/07/2009), les eurodéputés français percevaient une indemnité égale à
            # l'indemnité parlementaire nationale, versée par l'Assemblée nationale.
            p = self.parlementaire(d)
            return (p["total_brut"] if p else None), {"reference": "STATUT_DEPUTES_PE", "confiance": "a_verifier"}
        if cle == "depute_europeen":
            pe = self.data["deputes_europeens"]
            p = _periode_a(pe["periodes"], d)
            return (p["montant_mensuel_brut"] if p else None), {"reference": pe["reference"],
                                                                 "confiance": p["confiance"] if p else None}
        fn = self.data["elus_locaux"]["fonctions"].get(cle)
        if fn is None:
            return None, {"reference": None, "confiance": None}
        p = _periode_a(fn["periodes"], d)
        meta = {"reference": fn["reference"], "confiance": p["confiance"] if p else None}
        if p is None:
            return None, meta
        taux = _taux_strate(p["strates"], population)
        ibt = self.ibt(d)
        if taux is None or ibt is None:
            return None, meta
        return round(ibt * taux / 100, 2), meta

    def montant_mandat(self, m: Mandat, d: date) -> Tuple[Optional[float], Optional[str], dict]:
        """Montant applicable au mandat m le jour d (fonction exécutive si entrée en fonction)."""
        cle = m.role_base_cle
        if m.fonction_cle and (m.fonction_debut is None or d >= m.fonction_debut):
            cle = m.fonction_cle
        if not cle:
            return None, None, {}
        montant, meta = self.montant(cle, d, m.population)
        return montant, cle, meta


GOUV_FONCTIONS = ("Premier ministre", "Ministre délégué", "Secrétaire d'État", "Ministre")


def cle_gouvernement(lib_qualite: Optional[str]) -> Optional[str]:
    q = (lib_qualite or "").lower()
    if "premier ministre" in q:
        return "gouvernement:Premier ministre"
    if "délégué" in q or "delegue" in q:
        return "gouvernement:Ministre délégué"
    if "secrétaire" in q or "haut-commissaire" in q:
        return "gouvernement:Secrétaire d'État"
    if "ministre" in q or "garde des sceaux" in q:
        return "gouvernement:Ministre"
    return None


def cle_fonction_locale(type_mandat: str, fonction: Optional[str], type_epci: Optional[str] = None) -> Tuple[Optional[str], Optional[str]]:
    """Renvoie (clé du rôle de base, clé de la fonction exécutive éventuelle)."""
    f = (fonction or "").lower()
    if type_mandat == "CONSEILLER_MUNICIPAL":
        if re.search(r"\badjoint", f):
            return "conseiller_municipal", "adjoint_maire"
        if re.fullmatch(r"\s*maire\s*", f) or f.startswith("maire"):
            return "conseiller_municipal", "maire"
        return "conseiller_municipal", None
    if type_mandat == "CONSEILLER_DEPARTEMENTAL":
        if "vice" in f:
            return "conseiller_departemental", "vice_president_conseil_departemental"
        if "président" in f or "president" in f:
            return "conseiller_departemental", "president_conseil_departemental"
        return "conseiller_departemental", None
    if type_mandat == "CONSEILLER_REGIONAL":
        if "vice" in f:
            return "conseiller_regional", "vice_president_conseil_regional"
        if "président" in f or "president" in f:
            return "conseiller_regional", "president_conseil_regional"
        return "conseiller_regional", None
    if type_mandat == "CONSEILLER_COMMUNAUTAIRE":
        base = "conseiller_communautaire_cc" if type_epci == "cc" else "conseiller_communautaire"
        suffix = "cc" if type_epci == "cc" else "agglo"
        if "vice" in f:
            return base, f"vice_president_epci_{suffix}"
        if "président" in f or "president" in f:
            return base, f"president_epci_{suffix}"
        return base, None
    return None, None


def type_epci(libelle: Optional[str]) -> str:
    lib = (libelle or "").strip().lower()
    if lib.startswith(("cc ", "communauté de communes")):
        return "cc"
    return "agglo"  # CA, CU, métropoles, EPT : barème agglomération


# ---------------------------------------------------------------------------
# Chevauchements
# ---------------------------------------------------------------------------
def overlap_days(a: Mandat, b: Mandat, today: date) -> int:
    start = max(a.date_debut, b.date_debut)
    end = min(a.fin_effective(today), b.fin_effective(today))
    return max(0, (end - start).days + 1)


def detect_cumuls(mandats: List[Mandat], today: date, min_days: int = CUMUL_MIN_OVERLAP_DAYS) -> None:
    """Marque les mandats chevauchant au moins un autre mandat de nature différente plus de `min_days` jours.

    Les mandats successifs de même type (ex. deux législatures consécutives) ne constituent pas un cumul.
    """
    for m in mandats:
        m.concurrents, m.jours_en_cumul = [], 0
    for a, b in combinations(mandats, 2):
        if a.type_mandat == b.type_mandat:
            continue
        days = overlap_days(a, b, today)
        if days > min_days:
            a.concurrents.append(b.id_mandat)
            b.concurrents.append(a.id_mandat)
    # jours réellement en cumul (union des chevauchements)
    by_id = {m.id_mandat: m for m in mandats}
    for m in mandats:
        if not m.concurrents:
            continue
        days = set()
        for cid in m.concurrents:
            c = by_id[cid]
            start = max(m.date_debut, c.date_debut)
            end = min(m.fin_effective(today), c.fin_effective(today))
            days.update(range(start.toordinal(), end.toordinal() + 1))
        m.jours_en_cumul = len(days)


# ---------------------------------------------------------------------------
# Indemnités cumulées avec écrêtement
# ---------------------------------------------------------------------------
def compute_indemnites(mandats: List[Mandat], baremes: Baremes, today: date) -> None:
    """Calcule, par segments temporels, les indemnités brutes cumulées et l'écrêtement.

    Règles :
      * Parlementaire (ordonnance 58-1210, art. 4) : indemnité de base + indemnités locales
        ≤ coefficient (1,5) × indemnité de base → indemnités locales écrêtées au-delà de 0,5 × base.
      * Élu local non parlementaire (CGCT L2123-20) : total des indemnités locales ≤ 1,5 × base.
      * L'écrêtement est réparti au prorata des indemnités locales du segment.
      * Indemnités gouvernementales et européennes : non écrêtées (hors champ de ces textes).
    """
    if not mandats:
        return
    for m in mandats:
        m.cumul_periode, m.ecretement, m.jours_sans_bareme = 0.0, 0.0, 0
        m.segments = []

    bounds = set()
    for m in mandats:
        bounds.add(m.date_debut)
        bounds.add(m.fin_effective(today) + timedelta(days=1))
        if m.fonction_debut:
            bounds.add(m.fonction_debut)
    lo, hi = min(bounds), max(bounds)
    bounds.update(d for d in baremes.change_dates() if lo < d < hi)
    pts = sorted(bounds)

    for seg_start, seg_end in zip(pts, pts[1:]):
        days = (seg_end - seg_start).days
        actifs = [m for m in mandats if m.actif(seg_start, today)]
        if not actifs or days <= 0:
            continue
        # Mandats nationaux successifs de même nature (ex. fin de législature / début de la suivante) :
        # une seule indemnité est due — on ne retient que le mandat le plus récent.
        retenus: Dict[str, Mandat] = {}
        for m in actifs:
            if m.niveau == "local":
                continue
            cur = retenus.get(m.type_mandat)
            if cur is None or m.date_debut > cur.date_debut:
                retenus[m.type_mandat] = m
        actifs = [m for m in actifs if m.niveau == "local" or retenus.get(m.type_mandat) is m]
        montants: Dict[str, float] = {}
        cles: Dict[str, Optional[str]] = {}
        for m in actifs:
            montant, cle_m, _ = baremes.montant_mandat(m, seg_start)
            cles[m.id_mandat] = cle_m
            if montant is not None:
                montants[m.id_mandat] = montant
            elif m.role_base_cle or m.fonction_cle:
                m.jours_sans_bareme += days
        locaux = [m for m in actifs if m.niveau == "local" and m.id_mandat in montants]
        total_local = sum(montants[m.id_mandat] for m in locaux)
        base = baremes.base_parlementaire(seg_start)
        ecrete_total = 0.0
        if locaux and base and total_local > 0:
            coef = baremes.plafond_coefficient(seg_start)
            if any(m.est_parlementaire for m in actifs):
                plafond_local = (coef - 1.0) * base
            else:
                plafond_local = coef * base
            ecrete_total = max(0.0, total_local - plafond_local)
        factor = days / DAYS_PER_MONTH
        for m in actifs:
            if m.id_mandat not in montants:
                continue
            mt = montants[m.id_mandat]
            ecr = ecrete_total * (mt / total_local) if (m in locaux and ecrete_total) else 0.0
            m.cumul_periode += (mt - ecr) * factor
            m.ecretement += ecr * factor
            fin_seg = (seg_end - timedelta(days=1)).isoformat()
            last = m.segments[-1] if m.segments else None
            if last and last[2] == cles[m.id_mandat] and last[3] == round(mt, 2) and last[4] == round(ecr, 2):
                last[1] = fin_seg  # fusion des segments consécutifs identiques
            else:
                m.segments.append([seg_start.isoformat(), fin_seg, cles[m.id_mandat], round(mt, 2), round(ecr, 2)])

    for m in mandats:
        ref_day = m.fin_effective(today)
        montant, cle, meta = baremes.montant_mandat(m, ref_day)
        m.indemnite_mensuelle = montant
        m.bareme_cle = cle
        m.bareme_reference = meta.get("reference")
        m.bareme_confiance = meta.get("confiance")
        m.cumul_periode = round(m.cumul_periode, 2)
        m.ecretement = round(m.ecretement, 2)
        m.indemnite_statut = indemnite_statut(m)


def indemnite_statut(m: Mandat) -> str:
    """ESTIMEE | PARTIELLE (barème inconnu sur une partie de la période) | NON_DISPONIBLE | NON_APPLICABLE."""
    if not (m.role_base_cle or m.fonction_cle):
        return "NON_APPLICABLE"
    if m.indemnite_mensuelle is None and m.cumul_periode == 0:
        return "NON_DISPONIBLE"
    if m.jours_sans_bareme > 0:
        return "PARTIELLE"
    return "ESTIMEE"
