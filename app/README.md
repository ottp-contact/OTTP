# OTTP — application client (`app/`)

React 18 + TypeScript + Vite + Tailwind. Un seul build statique sert deux cibles :

| Cible | Fonctionnement |
|---|---|
| **Web statique** (Cloudflare Pages) | `dist/` publié tel quel ; la base est lue dans le navigateur par **sql.js** (SQLite WebAssembly) |
| **Desktop souverain** (Tauri v2) | `src-tauri/` embarque le même `dist/` (base + manifeste compris) ; aucune permission système, aucun plugin réseau |

Aucun serveur d'API : `src/lib/db.ts` télécharge `data/observatoire.db`, recalcule son **SHA-256** et le compare à
`data/manifest.json` avant tout affichage (une base altérée n'est jamais montrée).

## Commandes

```bash
npm install
npm run sync-data   # copie etl-python/output/{observatoire.db,manifest.json} + config/*.json → public/data (empreinte vérifiée)
npm run dev         # http://localhost:5173
npm run build       # sync-data + tsc + vite build → dist/
npm run preview     # http://localhost:4173
npx tauri build     # application Desktop (Rust requis) ; `npx tauri build --debug --no-bundle` pour un test rapide
```

Déploiement Cloudflare Pages : publier `dist/` (commande de build `npm run build`, après exécution du pipeline
`etl-python`). `public/_headers` fixe les en-têtes de sécurité. La base fait ~18 Mo (limite Pages : 25 Mo par fichier).

## Structure

- `src/lib/db.ts` — accès aux données unifié (sql.js), vérification d'intégrité, requêtes.
- `src/lib/calc.ts` — calculs dérivés (moyens annuels, cumul, âge légal, simulateur Vue B).
- `src/components/TrustBanner.tsx` — bandeau de confiance + tiroir « Méthodologie, Sources & Limites ».
- `src/components/Badges.tsx` — `TransparencyBadge` (jamais « 0 » pour une donnée absente), `SourceBadge` (tiroir de preuve).
- `src/pages/Explorer.tsx` — recherche plein texte, filtres, tris.
- `src/pages/ProfileDetail.tsx` + `src/components/profile/*` — fiche Double Vue, 4 KPIs, 5 onglets.
- `src/components/VerifiedCardExport.tsx` — carte PNG 2400×1350 avec QR codes (AN, HATVP), générée localement.

## Règles d'affichage

- **Vue A** : faits publiés et barèmes légaux ; chaque chiffre a un badge « § source ».
- **Vue B** : estimations (indemnités nettes cumulées, retraite, budget INSEE) sous bandeau permanent, badge « ≈ calcul ».
- Une valeur `NULL` ou une source `NON_PUBLIEE_OU_EN_COURS` / `DONNEES_INSUFFISANTES` s'affiche avec le
  `message_transparence` et la `date_donnee` de `statut_sources_json`, jamais comme `0 €` ou `0 %`.
- Actes : un député peut être « mentionné » dans une décision ; l'interface ne le qualifie jamais de « sanctionné ».
