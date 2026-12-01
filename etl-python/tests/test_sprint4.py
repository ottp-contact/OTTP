from __future__ import annotations

import importlib.util
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from career_engine import Baremes, Mandat, compute_indemnites  # noqa: E402
from institutions import Index, senat_slug  # noqa: E402


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace(".py", "").replace("0", "m0", 1), ROOT / "scripts" / name)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


career = _load("02_build_career.py")
sync = _load("01_sync_personnes.py")
TODAY = date(2026, 12, 1)


@pytest.fixture(scope="module")
def baremes():
    return Baremes.from_file(ROOT / "config" / "baremes.json")


def test_identity_index_merges_across_sources():
    idx = Index()
    idx.add({"nom": "Mélenchon", "prenom": "Jean-Luc", "date_naissance": "1951-08-19", "id": "AN"})
    idx.add({"nom": "Favennec-Bécot", "prenom": "Yannick", "date_naissance": "1958-08-12", "id": "AN2"})
    assert idx.find("MELENCHON", "Jean-Luc", "1951-08-19")["id"] == "AN"          # casse / accents
    assert idx.find("Favennec", "Yannick", "1958-08-12")["id"] == "AN2"            # nom d'usage partiel
    assert idx.find("Mélenchon", "Jean-Luc", "1951-08-20") is None                  # date différente → pas de fusion
    assert idx.find("Mélenchon", "Jean-Luc", None) is None                          # sans date → pas de fusion hasardeuse


def test_senat_slug():
    assert senat_slug("Mélenchon", "Jean-Luc", "86039K") == "melenchon_jean_luc86039k"


def test_fonction_actuelle():
    p = {"civilite": "Mme", "_courant": set(), "_institutions": {"AN", "PE"}}
    assert sync.fonction_actuelle(p) == "Ancienne élue — Assemblée nationale, Parlement européen"
    assert sync.fonction_actuelle({**p, "_courant": {"PE"}}) == "Députée européenne"


@pytest.mark.parametrize("desc,attendu", [
    ("conseillère municipale Pamiers", ("CONSEILLER_MUNICIPAL", None)),
    ("Maire de Rouen", ("CONSEILLER_MUNICIPAL", "maire")),
    ("3ème adjoint au maire", ("CONSEILLER_MUNICIPAL", "adjoint")),
    ("PRESIDENT DU DEPARTEMENT 01", ("CONSEILLER_DEPARTEMENTAL", "president")),
    ("Conseillère régionale Hauts-de-France", ("CONSEILLER_REGIONAL", None)),
    ("Députée européenne", ("DEPUTE_EUROPEEN", None)),
    ("DEPUTE", ("DEPUTE", None)),
    ("Vice-président de la Métropole du Grand Nancy", ("CONSEILLER_COMMUNAUTAIRE", "vice")),
])
def test_classer_mandat_hatvp(desc, attendu):
    t, _, fn, _ = career.classer_mandat_hatvp(desc)
    assert (t, fn) == attendu


def test_classer_mandat_hatvp_inconnu():
    assert career.classer_mandat_hatvp("Président d'association sportive") is None


def test_mois_fin():
    assert career.mois_fin("02/2024") == date(2024, 2, 29)
    assert career.mois_debut("11/2019") == date(2019, 11, 1)
    assert career.mois_debut("2019") is None


def _row(src, t, deb, fin):
    return {"id_mandat": f"{src}:{t}:{deb}", "source": src, "type_mandat": t, "date_debut": deb, "date_fin": fin}


def test_dedoublonner_keeps_most_official_source():
    rows = [
        _row("AN_AMO30", "DEPUTE", date(2017, 6, 21), date(2022, 6, 21)),
        _row("SENAT:ODSEN_ELUDEP", "DEPUTE", date(2017, 6, 21), date(2022, 6, 21)),
        _row("HATVP:declaration", "DEPUTE", date(2017, 6, 1), date(2022, 6, 30)),
        _row("HATVP:declaration", "CONSEILLER_REGIONAL", date(2015, 12, 1), date(2021, 6, 30)),
        _row("RNE:elus-senateur-sen", "SENATEUR", date(2023, 10, 2), None),
        _row("SENAT:ODSEN_ELUSEN", "SENATEUR", date(2023, 10, 2), None),
        {"id_mandat": "SENLOC:1", "source": "SENAT:ODSEN_MANDAT_LOCAL", "type_mandat": "CONSEILLER_MUNICIPAL", "date_debut": None, "date_fin": None},
    ]
    kept = {r["id_mandat"] for r in career.dedoublonner(rows, TODAY)}
    assert "AN_AMO30:DEPUTE:2017-06-21" in kept
    assert not any(k.startswith("SENAT:ODSEN_ELUDEP") or k.startswith("HATVP:declaration:DEPUTE") for k in kept)
    assert "HATVP:declaration:CONSEILLER_REGIONAL:2015-12-01" in kept       # historique local complété par la HATVP
    assert "SENAT:ODSEN_ELUSEN:SENATEUR:2023-10-02" in kept and not any(k.startswith("RNE:") for k in kept)
    assert "SENLOC:1" in kept                                                 # mandats sans dates conservés


def test_segments_detail_and_pe_before_2009(baremes):
    pe = Mandat(id_mandat="pe", type_mandat="DEPUTE_EUROPEEN", niveau="europeen", date_debut=date(2008, 1, 1),
                date_fin=date(2010, 12, 31), role_base_cle="depute_europeen")
    compute_indemnites([pe], baremes, TODAY)
    cles = [s[2] for s in pe.segments]
    assert cles[0] == "depute_europeen"
    # avant le 14/07/2009 : indemnité parlementaire nationale ; après : salaire du statut commun
    avant = [s for s in pe.segments if s[0] < "2009-07-14"]
    apres = [s for s in pe.segments if s[0] >= "2009-07-14"]
    assert avant and avant[0][3] == pytest.approx(baremes.montant("parlementaire", date(2008, 6, 1))[0])
    assert apres and apres[0][3] != avant[0][3]
    total = sum((s[3] - s[4]) * ((date.fromisoformat(s[1]) - date.fromisoformat(s[0])).days + 1) / (365.25 / 12) for s in pe.segments)
    assert total == pytest.approx(pe.cumul_periode, rel=1e-6)
