from __future__ import annotations

import json
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import database  # noqa: E402
from career_engine import (Baremes, Mandat, cle_fonction_locale, cle_gouvernement, compute_indemnites,  # noqa: E402
                           detect_cumuls, type_epci)
from common import is_official_url, norm_name  # noqa: E402

TODAY = date(2026, 12, 1)


@pytest.fixture(scope="module")
def baremes() -> Baremes:
    return Baremes.from_file(ROOT / "config" / "baremes.json")


def test_config_files_are_valid_json_with_references():
    b = json.loads((ROOT / "config" / "baremes.json").read_text(encoding="utf-8"))
    refs = b["references_legales"]
    for r in refs.values():
        assert is_official_url(r["url"]) or r["url"].startswith("https://eur-lex.europa.eu")
    for fn in b["elus_locaux"]["fonctions"].values():
        assert fn["reference"] in refs
    json.loads((ROOT / "config" / "cout_vie_insee.json").read_text(encoding="utf-8"))


def test_ibt_and_local_rates(baremes):
    assert baremes.ibt(date(2024, 6, 1)) == pytest.approx(4110.53)
    montant, meta = baremes.montant("maire", date(2025, 1, 1), population=120000)
    assert montant == pytest.approx(4110.53 * 1.45, abs=0.01)
    assert meta["reference"] == "CGCT_L2123_23"
    # barème pré-2020 pour les petites communes
    assert baremes.montant("maire", date(2018, 1, 1), population=400)[0] == pytest.approx(3870.66 * 0.17, abs=0.01)
    # < 100 000 hab. : non déterminable → NULL, jamais 0
    assert baremes.montant("conseiller_municipal", date(2025, 1, 1), population=5000)[0] is None
    assert baremes.montant("conseiller_municipal", date(2025, 1, 1), population=150000)[0] == pytest.approx(4110.53 * 0.06, abs=0.01)
    # barème maires revalorisé par la loi 2025-1249 à compter du 24/12/2025
    assert baremes.montant("maire", date(2025, 12, 23), population=400)[0] == pytest.approx(4110.53 * 0.255, abs=0.01)
    assert baremes.montant("maire", date(2026, 1, 1), population=400)[0] == pytest.approx(4110.53 * 0.281, abs=0.01)
    # présidents de département après le 24/12/2025 : taux non intégré → NULL
    assert baremes.montant("president_conseil_departemental", date(2026, 1, 1), population=500000)[0] is None
    assert baremes.montant("maire", date(2025, 1, 1), population=None)[0] is None


def test_parliamentary_indemnity(baremes):
    assert baremes.montant("parlementaire", date(2025, 1, 1))[0] == pytest.approx(7637.39)
    assert baremes.base_parlementaire(date(2025, 1, 1)) == pytest.approx(5931.95)
    assert baremes.base_parlementaire(date(2018, 1, 1)) == pytest.approx(5599.80)


def test_function_keys():
    assert cle_fonction_locale("CONSEILLER_MUNICIPAL", "Maire") == ("conseiller_municipal", "maire")
    assert cle_fonction_locale("CONSEILLER_MUNICIPAL", "3ème adjoint au Maire") == ("conseiller_municipal", "adjoint_maire")
    assert cle_fonction_locale("CONSEILLER_DEPARTEMENTAL", "Vice-président du conseil départemental")[1] == \
        "vice_president_conseil_departemental"
    assert cle_fonction_locale("CONSEILLER_COMMUNAUTAIRE", "Président", "cc")[1] == "president_epci_cc"
    assert type_epci("Cc Rives De L'Ain-Pays Du Cerdon") == "cc"
    assert type_epci("CA du Grand Dax") == "agglo"
    assert cle_gouvernement("Premier ministre") == "gouvernement:Premier ministre"
    assert cle_gouvernement("Garde des sceaux, ministre de la justice") == "gouvernement:Ministre"
    assert cle_gouvernement("Secrétaire d'État") == "gouvernement:Secrétaire d'État"


def _m(id_, type_, niveau, deb, fin=None, parl=False, **kw):
    return Mandat(id_mandat=id_, type_mandat=type_, niveau=niveau, date_debut=deb, date_fin=fin,
                  est_parlementaire=parl, **kw)


def test_detect_cumuls_ignores_successive_legislatures_and_short_transitions():
    leg15 = _m("a", "DEPUTE", "national", date(2017, 6, 18), date(2022, 6, 21), True)
    leg16 = _m("b", "DEPUTE", "national", date(2022, 6, 19), date(2024, 6, 9), True)
    ministre = _m("c", "MEMBRE_GOUVERNEMENT", "gouvernement", date(2024, 5, 15), date(2024, 9, 1))
    cd = _m("d", "CONSEILLER_DEPARTEMENTAL", "local", date(2021, 7, 1))
    detect_cumuls([leg15, leg16, ministre, cd], TODAY)
    assert "b" not in leg15.concurrents           # même type → pas de cumul
    assert "c" not in leg16.concurrents           # 26 jours de transition < seuil
    assert set(cd.concurrents) == {"a", "b", "c"}
    assert leg15.jours_en_cumul == (date(2022, 6, 21) - date(2021, 7, 1)).days + 1


def test_ecretement_parlementaire(baremes):
    """Député + maire d'une grande ville (avant 2017) : les indemnités locales sont plafonnées à 0,5 × base."""
    d0, d1 = date(2015, 1, 1), date(2015, 12, 31)
    dep = _m("dep", "DEPUTE", "national", d0, d1, True, role_base_cle="parlementaire")
    maire = _m("maire", "CONSEILLER_MUNICIPAL", "local", d0, d1, role_base_cle="conseiller_municipal",
               fonction_cle="maire", population=150000)
    cr = _m("cr", "CONSEILLER_REGIONAL", "local", d0, d1, role_base_cle="conseiller_regional", population=5_000_000)
    compute_indemnites([dep, maire, cr], baremes, TODAY)
    base = 5514.68
    months = 365 / (365.25 / 12)
    total_local = maire.cumul_periode + cr.cumul_periode
    assert total_local == pytest.approx(0.5 * base * months, rel=1e-3)
    assert maire.ecretement > 0 and cr.ecretement > 0
    assert dep.cumul_periode == pytest.approx(7100.15 * months, rel=1e-3)
    assert dep.ecretement == 0


def test_successive_legislatures_not_double_paid(baremes):
    a = _m("a", "DEPUTE", "national", date(2024, 1, 1), date(2024, 1, 31), True, role_base_cle="parlementaire")
    b = _m("b", "DEPUTE", "national", date(2024, 1, 20), date(2024, 2, 29), True, role_base_cle="parlementaire")
    compute_indemnites([a, b], baremes, TODAY)
    days = (date(2024, 2, 29) - date(2024, 1, 1)).days + 1
    assert a.cumul_periode + b.cumul_periode == pytest.approx(7637.39 * days / (365.25 / 12), rel=1e-4)


def test_executive_function_starts_later(baremes):
    m = _m("m", "CONSEILLER_MUNICIPAL", "local", date(2024, 1, 1), date(2024, 12, 31),
           role_base_cle="conseiller_municipal", fonction_cle="maire", fonction_debut=date(2024, 7, 1),
           population=150000)
    compute_indemnites([m], baremes, TODAY)
    days_cm = (date(2024, 6, 30) - date(2024, 1, 1)).days + 1
    days_maire = (date(2024, 12, 31) - date(2024, 7, 1)).days + 1
    expected = (4110.53 * 0.06 * days_cm + 4110.53 * 1.45 * days_maire) / (365.25 / 12)
    assert m.cumul_periode == pytest.approx(expected, rel=1e-3)
    assert m.indemnite_statut == "ESTIMEE"


def test_unknown_bareme_is_null_not_zero(baremes):
    m = _m("m", "CONSEILLER_MUNICIPAL", "local", date(2024, 1, 1), date(2024, 12, 31),
           role_base_cle="conseiller_municipal", population=5000)
    compute_indemnites([m], baremes, TODAY)
    assert m.indemnite_mensuelle is None
    assert m.indemnite_statut == "NON_DISPONIBLE"
    p = _m("p", "CONSEILLER_DEPARTEMENTAL", "local", date(2025, 1, 1), date(2026, 6, 30),
           role_base_cle="conseiller_departemental", fonction_cle="president_conseil_departemental", population=600000)
    compute_indemnites([p], baremes, TODAY)
    assert p.indemnite_statut == "PARTIELLE" and p.jours_sans_bareme > 0


def test_government_pay_indexed_on_parliamentary_base(baremes):
    # contrôle du décret 2012-983 sur les montants publiés en 2012
    assert baremes.montant("gouvernement:Ministre", date(2012, 9, 1))[0] == pytest.approx(9940.20, abs=1)
    assert baremes.montant("gouvernement:Premier ministre", date(2012, 9, 1))[0] == pytest.approx(14910.30, abs=1)
    assert baremes.montant("gouvernement:Ministre", date(2025, 1, 1))[0] == pytest.approx(5931.95 * 1.4 * 1.2875, abs=0.01)


def test_norm_name():
    assert norm_name("Favennec-Bécot") == "FAVENNEC BECOT"
    assert norm_name("K/Bidi") == "K BIDI"


def test_official_url():
    assert is_official_url("https://www.assemblee-nationale.fr/dyn/deputes/PA1008")
    assert is_official_url("https://static.data.gouv.fr/resources/x.csv")
    assert not is_official_url("http://www.assemblee-nationale.fr/x")
    assert not is_official_url("https://assemblee-nationale.fr.evil.com/x")
    assert not is_official_url(None)


def test_schema_and_seal(tmp_path):
    db = tmp_path / "observatoire.db"
    conn = database.init_db(db, reset=True)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(database.TABLES) | {"meta_snapshot"} <= tables
    conn.close()
    manifest = database.seal(db, tmp_path / "manifest.json")
    assert len(manifest["sha256"]) == 64
    assert json.loads((tmp_path / "manifest.json").read_text())["sha256"] == manifest["sha256"]
    with pytest.raises(sqlite3.OperationalError):
        ro = database.connect(db, readonly=True)
        ro.execute("DELETE FROM personnes")
