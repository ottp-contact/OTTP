// Copie le snapshot scellé de l'ETL dans public/data et vérifie son empreinte SHA-256.
import { createHash } from "node:crypto";
import { copyFileSync, existsSync, mkdirSync, readFileSync, rmSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const app = resolve(here, "..");
const etl = resolve(app, "../etl-python");
const out = join(app, "public/data");
mkdirSync(out, { recursive: true });

const files = [
  [join(etl, "output/observatoire.db"), "observatoire.db"],
  [join(etl, "output/manifest.json"), "manifest.json"],
  [join(etl, "config/baremes.json"), "baremes.json"],
  [join(etl, "config/cout_vie_insee.json"), "cout_vie_insee.json"],
  [join(etl, "config/referentiel_smic.json"), "referentiel_smic.json"],
];
for (const [src, name] of files) {
  if (!existsSync(src)) {
    if (existsSync(join(out, name))) { console.warn(`[sync-data] ${src} absent : copie existante conservée`); continue; }
    console.error(`[sync-data] fichier manquant : ${src} — exécuter le pipeline etl-python`); process.exit(1);
  }
  const dst = join(out, name);
  if (!existsSync(dst) || statSync(dst).mtimeMs < statSync(src).mtimeMs || statSync(dst).size !== statSync(src).size) {
    if (existsSync(dst)) rmSync(dst, { force: true }); // la base scellée est en lecture seule (0444)
    copyFileSync(src, dst);
  }
}
const manifest = JSON.parse(readFileSync(join(out, "manifest.json"), "utf8"));
const digest = createHash("sha256").update(readFileSync(join(out, "observatoire.db"))).digest("hex");
if (digest !== manifest.sha256) {
  console.error(`[sync-data] EMPREINTE INVALIDE : ${digest} ≠ manifest ${manifest.sha256}`); process.exit(1);
}
console.log(`[sync-data] snapshot ${manifest.version} vérifié (sha256 ${digest.slice(0, 8)}…, ${(statSync(join(out, "observatoire.db")).size / 1e6).toFixed(1)} Mo)`);
