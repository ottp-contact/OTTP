# OTTP — Observatoire de la Transparence et des Trajectoires Politiques

## Cahier des charges — V3.1 (résumé)

### 1. Finalité

Rendre lisibles, vérifiables et comparables les **trajectoires politiques** (mandats, cumuls, fonctions
gouvernementales) et les **moyens publics** associés aux élus français, à partir **exclusivement de
l'Open Data public officiel**. L'outil n'émet aucun jugement : il expose des faits sourcés et, de façon
strictement séparée, des simulations pédagogiques explicitement étiquetées comme telles.

### 2. Principe cardinal : la Double Vue étanche

| | **VUE A — Faits & Sources Officielles** | **VUE B — Simulateur pédagogique** |
|---|---|---|
| Nature | Données publiées par une autorité publique | Estimations calculées par l'OTTP |
| Contenu | Identité, mandats, dates, fonctions, déclarations HATVP, actes officiels | Indemnités nettes cumulées estimées, projection retraite, comparaison au coût de la vie (curseurs INSEE) |
| Exigence | **Chaque chiffre est relié à une URL officielle** (AN, Sénat, data.gouv.fr/RNE, HATVP, Légifrance) | Chaque paramètre affiché avec sa référence légale (`config/baremes.json`) ou statistique (`config/cout_vie_insee.json`) et un niveau de confiance |
| Interaction | Lecture seule | Curseurs (loyer Paris/Province, panier de consommation, fiscalité indicative) |
| Étiquetage | « Source : … » + lien | Bandeau permanent « Estimation pédagogique — non opposable » |

**Étanchéité** : aucune valeur calculée en Vue B ne peut apparaître en Vue A. Côté données, les
estimations sont stockées dans des colonnes suffixées `_estime(e)` ou dans `simulation_retraite`, jamais
dans les colonnes factuelles.

### 3. Sources autorisées (liste fermée)

| Producteur | Jeu de données | Usage |
|---|---|---|
| Assemblée nationale | `data.assemblee-nationale.fr` — AMO10 (députés en exercice), AMO30 (historique acteurs/mandats/organes depuis 1997) | Identité, mandats AN/Sénat/Gouvernement |
| Sénat | `data.senat.fr` | Mandats sénatoriaux (sprint ultérieur) |
| Ministère de l'Intérieur / data.gouv.fr | Répertoire National des Élus (RNE) | Mandats locaux et européens en cours |
| HATVP | `hatvp.fr/open-data` | Déclarations d'intérêts et de patrimoine |
| IGN / Etalab | `geo.api.gouv.fr` (populations légales INSEE) | Strates démographiques des barèmes locaux |
| Légifrance | Textes de référence (ordonnance 58-1210, CGCT…) | Références légales des barèmes |
| INSEE | Statistiques publiques | Référentiels du simulateur Vue B |

Aucune source privée, aucun scraping de presse, aucune donnée déclarative non publique.

### 4. Architecture hybride découplée

```
etl-python/   →  observatoire.db (SQLite, lecture seule) + manifest.json (SHA-256 + horodatage)
app/          →  React + TypeScript + Tailwind
                 ├─ Web statique : Cloudflare Pages + SQLite WASM (sql.js)
                 └─ Desktop souverain : Tauri v2 (base embarquée, hors-ligne)
```

Le client ne fait **aucun appel réseau vers des tiers** : il ne lit que `observatoire.db`, dont il vérifie
l'empreinte SHA-256 contre `manifest.json`.

### 5. Modèle de données (SQLite)

| Table | Contenu |
|---|---|
| `personnes` | Identité, URL de fiche officielle, URL HATVP, identifiants AN/RNE |
| `carriere_mandats` | Mandats chronologiques, source + URL, `est_cumul_mandat`, `indemnite_mensuelle_estimee`, `cumul_periode_estime` |
| `moyens_et_assiduite` | Moyens matériels (AFM, crédits collaborateurs) et indicateurs d'activité |
| `hatvp_declarations` / `hatvp_items` | Déclarations HATVP et leurs lignes |
| `actes_officiels` | Actes JO / Légifrance liés à une personne |
| `simulation_retraite` | Projections pédagogiques (Vue B uniquement) |
| `audit_et_reseau` | Traçabilité des liens entre personnes/organes, journal d'audit |
| `meta_snapshot` | Version, date de génération, volumétrie |

### 6. Transparence ontologique (Sprint 2)

- Aucune donnée manquante n'est masquée ni affichée comme `0 €` / `0 %` : `0` mesuré ≠ `NULL` (non disponible,
  non publié, non applicable).
- Chaque personne porte `statut_sources_json` : pour chaque source (`an_fiche`, `rne`, `an_scrutins`,
  `hatvp_declaration`, `retraite_estimation`, `actes_officiels`) un `statut`, une `date_donnee`, un
  `message_transparence` factuel et neutre, et une `url_source` directe. Synthèse dans `manifest.json`.

### 7. Feuille de route

| Sprint | Périmètre |
|---|---|
| 1 — Socle & ETL Carrières | Barèmes, schéma, moissonnage députés (AN) + RNE, carrières, cumuls, estimations |
| **2 — HATVP, assiduité, retraite, actes** | Historique HATVP, scrutins publics, moyens AN, simulateur multi-régimes, décisions du Conseil constitutionnel, audit, graphe |
| **3 — Interface Double Vue** | Application `app/` (Web statique sql.js + Desktop Tauri v2), explorateur, fiche Double Vue, export PNG vérifié |
| **4 — Exhaustivité & pédagogie** | AN (actuels + anciens), Sénat, Parlement européen, Gouvernement ; mandats déclarés HATVP ; détail de chaque calcul ; retraite détaillée par régime ; impression A4 ; référentiel SMIC |
| 5 | Moyens des sénateurs et eurodéputés, actes JO (nominations), activité en commission |

### 8. Limites connues

- Historique AN Open Data (AMO30) : mandats **depuis 1997** uniquement.
- RNE : **instantané des mandats en cours** ; mandats locaux passés non publiés.
- Mandats européens passés absents des jeux AN/RNE.
- HATVP : seules les déclarations publiées dans l'Open Data figurent (pour les députés actuels, essentiellement
  depuis 2024) ; les DSP des parlementaires sont consultables en préfecture et jamais publiées en ligne.
- Participation : scrutins publics uniquement (ni commissions, ni circonscription) ; la présidence de séance
  apparaît « non-votant ».
- Barèmes : la loi n° 2025-1249 (statut de l'élu local) et le décret n° 2026-380 ont modifié les indemnités des
  présidents/vice-présidents de département, région et EPCI à compter du 24/12/2025 ; ces taux ne sont pas encore
  intégrés (valeurs `NULL`). Les valeurs `"confiance": "a_verifier"` restent à recouper.
- Retraite : estimation des seuls droits liés aux mandats visibles ; carrière privée, règles antérieures à 2018,
  rachats et bonifications non modélisés ; valeurs d'annuité du Sénat approximées.
- Sanctions disciplinaires internes de l'AN : pas de jeu Open Data structuré, non recensées.
- `manifest.json` contient une empreinte SHA-256, pas une signature à clé.
