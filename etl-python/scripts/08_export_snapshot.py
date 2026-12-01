"""Étape 08 — Validation finale, export et scellement de observatoire.db.

Contrôles :
  * 100 % des personnes ont une URL de fiche officielle (domaine public autorisé, HTTPS) ;
  * 100 % des mandats, déclarations HATVP, actes, indicateurs et simulations ont une URL de source officielle ;
  * l'audit de l'étape 07 ne relève aucune violation des règles de transparence ;
  * (option --check-http) chaque URL de fiche répond HTTP 200.
Puis écrit `meta_snapshot`, `manifest.json` (SHA-256, horodatage, synthèse `statut_sources`, audit) et passe
la base en lecture seule.

Usage :
    python scripts/08_export_snapshot.py [--check-http] [--no-seal]
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Tuple

import database
from common import OUTPUT_DIR, is_official_url, load_config, log, session, setup_logging


def check_http(urls: List[str], workers: int = 8) -> Dict[str, int]:
    def probe(u: str) -> Tuple[str, int]:
        try:
            r = session().get(u, timeout=30, allow_redirects=True, stream=True)
            r.close()
            return u, r.status_code
        except Exception:  # noqa: BLE001
            return u, 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return dict(ex.map(probe, urls))


def validate(check_http_urls: bool) -> dict:
    conn = database.connect()
    report: dict = {}

    pers = conn.execute("SELECT p.id_personne, p.url_fiche_officielle, COALESCE(p.source_url, r.url) AS source_url, p.url_hatvp "
                        "FROM personnes p LEFT JOIN registre_sources r ON r.code = p.source").fetchall()
    bad_fiche = [p["id_personne"] for p in pers if not is_official_url(p["url_fiche_officielle"])]
    bad_src = [p["id_personne"] for p in pers if not is_official_url(p["source_url"])]
    bad_hatvp = [p["id_personne"] for p in pers if p["url_hatvp"] and not is_official_url(p["url_hatvp"])]
    report["personnes"] = {
        "total": len(pers),
        "url_fiche_officielle_valides": len(pers) - len(bad_fiche),
        "source_url_valides": len(pers) - len(bad_src),
        "url_hatvp_renseignees": sum(1 for p in pers if p["url_hatvp"]),
        "invalides": sorted(set(bad_fiche + bad_src + bad_hatvp)),
    }

    refs = {k: v["url"] for k, v in load_config("baremes.json")["references_legales"].items()}
    mand = conn.execute("SELECT m.id_mandat, COALESCE(m.source_url, r.url) AS source_url, m.bareme_reference "
                        "FROM carriere_mandats m LEFT JOIN registre_sources r ON r.code = m.source").fetchall()
    bad_m = [m["id_mandat"] for m in mand if not is_official_url(m["source_url"])]
    bad_ref = [m["id_mandat"] for m in mand if m["bareme_reference"] and not is_official_url(refs.get(m["bareme_reference"]))]
    report["carriere_mandats"] = {
        "total": len(mand),
        "source_url_valides": len(mand) - len(bad_m),
        "bareme_reference_url_valides": len(mand) - len(bad_ref),
        "invalides": sorted(set(bad_m + bad_ref)),
    }

    autres = {
        "hatvp_declarations": "SELECT id_declaration, url_fiche_hatvp, source_url FROM hatvp_declarations",
        "actes_officiels": "SELECT id_acte, url_officielle, source_url FROM actes_officiels",
        "moyens_et_assiduite": "SELECT m.id, COALESCE(m.source_url, r.url), COALESCE(m.source_url, r.url) FROM moyens_et_assiduite m "
                               "LEFT JOIN registre_sources r ON r.code = m.source",
        "simulation_retraite": "SELECT id, bareme_reference, bareme_reference FROM simulation_retraite WHERE statut = 'ESTIMEE'",
    }
    for table, q in autres.items():
        rows = conn.execute(q).fetchall()
        if table == "simulation_retraite":  # URL = texte de référence (references_legales)
            rows = [(r[0], refs.get(r[1]), refs.get(r[1])) for r in rows]
        bad = [r[0] for r in rows if not (is_official_url(r[1]) and is_official_url(r[2]))]
        report[table] = {"total": len(rows), "url_valides": len(rows) - len(bad), "invalides": bad[:50]}

    audit_path = OUTPUT_DIR / "audit_report.json"
    if audit_path.exists():
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        report["audit_07"] = {"violations": audit.get("violations", {}), "graphe": audit.get("graphe"),
                              "invalides": [k for k, v in audit.get("violations", {}).items() if v]}
    else:
        report["audit_07"] = {"invalides": ["audit_report.json absent : exécuter 07_audit_and_graph.py"]}

    if check_http_urls:
        protegees = [p["url_fiche_officielle"] for p in pers if "europarl.europa.eu" in p["url_fiche_officielle"]]
        urls = sorted({p["url_fiche_officielle"] for p in pers} - set(protegees))
        log.info("vérification HTTP de %d fiches officielles (%d fiches europarl.europa.eu protégées contre les "
                 "accès automatisés : format vérifié uniquement)…", len(urls), len(protegees))
        status = check_http(urls)
        ko = {u: s for u, s in status.items() if s != 200}
        report["http_fiches"] = {"verifiees": len(status), "ok_200": len(status) - len(ko), "echecs": ko,
                                 "non_verifiables_anti_robot": len(protegees)}
    conn.close()

    ok = (all(not v.get("invalides") for v in report.values() if isinstance(v, dict))
          and (not check_http_urls or not report["http_fiches"]["echecs"]))
    report["valide"] = ok
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check-http", action="store_true", help="vérifier que chaque fiche officielle répond HTTP 200")
    ap.add_argument("--no-seal", action="store_true", help="ne pas sceller la base")
    args = ap.parse_args()
    setup_logging()

    report = validate(args.check_http)
    p, m = report["personnes"], report["carriere_mandats"]
    log.info("personnes : %d/%d URL de fiche officielle valides (%.1f %%), %d URL HATVP",
             p["url_fiche_officielle_valides"], p["total"], 100 * p["url_fiche_officielle_valides"] / max(1, p["total"]),
             p["url_hatvp_renseignees"])
    log.info("mandats   : %d/%d URL de source officielle valides", m["source_url_valides"], m["total"])
    if "http_fiches" in report:
        h = report["http_fiches"]
        log.info("HTTP      : %d/%d fiches répondent 200", h["ok_200"], h["verifiees"])
        for u, s in list(h["echecs"].items())[:20]:
            log.error("  %s -> %s", u, s)
    if not report["valide"]:
        log.error("VALIDATION ÉCHOUÉE : %s", {k: v.get("invalides") for k, v in report.items() if isinstance(v, dict) and v.get("invalides")})
        sys.exit(1)
    log.info("validation OK")
    if not args.no_seal:
        extra = {"validation": {k: v for k, v in report.items() if k != "http_fiches"}}
        if "http_fiches" in report:
            extra["validation"]["http_fiches"] = {k: v for k, v in report["http_fiches"].items() if k != "echecs"}
        manifest = database.seal(extra=extra)
        log.info("manifest : version %s, sha256 %s", manifest["version"], manifest["sha256"])


if __name__ == "__main__":
    main()
