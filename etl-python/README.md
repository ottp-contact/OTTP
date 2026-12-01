# OTTP — pipeline ETL (`etl-python/`)

Moissonne uniquement l'Open Data public officiel et compile `output/observatoire.db` (SQLite, lecture
seule) + `output/manifest.json` (SHA-256, horodatage, volumétrie, synthèse `statut_sources`, audit),
`output/graph.json` et `output/audit_report.json`. Voir [`../SPECIFICATIONS.md`](../SPECIFICATIONS.md).

## Installation

```bash
python3 -m venv ../.venv && ../.venv/bin/pip install -r requirements.txt
```

Cible : Python 3.11+. Le code reste compatible 3.9 (testé sous 3.9.6).

## Exécution

```bash
for s in 01_sync_personnes 02_build_career 03_parse_hatvp 04_calc_moyens 05_fetch_actes 06_sim_retraite; do
  python scripts/$s.py --limit 25 || break   # retirer --limit pour l'ensemble des députés
done
python scripts/07_audit_and_graph.py && python scripts/08_export_snapshot.py --check-http
```

| Étape | Rôle | Sources |
|---|---|---|
| `institutions.py` | Chargeurs AN (AMO30/AMO10), Sénat (data.senat.fr), Parlement européen (data.europarl.europa.eu) et fusion d'identités | — |
| `01_sync_personnes.py` | **Toutes les personnalités** (AN depuis 1997, Sénat, eurodéputés français depuis 1979, Gouvernement), en exercice et anciennes → `personnes` | AN, Sénat, PE, RNE |
| `02_build_career.py` | Mandats de toutes les sources + mandats déclarés à la HATVP (`<mandatElectifDto>`), dédoublonnage par priorité de source, cumuls, écrêtement, détail de calcul par période (`detail_calcul`) | AN, Sénat, PE, RNE, HATVP, geo.api.gouv.fr |
| `03_parse_hatvp.py` | **Historique complet** des déclarations publiées (DIA, DIAM, DI, DIM…, tous mandats), rang chronologique, items, synthèse | HATVP `liste.csv`, `declarations.xml` (flux `iterparse`), fichiers individuels |
| `04_calc_moyens.py` | Participation aux scrutins publics (L17), indemnités, DFP, crédit collaborateurs | AN scrutins, fiche AN n° 7 |
| `05_fetch_actes.py` | Décisions du Conseil constitutionnel nommant le député | DILA CONSTIT → Légifrance |
| `06_sim_retraite.py` | Simulateur retraite multi-régimes (Vue B) | Règlement caisse AN, Sénat, statut PE, IRCANTEC, LFSS 2026 |
| `07_audit_and_graph.py` | Règles de transparence (bloquant) + graphe factuel | — |
| `08_export_snapshot.py` | URL officielles à 100 %, `--check-http`, scellement | — |

Options : `--limit N`, `--refresh` (ignore le cache `cache/`).

## Transparence ontologique

- **`NULL` ≠ `0`** : une valeur inconnue, non publiée ou non applicable est `NULL`, jamais `0`.
  `0` n'est stocké que s'il est mesuré ou déclaré (ex. rémunération « 0 » déclarée à la HATVP).
  L'étape 07 échoue si une valeur non nulle accompagne un statut autre que `DISPONIBLE`.
- **`personnes.statut_sources_json`** : pour `an_fiche`, `rne`, `an_scrutins`, `hatvp_declaration`,
  `retraite_estimation` (et `actes_officiels`) → `statut`, `date_donnee`, `message_transparence`, `url_source`.
  Statuts : `DISPONIBLE`, `NON_PUBLIEE_OU_EN_COURS`, `NON_APPLICABLE`, `DONNEES_INSUFFISANTES`,
  `SOURCE_INDISPONIBLE` (+ `AUCUN_ACTE_RECENSE` pour les actes). Synthèse dans `manifest.json`.
- **Indemnités** : `carriere_mandats.indemnite_statut` ∈ `ESTIMEE | PARTIELLE | NON_DISPONIBLE | NON_APPLICABLE` ;
  aucun cumul n'est calculé si le barème est inconnu sur une partie de la période.
- **Actes** : une décision n'est rattachée que si le député y est **nommé** (et, pour le contentieux électoral,
  dans sa circonscription) ; la relation est « mentionné », jamais « sanctionné ».
- **Tiers** : les rubriques HATVP « conjoint » et « collaborateurs » ne sont pas importées.

## Référentiel étalon SMIC

`config/referentiel_smic.json` : salarié(e) au SMIC à temps plein (montants officiels 2026, carrière de 43 ans /
172 trimestres, retraite CNAV + Agirc-Arrco à taux plein à 64 ans). Utilisé par l'application (fiche `REF:SMIC`).

## Tests

```bash
python -m pytest -q tests
```

## Limites

Voir la section 8 de `SPECIFICATIONS.md`.
