from __future__ import annotations

import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

import pytest
from lxml import etree

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import database  # noqa: E402
from common import load_config  # noqa: E402


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace(".py", ""), ROOT / "scripts" / name)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # requis par @dataclass
    spec.loader.exec_module(mod)
    return mod


hatvp = _load("03_parse_hatvp.py")
moyens = _load("04_calc_moyens.py")
actes = _load("05_fetch_actes.py")
retraite = _load("06_sim_retraite.py")

XML = """<declarations><declaration>
  <dateDepot>15/06/2026 10:00:00</dateDepot><uuid>u-1</uuid>
  <general><typeDeclaration><id>DIA</id><label>Déclaration d'intérêts et d'activités</label></typeDeclaration>
    <dateDebutMandat>08/07/2024</dateDebutMandat>
    <declarant><nom>DUPONT-MARTIN</nom><prenom>Anne Marie</prenom><dateNaissance>01/02/1970</dateNaissance></declarant>
  </general>
  <activConsultantDto><neant>true</neant></activConsultantDto>
  <activProfCinqDerniereDto><items><items>
     <description>Avocate</description><employeur>Cabinet X</employeur>
     <remuneration><brutNet>Net</brutNet><montant>
        <montant><annee>2023</annee><montant>45 000</montant></montant>
        <montant><annee>2024</annee><montant>[Données non publiées]</montant></montant>
     </montant></remuneration><dateDebut>01/2020</dateDebut><dateFin>07/2024</dateFin>
  </items></items><neant>false</neant></activProfCinqDerniereDto>
  <participationFinanciereDto><items>
     <items><nomSociete>REXEL</nomSociete><evaluation>426</evaluation><remuneration>0</remuneration></items>
     <items><nomSociete>ACME</nomSociete><evaluation>1 000</evaluation><remuneration>0</remuneration></items>
  </items><neant>false</neant></participationFinanciereDto>
  <activProfConjointDto><items><items><employeurConjoint>NE DOIT PAS ETRE IMPORTE</employeurConjoint></items></items></activProfConjointDto>
  <fonctionBenevoleDto><items><items><nomStructure>Ligue</nomStructure><descriptionActivite>bénévole</descriptionActivite></items></items></fonctionBenevoleDto>
</declaration></declarations>"""


# ------------------------------------------------------------------ HATVP
def test_parse_montant_distinguishes_zero_null_and_unpublished():
    assert hatvp.parse_montant("10 312") == (10312.0, "DECLARE")
    assert hatvp.parse_montant("0") == (0.0, "DECLARE")            # 0 déclaré = 0 mesuré
    assert hatvp.parse_montant("[Données non publiées]") == (None, "NON_PUBLIE")
    assert hatvp.parse_montant(None) == (None, "NON_CHIFFRE")
    assert hatvp.parse_montant("  ") == (None, "NON_CHIFFRE")


def test_streaming_parse_items_and_resume(tmp_path):
    f = tmp_path / "d.xml"
    f.write_text(XML, encoding="utf-8")
    decls = []
    for d in hatvp.iter_declarations(f):
        items, etat = hatvp.parse_items(d)
        decls.append((d.findtext("uuid"), items, etat))
    assert len(decls) == 1
    uuid, items, etat = decls[0]
    assert uuid == "u-1"
    assert etat["activites_conseil"] == "NEANT"
    assert all(i["rubrique"] != "conjoint" for i in items)
    assert not any("NE DOIT PAS" in json.dumps(i) for i in items)  # données de tiers exclues
    pro = [i for i in items if i["rubrique"] == "activites_professionnelles"][0]
    assert pro["montant"] == 45000 and pro["montant_annee"] == 2023 and pro["date_debut"] == "2020-01"
    parts = [i for i in items if i["rubrique"] == "participations_financieres"]
    assert sorted(i["montant"] for i in parts) == [426, 1000]
    r = hatvp.resume(items, etat, "2026-06-15", "https://www.hatvp.fr/pages_nominatives/x")
    assert any("néant" in s for s in r)
    assert any("1 426 €" in s for s in r)
    assert r[-1].startswith("Déclaration déposée le 15/06/2026")


def test_person_key_and_current_mandate():
    assert hatvp.person_key("Martin (Gironde)", "Alexandra", "1976-07-28") == "MARTIN|ALEXANDRA|1976-07-28"
    assert hatvp.est_mandat_courant({"date_depot": "2024-09-01"}, "2024-07-08")
    assert hatvp.est_mandat_courant({"date_depot": "2023-01-01", "date_debut_mandat": "2024-07-08"}, "2024-07-08")
    assert not hatvp.est_mandat_courant({"date_depot": "2022-09-01", "date_debut_mandat": "2022-06-22"}, "2024-07-08")


# ------------------------------------------------------------------ Assiduité
def _sc(uid, d, votes, t="SPO"):
    s = moyens.Scrutin(uid=uid, date=d, type_vote=t)
    s.votes = votes
    return s


def test_participation_threshold_and_counts():
    scr = [_sc(f"S{i}", date(2025, 1, 1 + i), {"PA1": ("pour", i == 0)} if i % 2 == 0 else {}) for i in range(12)]
    scr.append(_sc("Sx", date(2024, 1, 1), {"PA1": ("contre", False)}))  # hors période
    res = moyens.participation("PA1", [(date(2025, 1, 1), date(2025, 12, 31))], scr)
    assert res["scrutins_tenus"] == 12 and res["participations"] == 6 and res["par_delegation"] == 1
    assert res["taux_participation_scrutins"] == 50.0 and res["statut"] == "DISPONIBLE"
    short = moyens.participation("PA1", [(date(2025, 1, 1), date(2025, 1, 5))], scr)
    assert short["scrutins_tenus"] == 5 and short["taux_participation_scrutins"] is None
    assert short["statut"] == "DONNEES_INSUFFISANTES"


def test_non_votant_counts_as_presence_but_flagged():
    scr = [_sc(f"S{i}", date(2025, 2, 1 + i), {"PA9": ("non_votant", False)}) for i in range(10)]
    res = moyens.participation("PA9", [(date(2025, 1, 1), date(2025, 12, 31))], scr)
    assert res["taux_participation_scrutins"] == 100.0 and res["taux_vote_exprime"] == 0.0
    assert res["majoritairement_non_votant"]


def test_parse_scrutin_json():
    d = {"scrutin": {"uid": "V1", "dateScrutin": "2025-03-04", "typeVote": {"codeTypeVote": "SPS"},
                     "ventilationVotes": {"organe": {"groupes": {"groupe": [{"vote": {"decompteNominatif": {
                         "pours": {"votant": [{"acteurRef": "PA1", "parDelegation": "true"}]},
                         "contres": {"votant": {"acteurRef": "PA2", "parDelegation": "false"}},
                         "nonVotants": None}}}]}}}}}
    s = moyens.parse_scrutin(d)
    assert s.votes == {"PA1": ("pour", True), "PA2": ("contre", False)} and s.type_vote == "SPS"


# ------------------------------------------------------------------ Actes
def test_actes_require_name_and_constituency():
    p = {"nom": "Durand", "prenom": "Paul"}
    mandats = [{"type_mandat": "DEPUTE", "date_debut": "2024-07-08", "date_fin": None,
                "territoire_libelle": "Gironde (4e circ.)"}]
    dec = {"nature": "AN", "date": "2025-01-10", "titre": "A.N., Gironde (4e circ.), M. Jean X",
           "texte": "M. Paul DURAND, élu député ...", "solution": "Rejet"}
    assert actes.rattacher(dec, p, mandats, date(2026, 12, 1)) == \
        "mentionne_nominativement_contentieux_de_sa_circonscription"
    # même circonscription mais personne non nommée (ex. candidat déclaré inéligible) → aucun rattachement
    assert actes.rattacher({**dec, "texte": "M. Jean X est déclaré inéligible"}, p, mandats, date(2026, 12, 1)) is None
    # nommé mais autre circonscription → aucun rattachement
    assert actes.rattacher({**dec, "titre": "A.N., Gironde (5e circ.)"}, p, mandats, date(2026, 12, 1)) is None
    assert actes.circonscription_titre("A.N., Français établis hors de France, 1re circ.") == ("FRANCAIS ETABLIS HORS DE FRANCE", 1)


# ------------------------------------------------------------------ Retraite
@pytest.fixture(scope="module")
def R():
    return load_config("baremes.json")["retraite"]


def test_age_legal_table_lfss_2026(R):
    t = R["age_legal_fr"]["table"]
    assert retraite.age_legal_mois(date(1960, 5, 1), t) == 62 * 12
    assert retraite.age_legal_mois(date(1964, 6, 1), t) == 62 * 12 + 9     # suspension LFSS 2026
    assert retraite.age_legal_mois(date(1965, 3, 31), t) == 62 * 12 + 9
    assert retraite.age_legal_mois(date(1965, 4, 1), t) == 63 * 12
    assert retraite.age_legal_mois(date(1968, 12, 31), t) == 63 * 12 + 9
    assert retraite.age_legal_mois(date(1975, 1, 1), t) == 64 * 12


def test_an_pension_rules(R):
    assert retraite.annuites([(date(2024, 7, 8), date(2024, 7, 20))]) == 0.25    # fraction de trimestre = 3 mois
    assert retraite.annuites([(date(2017, 6, 21), date(2022, 6, 21))]) == 5.25
    v, m = retraite.parametres_annuite(R["assemblee_nationale"]["annuites"], date(2035, 1, 1))
    assert (v, m) == (1.9628, 43)
    assert retraite.pension_assemblee(7637.39, 5, v, m) == pytest.approx(7637.39 * 5 * 0.019628, abs=0.01)
    assert retraite.date_reference_an(date(1975, 3, 10), date(2039, 3, 10)) == date(2039, 3, 10)


def test_poly_pension_cap_and_pe():
    capped, ecr = retraite.ecretement_assemblees({"AN": 6000.0, "SENAT": 2000.0}, 6400.0)
    assert ecr == 1600.0 and capped == {"AN": 4800.0, "SENAT": 1600.0}
    assert retraite.ecretement_assemblees({"AN": 1000.0}, 6400.0) == ({"AN": 1000.0}, 0.0)
    assert retraite.pension_pe(5, 11255.26) == pytest.approx(11255.26 * 0.175, abs=0.01)
    assert retraite.pension_pe(30, 11255.26) == pytest.approx(11255.26 * 0.70, abs=0.01)  # plafond 70 %


def test_ircantec_tranches(R):
    p = R["ircantec"]
    sous_pass = retraite.points_ircantec(30000, 48060, p)
    assert sous_pass == pytest.approx(30000 * 0.0711 / 1.25 / 5.787, rel=1e-6)
    sur_pass = retraite.points_ircantec(60000, 48060, p)
    assert sur_pass == pytest.approx((48060 * 0.0711 + 11940 * 0.1981) / 1.25 / 5.787, rel=1e-6)


# ------------------------------------------------------------------ Statuts de transparence
def test_statut_sources(tmp_path):
    conn = database.init_db(tmp_path / "t.db", reset=True)
    conn.execute("INSERT INTO personnes (id_personne, nom, prenom, nom_normalise, url_fiche_officielle, source, "
                 "source_url, date_maj) VALUES ('AN:PA1','X','Y','X','https://www.assemblee-nationale.fr/dyn/deputes/PA1',"
                 "'t','https://data.assemblee-nationale.fr','2026-12-01')")
    database.set_statut(conn, "AN:PA1", "hatvp_declaration", "NON_PUBLIEE_OU_EN_COURS", date_donnee="2026-11-12",
                        message="Déclaration HATVP non encore publiée dans le jeu Open Data officiel au 12/11/2026.",
                        url_source="https://www.hatvp.fr/open-data/")
    s = database.get_statuts(conn, "AN:PA1")["hatvp_declaration"]
    assert s["statut"] == "NON_PUBLIEE_OU_EN_COURS" and "12/11/2026" in s["message_transparence"]
    assert set(s) >= {"statut", "date_donnee", "message_transparence", "url_source"}
    with pytest.raises(ValueError):
        database.set_statut(conn, "AN:PA1", "hatvp_declaration", "INCONNU", date_donnee=None, message="x", url_source=None)
    synth = database.synthese_statuts(conn)
    assert synth["hatvp_declaration"] == {"NON_PUBLIEE_OU_EN_COURS": 1}
    assert synth["an_scrutins"] == {"ABSENT_DU_PIPELINE": 1}
    assert database.date_fr("2026-11-12") == "12/11/2026"
