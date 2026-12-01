"""Schéma SQLite de l'Observatoire (observatoire.db) et utilitaires de scellement.

Usage :
    python scripts/database.py --init        # (re)crée une base vide
    python scripts/database.py --seal        # écrit meta_snapshot + manifest.json, passe la base en lecture seule
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import stat
from pathlib import Path
from typing import Optional

from common import DB_PATH, MANIFEST_PATH, OUTPUT_DIR, setup_logging, sha256_file, utc_now_iso, log

SCHEMA_VERSION = 6

SCHEMA = """
PRAGMA foreign_keys = ON;

-- 1. Identité des personnes (Vue A)
CREATE TABLE IF NOT EXISTS personnes (
    id_personne            TEXT PRIMARY KEY,          -- ex. 'AN:PA1008'
    id_an                  TEXT UNIQUE,               -- identifiant acteur AN (PAxxxx)
    id_senat               TEXT,                      -- matricule Sénat
    id_pe                  TEXT,                      -- identifiant Parlement européen
    id_rne                 TEXT,                      -- clé de rapprochement RNE (nom|prénom|date de naissance)
    civilite               TEXT,
    nom                    TEXT NOT NULL,
    prenom                 TEXT NOT NULL,
    nom_normalise          TEXT NOT NULL,
    date_naissance         TEXT,
    ville_naissance        TEXT,
    departement_naissance  TEXT,
    date_deces             TEXT,
    profession             TEXT,
    categorie_socio_pro    TEXT,
    en_exercice            INTEGER NOT NULL DEFAULT 0,
    statut_exercice        TEXT,                      -- 'En exercice' | 'Ancien mandat'
    institutions           TEXT,                      -- AN,SENAT,PE,GOUV
    fonction_actuelle      TEXT,
    chambre                TEXT,                      -- 'AN', 'SENAT', ...
    departement            TEXT,
    circonscription        TEXT,
    groupe_politique       TEXT,
    groupe_politique_abrege TEXT,
    date_debut_mandat_courant TEXT,
    url_fiche_officielle   TEXT NOT NULL,
    urls_officielles_json  TEXT,                      -- {"AN": …, "SENAT": …, "PE": …, "HATVP": …}
    url_hatvp              TEXT,
    rne_rapproche          INTEGER NOT NULL DEFAULT 0,
    hatvp_slug             TEXT,                      -- identifiant de page nominative HATVP
    statut_sources_json    TEXT NOT NULL DEFAULT '{}', -- disponibilité de chaque source (voir STATUTS)
    source                 TEXT NOT NULL,
    source_url             TEXT,                      -- NULL : voir registre_sources (codes AN_AMO30, SENAT_ODSEN_GENERAL…)
    date_maj               TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_personnes_nom      ON personnes(nom_normalise);
CREATE INDEX IF NOT EXISTS idx_personnes_exercice ON personnes(en_exercice, chambre);



-- 2. Historique chronologique des mandats (Vue A) + estimations (colonnes *_estime*, Vue B)
CREATE TABLE IF NOT EXISTS carriere_mandats (
    id_mandat                   TEXT PRIMARY KEY,
    id_personne                 TEXT NOT NULL REFERENCES personnes(id_personne) ON DELETE CASCADE,
    type_mandat                 TEXT NOT NULL,     -- DEPUTE, SENATEUR, MEMBRE_GOUVERNEMENT, DEPUTE_EUROPEEN, CONSEILLER_MUNICIPAL, ...
    niveau                      TEXT NOT NULL,     -- national, gouvernement, europeen, local
    est_parlementaire           INTEGER NOT NULL DEFAULT 0,
    fonction                    TEXT,              -- libellé officiel de la fonction (Maire, Ministre, ...)
    fonction_cle                TEXT,              -- clé barème (maire, adjoint_maire, ...)
    libelle                     TEXT NOT NULL,
    organe_ref                  TEXT,
    territoire_code             TEXT,
    territoire_libelle          TEXT,
    population_reference        INTEGER,
    legislature                 TEXT,
    date_debut                  TEXT,              -- NULL si la source ne publie pas les dates (dates_connues = 0)
    date_fin                    TEXT,
    en_cours                    INTEGER NOT NULL DEFAULT 0,
    dates_connues               INTEGER NOT NULL DEFAULT 1,
    cause_fin                   TEXT,
    source                      TEXT NOT NULL,
    source_url                  TEXT,              -- NULL : voir registre_sources[source]
    -- Analyse des cumuls
    est_cumul_mandat            INTEGER NOT NULL DEFAULT 0,
    mandats_concurrents         TEXT,              -- JSON : liste d'id_mandat chevauchants
    jours_en_cumul              INTEGER NOT NULL DEFAULT 0,
    -- Estimations (Vue B)
    bareme_cle                  TEXT,
    bareme_reference            TEXT,
    bareme_reference_url        TEXT,
    bareme_confiance            TEXT,
    duree_jours                 INTEGER,
    indemnite_mensuelle_estimee REAL,              -- brut mensuel au barème en vigueur à la date de fin (ou aujourd'hui)
    cumul_periode_estime        REAL,              -- brut cumulé sur la période, après écrêtement
    ecretement_estime           REAL,              -- montant écrêté (plafond de cumul)
    jours_sans_bareme           INTEGER NOT NULL DEFAULT 0,
    detail_calcul               TEXT,              -- JSON compact : [[début, fin, clé, mensuel brut, écrêtement mensuel], …]
    remuneration_declaree       TEXT,              -- HATVP : "2019:71105|2020:70773" (net ou brut selon déclaration)
    indemnite_statut            TEXT               -- ESTIMEE | PARTIELLE | NON_DISPONIBLE | NON_APPLICABLE
);
CREATE INDEX IF NOT EXISTS idx_mandats_personne ON carriere_mandats(id_personne, date_debut);
CREATE INDEX IF NOT EXISTS idx_mandats_cumul    ON carriere_mandats(est_cumul_mandat);

-- 3. Moyens matériels et activité (une ligne par indicateur ; valeur NULL = non disponible, jamais 0 par défaut)
CREATE TABLE IF NOT EXISTS moyens_et_assiduite (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    id_personne    TEXT NOT NULL REFERENCES personnes(id_personne) ON DELETE CASCADE,
    periode_debut  TEXT,
    periode_fin    TEXT,
    categorie      TEXT NOT NULL,                  -- 'moyens' | 'assiduite'
    indicateur     TEXT NOT NULL,
    valeur         REAL,
    unite          TEXT,
    statut         TEXT NOT NULL,                  -- DISPONIBLE | DONNEES_INSUFFISANTES | NON_DISPONIBLE | NON_APPLICABLE
    note           TEXT,
    est_estimation INTEGER NOT NULL DEFAULT 0,     -- 1 = Vue B
    source         TEXT NOT NULL,
    source_url     TEXT,                           -- NULL : voir registre_sources[source]
    UNIQUE (id_personne, categorie, indicateur, periode_debut)
);
-- (la contrainte UNIQUE commençant par id_personne sert d'index de recherche)

-- 4. Déclarations HATVP (Open Data officiel)
CREATE TABLE IF NOT EXISTS hatvp_declarations (
    id_declaration      TEXT PRIMARY KEY,          -- uuid HATVP
    id_personne         TEXT NOT NULL REFERENCES personnes(id_personne) ON DELETE CASCADE,
    type_declaration    TEXT NOT NULL,             -- DIA, DIAM, DI, ...
    libelle_type        TEXT,
    type_mandat_hatvp   TEXT,                      -- depute, commune, departement, epci, gouvernement…
    mandat_concerne     TEXT,
    date_depot          TEXT,
    date_publication    TEXT,
    date_debut_mandat   TEXT,
    rang_chronologique  INTEGER,                   -- 1 = déclaration la plus récente de la personne
    est_derniere        INTEGER NOT NULL DEFAULT 0, -- plus récente de sa famille (parlementaire DIA/DIAM, DI…)
    nb_items            INTEGER NOT NULL DEFAULT 0,
    resume_bullet_points TEXT,                     -- JSON : liste de phrases factuelles
    url_fiche_hatvp     TEXT NOT NULL,
    url_document        TEXT,
    source_url          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hatvp_decl_personne ON hatvp_declarations(id_personne, type_declaration);


CREATE TABLE IF NOT EXISTS hatvp_items (
    id_item         INTEGER PRIMARY KEY,
    id_decl         INTEGER NOT NULL,              -- rowid de la déclaration parente (hatvp_declarations)
    rubrique        TEXT NOT NULL,                 -- activites_professionnelles, activites_conseil, participations_financieres, ...
    description     TEXT,
    organisme       TEXT,
    date_debut      TEXT,
    date_fin        TEXT,
    montant         REAL,                          -- dernier montant annuel déclaré (NULL si non publié / non chiffré)
    montant_annee   INTEGER,
    montant_nature  TEXT,                          -- Net | Brut | evaluation
    montant_statut  TEXT NOT NULL,                 -- DECLARE | NON_PUBLIE | NON_CHIFFRE
    remunerations   TEXT,                          -- montants annuels déclarés : "2019:71105|2020:70773" (« np » = non publié)
    rang_declaration   INTEGER,                    -- rang chronologique de la déclaration parente (1 = plus récente)
    devise          TEXT DEFAULT 'EUR'
);
CREATE INDEX IF NOT EXISTS idx_hatvp_items_decl ON hatvp_items(id_decl);

-- 5. Actes officiels (décisions du Conseil constitutionnel, etc.)
CREATE TABLE IF NOT EXISTS actes_officiels (
    id_acte         TEXT NOT NULL,
    id_personne     TEXT NOT NULL REFERENCES personnes(id_personne) ON DELETE CASCADE,
    juridiction     TEXT NOT NULL,
    nature          TEXT,                          -- AN (contentieux électoral), I, D, ...
    numero          TEXT,
    type_acte       TEXT NOT NULL,
    relation        TEXT NOT NULL,                 -- ex. 'mentionne_nominativement_contentieux_circonscription'
    date_acte       TEXT,
    titre           TEXT,
    solution        TEXT,
    ecli            TEXT,
    url_officielle  TEXT NOT NULL,
    source_url      TEXT NOT NULL,
    PRIMARY KEY (id_acte, id_personne)
);
CREATE INDEX IF NOT EXISTS idx_actes_personne ON actes_officiels(id_personne, date_acte);

-- 6. Simulation retraite (Vue B uniquement)
CREATE TABLE IF NOT EXISTS simulation_retraite (
    id                               INTEGER PRIMARY KEY AUTOINCREMENT,
    id_personne                      TEXT NOT NULL REFERENCES personnes(id_personne) ON DELETE CASCADE,
    regime                           TEXT NOT NULL,     -- AN, SENAT, PE, IRCANTEC, TOTAL
    statut                           TEXT NOT NULL,     -- ESTIMEE | DONNEES_INSUFFISANTES | NON_APPLICABLE | NON_MODELISE
    annees_validees                  REAL,
    date_ouverture_droits            TEXT,
    age_ouverture_mois               INTEGER,
    pension_brute_mensuelle_estimee  REAL,
    ecretement_mensuel_estime        REAL,
    hypotheses_json                  TEXT,
    limites                          TEXT,
    bareme_reference                 TEXT,
    source_url                       TEXT,
    generated_at                     TEXT NOT NULL,
    UNIQUE (id_personne, regime)
);
CREATE INDEX IF NOT EXISTS idx_retraite_personne ON simulation_retraite(id_personne);

-- 7. Réseau (suppléants, collaborateurs, organes) et audit du pipeline
CREATE TABLE IF NOT EXISTS audit_et_reseau (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    id_personne    TEXT REFERENCES personnes(id_personne) ON DELETE CASCADE,
    type_lien      TEXT NOT NULL,                  -- suppleant, collaborateur, rapprochement_rne, etl_source, ...
    cible_type     TEXT,
    cible_id       TEXT,
    cible_libelle  TEXT,
    date_debut     TEXT,
    date_fin       TEXT,
    details_json   TEXT,
    source_url     TEXT,
    horodatage     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_personne ON audit_et_reseau(id_personne, type_lien);
CREATE INDEX IF NOT EXISTS idx_audit_type     ON audit_et_reseau(type_lien);

-- 8b. Textes de transparence dédoublonnés (un même message est partagé par des milliers de personnes)
CREATE TABLE IF NOT EXISTS textes (
    id    INTEGER PRIMARY KEY,
    texte TEXT NOT NULL                            -- unicité assurée à l'écriture (cache), sans index dupliquant le texte
);

-- 8c. Registre des sources : code court → URL officielle (évite de répéter la même URL sur des milliers de lignes).
--     Une ligne dont `source_url` est NULL est sourcée par l'URL du registre correspondant à son code `source`.
CREATE TABLE IF NOT EXISTS registre_sources (
    code  TEXT PRIMARY KEY,
    url   TEXT NOT NULL,
    titre TEXT
);

-- 8. Métadonnées de l'instantané
CREATE TABLE IF NOT EXISTS meta_snapshot (
    version      TEXT PRIMARY KEY,
    generated_at TEXT NOT NULL,
    counts_json  TEXT NOT NULL
);
"""

TABLES = (
    "personnes", "carriere_mandats", "moyens_et_assiduite", "hatvp_declarations",
    "hatvp_items", "actes_officiels", "simulation_retraite", "audit_et_reseau", "textes", "registre_sources",
)


def _make_writable(path: Path) -> None:
    if path.exists():
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)


def connect(path: Path = DB_PATH, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        _make_writable(path)
        conn = sqlite3.connect(path)
        conn.execute("PRAGMA journal_mode = DELETE")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path: Path = DB_PATH, reset: bool = False) -> sqlite3.Connection:
    _TEXTES.clear()
    if reset and path.exists():
        _make_writable(path)
        path.unlink()
    conn = connect(path)
    conn.executescript(SCHEMA)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()
    return conn


def audit(conn: sqlite3.Connection, type_lien: str, *, id_personne: Optional[str] = None,
          cible_type: Optional[str] = None, cible_id: Optional[str] = None,
          cible_libelle: Optional[str] = None, date_debut: Optional[str] = None,
          date_fin: Optional[str] = None, details: Optional[dict] = None,
          source_url: Optional[str] = None) -> None:
    conn.execute(
        """INSERT INTO audit_et_reseau (id_personne, type_lien, cible_type, cible_id, cible_libelle,
               date_debut, date_fin, details_json, source_url, horodatage)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (id_personne, type_lien, cible_type, cible_id, cible_libelle, date_debut, date_fin,
         json.dumps(details, ensure_ascii=False) if details else None, source_url, utc_now_iso()),
    )


# ---------------------------------------------------------------------------
# Transparence ontologique : statut de disponibilité par source
# ---------------------------------------------------------------------------
STATUTS = ("DISPONIBLE", "NON_PUBLIEE_OU_EN_COURS", "NON_APPLICABLE", "DONNEES_INSUFFISANTES",
           "SOURCE_INDISPONIBLE", "AUCUN_ACTE_RECENSE")
SOURCES_STATUT = ("an_fiche", "rne", "an_scrutins", "hatvp_declaration", "retraite_estimation", "actes_officiels")


def date_fr(d: Optional[str]) -> str:
    """'2026-12-01' -> '01/12/2026' (affichage citoyen)."""
    if not d:
        return "date inconnue"
    d = d[:10]
    return f"{d[8:10]}/{d[5:7]}/{d[0:4]}" if len(d) == 10 and d[4] == "-" else d


def set_statut(conn: sqlite3.Connection, id_personne: str, source: str, statut: str, *,
               date_donnee: Optional[str], message: str, url_source: Optional[str], details: Optional[dict] = None) -> None:
    if statut not in STATUTS:
        raise ValueError(f"statut inconnu : {statut}")
    if source not in SOURCES_STATUT:
        raise ValueError(f"source inconnue : {source}")
    row = conn.execute("SELECT statut_sources_json FROM personnes WHERE id_personne = ?", (id_personne,)).fetchone()
    if row is None:
        raise KeyError(id_personne)
    data = json.loads(row[0] or "{}")
    # message_id / url_id : renvois vers la table `textes` (dédoublonnage) ; résolus par get_statuts() et l'application
    # format compact : s = statut, d = date_donnee, m = id du message, u = id de l'URL, x = détails
    entry = {"s": statut, "d": date_donnee, "m": intern(conn, message)}
    if url_source:
        entry["u"] = intern(conn, url_source)
    if details:
        entry["x"] = details
    data[source] = entry
    conn.execute("UPDATE personnes SET statut_sources_json = ? WHERE id_personne = ?",
                 (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")), id_personne))


_TEXTES: dict = {}


def intern(conn: sqlite3.Connection, texte: str) -> int:
    """Identifiant du texte dans `textes` (créé au besoin)."""
    key = (id(conn), texte)
    if key in _TEXTES:
        return _TEXTES[key]
    row = conn.execute("SELECT id FROM textes WHERE texte = ?", (texte,)).fetchone()
    tid = row[0] if row else conn.execute("INSERT INTO textes (texte) VALUES (?)", (texte,)).lastrowid
    _TEXTES[key] = tid
    return tid


def register_source(conn: sqlite3.Connection, code: str, url: str, titre: Optional[str] = None) -> None:
    conn.execute("INSERT OR REPLACE INTO registre_sources (code, url, titre) VALUES (?,?,?)", (code, url, titre))


def get_statuts(conn: sqlite3.Connection, id_personne: str) -> dict:
    row = conn.execute("SELECT statut_sources_json FROM personnes WHERE id_personne = ?", (id_personne,)).fetchone()
    data = json.loads(row[0] or "{}") if row else {}
    return {k: developper(conn, e) for k, e in data.items()}


def developper(conn: sqlite3.Connection, e: dict) -> dict:
    """Format compact → {statut, date_donnee, message_transparence, url_source, details}."""
    def texte(i):
        r = conn.execute("SELECT texte FROM textes WHERE id = ?", (i,)).fetchone() if i else None
        return r[0] if r else None
    out = {"statut": e.get("s"), "date_donnee": e.get("d"), "message_transparence": texte(e.get("m")), "url_source": texte(e.get("u"))}
    if e.get("x"):
        out["details"] = e["x"]
    return out


def synthese_statuts(conn: sqlite3.Connection) -> dict:
    """{source: {statut: nombre}} pour le manifeste."""
    out: dict = {s: {} for s in SOURCES_STATUT}
    for (raw,) in conn.execute("SELECT statut_sources_json FROM personnes"):
        data = json.loads(raw or "{}")
        for src in SOURCES_STATUT:
            st = (data.get(src) or {}).get("s", "ABSENT_DU_PIPELINE")
            out[src][st] = out[src].get(st, 0) + 1
    return out


def table_counts(conn: sqlite3.Connection) -> dict:
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}


def seal(path: Path = DB_PATH, manifest_path: Path = MANIFEST_PATH, extra: Optional[dict] = None) -> dict:
    """Écrit meta_snapshot, compacte la base, calcule l'empreinte SHA-256 et écrit manifest.json.

    La base est ensuite passée en lecture seule (chmod 0444).
    """
    conn = connect(path)
    generated_at = utc_now_iso()
    version = generated_at.replace(":", "").replace("-", "")[:15]  # ex. 20261201T123456
    counts = table_counts(conn)
    statuts = synthese_statuts(conn)
    conn.execute("DELETE FROM meta_snapshot")
    conn.execute("INSERT INTO meta_snapshot (version, generated_at, counts_json) VALUES (?,?,?)",
                 (version, generated_at, json.dumps(counts, ensure_ascii=False)))
    conn.commit()
    conn.execute("PRAGMA page_size = 8192")  # pages de 8 Kio : fichier plus compact (mesuré)
    conn.execute("VACUUM")
    conn.close()

    digest = sha256_file(path)
    manifest = {
        "name": "observatoire.db",
        "schema_version": SCHEMA_VERSION,
        "version": version,
        "generated_at": generated_at,
        "size_bytes": path.stat().st_size,
        "sha256": digest,
        "counts": counts,
        "statut_sources": statuts,
        "integrity_note": "Empreinte SHA-256 d'intégrité. Signature à clé (Ed25519/minisign) prévue avec la chaîne de publication.",
    }
    if extra:
        manifest.update(extra)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(path, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    log.info("base scellée : %s (sha256=%s…)", path, digest[:16])
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--init", action="store_true", help="(re)crée une base vide")
    ap.add_argument("--seal", action="store_true", help="scelle la base (meta_snapshot + manifest.json)")
    ap.add_argument("--db", type=Path, default=DB_PATH)
    args = ap.parse_args()
    setup_logging()
    if args.init:
        init_db(args.db, reset=True).close()
        log.info("base initialisée : %s", args.db)
    if args.seal:
        seal(args.db, args.db.parent / "manifest.json")
    if not (args.init or args.seal):
        ap.print_help()


if __name__ == "__main__":
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    main()
