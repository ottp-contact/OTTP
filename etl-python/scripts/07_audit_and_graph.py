"""Étape 07 — Audit de cohérence et graphe relationnel factuel.

Audit (bloquant si une règle de transparence est violée) :
  * chaque personne porte un statut pour chaque source de `statut_sources_json` ;
  * aucun indicateur non disponible n'est stocké comme 0 (NULL obligatoire) ;
  * aucun cumul d'indemnités affiché quand le barème est inconnu sur une partie de la période ;
  * Vue A / Vue B : les estimations sont marquées (`est_estimation`, colonnes *_estime*, simulation_retraite) ;
  * historique HATVP complet et ordonné (rang chronologique contigu 1..n).

Graphe (output/graph.json + audit_et_reseau type 'graphe_lien') — liens strictement factuels et sourcés :
  * personne → groupe politique (AN) ; personne → suppléant (AN) ;
  * personnes partageant un même territoire de mandat local en cours (RNE) ;
  * personnes déclarant un même organisme (HATVP : fonctions dirigeantes, activités de conseil), limité aux
    organismes partagés par 2 à 8 personnes (au-delà le lien n'est pas discriminant). Les participations
    financières (actions cotées…) ne créent pas de lien.
  Aucune donnée de tiers non élus (conjoints, collaborateurs) n'est utilisée.

Usage :
    python scripts/07_audit_and_graph.py
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from itertools import combinations
from typing import Dict, List

import database
from common import OUTPUT_DIR, log, norm_name, setup_logging, utc_now_iso

ORGANISMES_GENERIQUES = {"", "ASSEMBLEE NATIONALE", "NEANT", "SENAT", "ETAT", "EDUCATION NATIONALE", "AUTO ENTREPRENEUR",
                         "AUTOENTREPRENEUR", "MICRO ENTREPRISE", "MICRO ENTREPRENEUR", "ENTREPRISE INDIVIDUELLE", "GAEC",
                         "EARL", "SCI", "SARL", "SAS", "SASU", "EURL", "PROFESSION LIBERALE", "LIBERAL", "INDEPENDANT"}


def audit_regles(conn) -> Dict[str, list]:
    pb: Dict[str, list] = defaultdict(list)
    for r in conn.execute("SELECT id_personne, statut_sources_json FROM personnes"):
        data = json.loads(r[1] or "{}")
        manquants = [s for s in database.SOURCES_STATUT if s not in data]
        if manquants:
            pb["statut_manquant"].append({"id_personne": r[0], "sources": manquants})
        for src, e in data.items():
            if not e.get("m") or e.get("s") not in database.STATUTS:
                pb["statut_invalide"].append({"id_personne": r[0], "source": src})
    for r in conn.execute("SELECT id_personne, indicateur, valeur, statut FROM moyens_et_assiduite "
                          "WHERE statut != 'DISPONIBLE' AND valeur IS NOT NULL"):
        pb["valeur_non_nulle_sans_donnee"].append(dict(r))
    for r in conn.execute("SELECT id_mandat FROM carriere_mandats WHERE indemnite_statut != 'ESTIMEE' "
                          "AND (cumul_periode_estime IS NOT NULL OR ecretement_estime IS NOT NULL)"):
        pb["cumul_sans_bareme"].append(r[0])
    for r in conn.execute("SELECT id_mandat FROM carriere_mandats WHERE indemnite_statut IS NULL"):
        pb["indemnite_statut_absent"].append(r[0])
    for r in conn.execute("SELECT id_personne, GROUP_CONCAT(rang_chronologique) FROM hatvp_declarations GROUP BY 1"):  # rangs
        rangs = sorted(int(x) for x in (r[1] or "").split(",") if x)
        if rangs != list(range(1, len(rangs) + 1)):
            pb["hatvp_rang_non_contigu"].append(r[0])
    for r in conn.execute("SELECT id_item FROM hatvp_items WHERE montant_statut != 'DECLARE' AND montant IS NOT NULL"):  # noqa
        pb["hatvp_montant_sans_statut"].append(r[0])
    for r in conn.execute("SELECT id_personne, regime FROM simulation_retraite WHERE statut != 'ESTIMEE' "
                          "AND pension_brute_mensuelle_estimee IS NOT NULL"):
        pb["retraite_valeur_sans_estimation"].append(dict(r))
    return dict(pb)


def graphe(conn) -> dict:
    nodes, edges = {}, []
    pers = {r["id_personne"]: dict(r) for r in conn.execute(
        "SELECT id_personne, nom, prenom, groupe_politique, groupe_politique_abrege, url_fiche_officielle FROM personnes")}
    for pid, p in pers.items():
        nodes[pid] = {"id": pid, "type": "personne", "label": f"{p['prenom']} {p['nom']}", "url": p["url_fiche_officielle"]}
        if p["groupe_politique"]:
            gid = "GP:" + (p["groupe_politique_abrege"] or p["groupe_politique"])
            nodes.setdefault(gid, {"id": gid, "type": "groupe_politique", "label": p["groupe_politique"]})
            edges.append({"source": pid, "target": gid, "type": "membre_groupe", "source_url": p["url_fiche_officielle"]})
    for r in conn.execute("SELECT id_personne, cible_id, source_url FROM audit_et_reseau WHERE type_lien = 'suppleant'"):
        sid = "AN:" + r["cible_id"]
        nodes.setdefault(sid, {"id": sid, "type": "suppleant", "label": r["cible_id"], "url": r["source_url"]})
        edges.append({"source": r["id_personne"], "target": sid, "type": "suppleant", "source_url": r["source_url"]})

    def co_liens(rows, type_lien):
        groupes = defaultdict(set)
        urls = {}
        for pid, key, label, url in rows:
            if key:
                groupes[key].add(pid)
                urls[key] = (label, url)
        n = 0
        for key, ps in groupes.items():
            if len(ps) < 2 or len(ps) > 8:  # au-delà : lien non discriminant (parti, SDIS, grande mutuelle…)
                continue
            label, url = urls[key]
            for a, b in combinations(sorted(ps), 2):
                edges.append({"source": a, "target": b, "type": type_lien, "via": label, "source_url": url})
                n += 1
        return n

    territoires = [(r[0], f"{r[1]}:{r[2]}", r[3], r[4]) for r in conn.execute(
        "SELECT id_personne, type_mandat, territoire_code, territoire_libelle, source_url FROM carriere_mandats "
        "WHERE niveau = 'local' AND en_cours = 1 AND territoire_code IS NOT NULL")]
    n_terr = co_liens(territoires, "meme_territoire_mandat_local")
    orgs = []
    for r in conn.execute(
            "SELECT d.id_personne, i.organisme, i.description, i.rubrique, d.url_fiche_hatvp FROM hatvp_items i "
            "JOIN hatvp_declarations d ON d.rowid = i.id_decl WHERE i.rubrique IN "
            "('fonctions_dirigeantes','activites_conseil')"):  # participations en bourse exclues : non relationnelles
        label = r[1]
        key = norm_name(label)
        if key and key not in ORGANISMES_GENERIQUES and len(key) > 3:
            orgs.append((r[0], key, label, r[4]))
    n_org = co_liens(orgs, "meme_organisme_declare_hatvp")
    return {"generated_at": utc_now_iso(), "nodes": list(nodes.values()), "edges": edges,
            "stats": {"noeuds": len(nodes), "liens": len(edges), "liens_territoire": n_terr, "liens_organisme": n_org},
            "avertissement": "Un lien indique un fait public partagé (même groupe, même territoire, même organisme "
                             "déclaré). Il ne qualifie aucune relation personnelle ni aucun conflit d'intérêts."}


def run() -> dict:
    conn = database.connect()
    pb = audit_regles(conn)
    g = graphe(conn)
    conn.execute("DELETE FROM audit_et_reseau WHERE type_lien IN ('graphe_lien', 'audit_qualite')")
    for e in g["edges"]:
        if e["type"] in ("meme_territoire_mandat_local", "meme_organisme_declare_hatvp"):
            database.audit(conn, "graphe_lien", id_personne=e["source"], cible_type="personne", cible_id=e["target"],
                           cible_libelle=e.get("via"), details={"type": e["type"]}, source_url=e["source_url"])
    rapport = {"generated_at": utc_now_iso(), "violations": {k: len(v) for k, v in pb.items()}, "details": pb,
               "graphe": g["stats"],
               "alertes_incompatibilite_potentielle": conn.execute(
                   "SELECT COUNT(*) FROM audit_et_reseau WHERE type_lien = 'alerte_incompatibilite_potentielle'").fetchone()[0]}
    database.audit(conn, "audit_qualite", details={k: v for k, v in rapport.items() if k != "details"})
    conn.commit()
    conn.close()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "graph.json").write_text(json.dumps(g, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUTPUT_DIR / "audit_report.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("audit : violations %s ; graphe %s", rapport["violations"] or "aucune", g["stats"])
    return rapport


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.parse_args()
    setup_logging()
    rapport = run()
    if rapport["violations"]:
        log.error("RÈGLES DE TRANSPARENCE VIOLÉES — voir output/audit_report.json")
        sys.exit(1)


if __name__ == "__main__":
    main()
