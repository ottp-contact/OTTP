/**
 * Couche d'accès aux données unifiée — 100 % locale, sans serveur d'API.
 *
 * Web (Cloudflare Pages) comme Desktop (Tauri v2) : la base SQLite scellée `data/observatoire.db` est chargée
 * dans sql.js (SQLite compilé en WebAssembly). Son empreinte SHA-256 est vérifiée contre `data/manifest.json`
 * avant toute lecture : une base altérée n'est jamais affichée.
 */
import initSqlJs, { type Database, type SqlValue } from "sql.js";
import wasmUrl from "sql.js/dist/sql-wasm.wasm?url";
import type {
  Acte, Baremes, CoutVie, DeputeSummary, HatvpDeclaration, HatvpItem, Manifest, Mandat, Moyen, Profile,
  Retraite, StatutSource, StatutSources, SourceKey, GraphLink, Alerte, Institution, ReferentielSmic,
} from "./types";

export interface Snapshot {
  db: Database;
  manifest: Manifest;
  baremes: Baremes;
  coutVie: CoutVie;
  smic: ReferentielSmic;
  sha256Verifie: string;
  mode: "web" | "desktop";
}

const DATA = "./data/";

async function sha256Hex(buf: ArrayBuffer): Promise<string> {
  const h = await crypto.subtle.digest("SHA-256", buf);
  return [...new Uint8Array(h)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function getJson<T>(name: string): Promise<T> {
  const r = await fetch(DATA + name, { cache: "no-cache" });
  if (!r.ok) throw new Error(`${name} introuvable (${r.status})`);
  return r.json() as Promise<T>;
}

export function isDesktop(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

let snapshotPromise: Promise<Snapshot> | null = null;

export function loadSnapshot(): Promise<Snapshot> {
  if (!snapshotPromise) {
    snapshotPromise = (async () => {
      const [manifest, baremes, coutVie, smic, SQL, dbBuf] = await Promise.all([
        getJson<Manifest>("manifest.json"),
        getJson<Baremes>("baremes.json"),
        getJson<CoutVie>("cout_vie_insee.json"),
        getJson<ReferentielSmic>("referentiel_smic.json"),
        initSqlJs({ locateFile: () => wasmUrl }),
        fetch(DATA + "observatoire.db").then((r) => {
          if (!r.ok) throw new Error(`observatoire.db introuvable (${r.status})`);
          return r.arrayBuffer();
        }),
      ]);
      const t0 = performance.now();
      const digest = await sha256Hex(dbBuf);
      console.debug(`[ottp] SHA-256 vérifié en ${Math.round(performance.now() - t0)} ms`);
      if (digest !== manifest.sha256) {
        throw new Error(`Empreinte SHA-256 invalide : la base (${digest.slice(0, 8)}…) ne correspond pas au manifeste (${manifest.sha256.slice(0, 8)}…).`);
      }
      const t1 = performance.now();
      const db = new SQL.Database(new Uint8Array(dbBuf));
      console.debug(`[ottp] base ouverte en ${Math.round(performance.now() - t1)} ms (snapshot prêt à ${Math.round(performance.now())} ms)`);
      return { db, manifest, baremes, coutVie, smic, sha256Verifie: digest, mode: isDesktop() ? "desktop" : "web" };
    })();
  }
  return snapshotPromise;
}

// ---------------------------------------------------------------------------
function all<T>(db: Database, sql: string, params: SqlValue[] = []): T[] {
  const stmt = db.prepare(sql);
  stmt.bind(params);
  const rows: T[] = [];
  while (stmt.step()) rows.push(stmt.getAsObject() as T);
  stmt.free();
  return rows;
}

function one<T>(db: Database, sql: string, params: SqlValue[] = []): T | undefined {
  return all<T>(db, sql, params)[0];
}

export function parseJson<T>(raw: unknown, fallback: T): T {
  if (typeof raw !== "string" || !raw) return fallback;
  try { return JSON.parse(raw) as T; } catch { return fallback; }
}

// ---------------------------------------------------------------------------
// Schéma compacté (v6) : textes dédoublonnés, registre des sources, URLs implicites.
// ---------------------------------------------------------------------------
interface Dictionnaires { textes: Map<number, string>; registre: Map<string, string> }
const dicos = new WeakMap<Database, Dictionnaires>();

function dictionnaires(s: Snapshot): Dictionnaires {
  let d = dicos.get(s.db);
  if (!d) {
    const t0 = performance.now();
    const textes = new Map<number, string>();
    const r1 = s.db.exec("SELECT id, texte FROM textes")[0];
    r1?.values.forEach(([id, t]) => textes.set(Number(id), String(t)));
    const registre = new Map<string, string>();
    s.db.exec("SELECT code, url FROM registre_sources")[0]?.values.forEach(([c, u]) => registre.set(String(c), String(u)));
    d = { textes, registre };
    dicos.set(s.db, d);
    console.debug(`[ottp] dictionnaires : ${textes.size} textes, ${registre.size} sources en ${Math.round(performance.now() - t0)} ms`);
  }
  return d;
}

/** Code (registre_sources, references_legales de baremes.json), identifiant de texte ou URL → URL officielle. */
export function resoudreUrl(s: Snapshot, ref: unknown): string | null {
  if (ref === null || ref === undefined || ref === "") return null;
  const d = dictionnaires(s);
  if (typeof ref === "number") return d.textes.get(ref) ?? null;
  const k = String(ref);
  if (/^https?:\/\//.test(k)) return k;
  return d.registre.get(k) ?? s.baremes.references_legales[k]?.url ?? null;
}

type StatutCompact = { s?: string; d?: string | null; m?: number | string; u?: number | string; x?: Record<string, unknown> };

/** `statut_sources_json` compact ({s, d, m, u, x}) → StatutSources lisible. Accepte aussi l'ancien format développé. */
export function decoderStatuts(s: Snapshot, raw: unknown): StatutSources {
  const data = parseJson<Record<string, StatutCompact & Partial<StatutSource>>>(raw, {});
  const d = dictionnaires(s);
  const out: StatutSources = {};
  for (const [k, e] of Object.entries(data)) {
    if (!e) continue;
    if (e.statut) { out[k as SourceKey] = e as StatutSource; continue; }
    const msg = typeof e.m === "number" ? d.textes.get(e.m) : e.m;
    out[k as SourceKey] = {
      statut: e.s as StatutSource["statut"],
      date_donnee: e.d ?? null,
      message_transparence: msg ?? "",
      url_source: resoudreUrl(s, e.u),
      ...(e.x ? { details: e.x } : {}),
    };
  }
  return out;
}

/** Hors métropole (outre-mer, Français de l'étranger) : DFP non publiée dans la fiche AN n° 7. */
function horsMetropole(departement: string | null, circonscription: string | null): boolean {
  const code = (circonscription ?? "").split("-")[0];
  return (departement ?? "").toLowerCase().includes("hors de france") || /^(97|98|99|ZZ)/.test(code);
}

function enVigueur<T extends { date_debut: string }>(periodes: T[] | undefined, jour = new Date().toISOString().slice(0, 10)): T | undefined {
  return (periodes ?? []).filter((p) => p.date_debut <= jour).sort((a, b) => a.date_debut.localeCompare(b.date_debut)).at(-1);
}

/** Indemnités et enveloppes d'un député en exercice, calculées depuis baremes.json (barèmes identiques pour tous). */
export function moyensDepute(s: Snapshot, d: Pick<DeputeSummary, "enExercice" | "chambre" | "departement" | "circonscription">): Moyen[] {
  if (!d.enExercice || d.chambre !== "AN") return [];
  const b = s.baremes;
  const url = b.references_legales.FICHE_AN_7?.url ?? resoudreUrl(s, "AN_FICHE_7") ?? "";
  const an = String(new Date().getFullYear());
  const parl = enVigueur(b.parlementaires.indemnite_parlementaire.periodes);
  const dfp = enVigueur(b.parlementaires.moyens.dotation_fonctionnement_parlementaire);
  const collab = enVigueur(b.parlementaires.moyens.credit_collaborateurs);
  const out: Moyen[] = [];
  const put = (indicateur: string, valeur: number | null, o: { debut?: string | null; fin?: string | null; note?: string | null; src?: string } = {}) =>
    out.push({ categorie: "moyens", indicateur, valeur, unite: "EUR", statut: valeur === null ? "NON_DISPONIBLE" : "DISPONIBLE",
      note: o.note ?? null, periode_debut: o.debut ?? null, periode_fin: o.fin ?? null, source: "AN_FICHE_7", source_url: o.src ?? url });
  const r2 = (x: number) => Math.round(x * 100) / 100;
  const annee = { debut: `${an}-01-01`, fin: `${an}-12-31` };
  if (parl) {
    const src = parl.source_url ?? url;
    put("indemnite_brute_mensuelle", parl.total_brut, { debut: parl.date_debut, src });
    put("indemnite_nette_mensuelle", parl.net_mensuel ?? null, { debut: parl.date_debut, src });
    put("indemnite_brute_annuelle", r2(parl.total_brut * 12), { ...annee, src, note: "12 × barème mensuel, pour une année complète de mandat." });
    if (parl.net_mensuel != null) put("indemnite_nette_annuelle", r2(parl.net_mensuel * 12), { ...annee, src, note: "12 × montant net mensuel publié, année complète." });
  }
  if (dfp && !horsMetropole(d.departement, d.circonscription)) {
    put("dfp_mensuelle", dfp.montant_mensuel, { debut: dfp.date_debut, note: dfp.note, src: dfp.source_url });
    put("dfp_annuelle", r2(dfp.montant_mensuel * 12), { ...annee, src: dfp.source_url });
  } else {
    put("dfp_mensuelle", null, { note: dfp
      ? "Montant publié uniquement pour les députés élus en métropole ; montant outre-mer / Français de l'étranger non publié dans la fiche officielle."
      : "Avant 2026 (AFM) : montant non recoupé sur source officielle." });
  }
  if (collab) {
    put("credit_collaborateurs_mensuel", collab.montant_mensuel, { debut: collab.date_debut, src: collab.source_url, note: "Enveloppe maximale ; non versée au député." });
    put("credit_collaborateurs_annuel", r2(collab.montant_mensuel * 12), { ...annee, src: collab.source_url });
  }
  return out;
}

// ---------------------------------------------------------------------------
export function listDeputes(s: Snapshot): DeputeSummary[] {
  const t0 = performance.now();
  // Agrégats pré-calculés en une passe (CTE) : évite 574 × sous-requêtes corrélées.
  const rows = all<Record<string, SqlValue>>(s.db, `
    WITH m AS (
      SELECT id_personne, MIN(date_debut) AS premier_mandat, MAX(est_cumul_mandat) AS cumul,
             SUM(en_cours = 1 AND niveau = 'local') AS mandats_locaux_en_cours,
             SUM(cumul_periode_estime) AS indemnites_brut,
             SUM(indemnite_statut IN ('PARTIELLE','NON_DISPONIBLE')) AS indemnites_incompletes
      FROM carriere_mandats GROUP BY id_personne),
    a AS (SELECT id_personne, valeur AS taux FROM moyens_et_assiduite WHERE indicateur = 'taux_participation_scrutins'),
    e AS (SELECT d.id_personne, GROUP_CONCAT(DISTINCT i.organisme) AS entites_hatvp
          FROM hatvp_items i JOIN hatvp_declarations d ON d.rowid = i.id_decl
          WHERE i.organisme IS NOT NULL GROUP BY d.id_personne)
    SELECT p.id_personne, p.civilite, p.nom, p.prenom, p.date_naissance, p.departement, p.circonscription,
           p.groupe_politique, p.groupe_politique_abrege, p.statut_sources_json, p.url_fiche_officielle, p.url_hatvp,
           p.date_debut_mandat_courant, p.institutions, p.en_exercice, p.statut_exercice, p.fonction_actuelle, p.chambre,
           p.urls_officielles_json, m.premier_mandat, m.cumul, m.mandats_locaux_en_cours, a.taux,
           m.indemnites_brut, m.indemnites_incompletes, e.entites_hatvp
    FROM personnes p
    LEFT JOIN m ON m.id_personne = p.id_personne
    LEFT JOIN a ON a.id_personne = p.id_personne
    LEFT JOIN e ON e.id_personne = p.id_personne
    ORDER BY p.nom_normalise`);
  console.debug(`[ottp] liste des députés : ${rows.length} lignes en ${Math.round(performance.now() - t0)} ms`);
  return rows.map((r) => ({
    id: String(r.id_personne),
    institutions: String(r.institutions ?? "").split(",").filter(Boolean) as Institution[],
    enExercice: Number(r.en_exercice) === 1,
    statutExercice: String(r.statut_exercice ?? ""),
    fonctionActuelle: String(r.fonction_actuelle ?? ""),
    chambre: (r.chambre as Institution) ?? null,
    urls: parseJson<DeputeSummary["urls"]>(r.urls_officielles_json, {}),
    civilite: (r.civilite as string) ?? "",
    nom: String(r.nom),
    prenom: String(r.prenom),
    dateNaissance: (r.date_naissance as string) ?? null,
    departement: (r.departement as string) ?? null,
    circonscription: (r.circonscription as string) ?? null,
    groupe: (r.groupe_politique as string) ?? null,
    groupeAbrege: (r.groupe_politique_abrege as string) ?? null,
    statuts: decoderStatuts(s, r.statut_sources_json),
    urlAN: String(r.url_fiche_officielle),
    urlHatvp: (r.url_hatvp as string) ?? null,
    debutMandatCourant: (r.date_debut_mandat_courant as string) ?? null,
    premierMandat: (r.premier_mandat as string) ?? null,
    cumul: Number(r.cumul ?? 0) === 1,
    mandatsLocauxEnCours: Number(r.mandats_locaux_en_cours ?? 0),
    tauxParticipation: r.taux === null || r.taux === undefined ? null : Number(r.taux),
    indemnitesBrut: r.indemnites_brut === null || r.indemnites_brut === undefined ? null : Number(r.indemnites_brut),
    indemnitesIncompletes: Number(r.indemnites_incompletes ?? 0),
    entitesHatvp: ((r.entites_hatvp as string) ?? "").split(",").filter(Boolean),
  }));
}

export function getProfile(s: Snapshot, id: string, summaries?: DeputeSummary[]): Profile | null {
  const t0 = performance.now();
  const p = one<Record<string, SqlValue>>(s.db, "SELECT * FROM personnes WHERE id_personne = ?", [id]);
  if (!p) return null;
  const summary = (summaries ?? listDeputes(s)).find((d) => d.id === id);
  if (!summary) return null;
  const refUrl = (code: string | null) => (code ? s.baremes.references_legales[code]?.url ?? null : null);
  // source_url NULL = URL du registre_sources pour le code `source` ; bareme_reference_url → references_legales.
  const mandats = all<Mandat>(s.db,
    `SELECT m.*, COALESCE(m.source_url, r.url) AS source_url FROM carriere_mandats m
     LEFT JOIN registre_sources r ON r.code = m.source
     WHERE m.id_personne = ? ORDER BY m.dates_connues DESC, m.date_debut DESC`, [id])
    .map((m) => ({ ...m, bareme_reference_url: m.bareme_reference_url ?? refUrl(m.bareme_reference) }));
  const moyens = [
    ...moyensDepute(s, summary),
    ...all<Moyen>(s.db,
      `SELECT m.*, COALESCE(m.source_url, r.url) AS source_url FROM moyens_et_assiduite m
       LEFT JOIN registre_sources r ON r.code = m.source WHERE m.id_personne = ?`, [id]),
  ];
  const declarations = all<HatvpDeclaration>(s.db,
    "SELECT * FROM hatvp_declarations WHERE id_personne = ? ORDER BY rang_chronologique ASC", [id]);
  // hatvp_items.id_decl = rowid de la déclaration parente (entier) ; on réexpose l'uuid pour l'interface.
  const items = all<HatvpItem>(s.db,
    `SELECT i.*, d.id_declaration FROM hatvp_items i JOIN hatvp_declarations d ON d.rowid = i.id_decl
     WHERE d.id_personne = ? ORDER BY i.rang_declaration, i.rubrique`, [id]);
  const actes = all<Acte>(s.db, "SELECT * FROM actes_officiels WHERE id_personne = ? ORDER BY date_acte DESC", [id]);
  const retraite = all<Retraite>(s.db, "SELECT * FROM simulation_retraite WHERE id_personne = ?", [id])
    .map((r) => ({ ...r, source_url: r.source_url ?? refUrl(r.bareme_reference) }));
  const alertes = all<Alerte>(s.db,
    `SELECT a.cible_id, a.cible_libelle, a.date_debut, a.date_fin, a.details_json, a.source_url, m.territoire_libelle
     FROM audit_et_reseau a LEFT JOIN carriere_mandats m ON m.id_mandat = a.cible_id
     WHERE a.id_personne = ? AND a.type_lien = 'alerte_incompatibilite_potentielle'`, [id]);
  const liens = all<GraphLink>(s.db,
    `SELECT a.id_personne AS source, a.cible_id AS target, a.cible_libelle AS via,
            COALESCE(a.source_url, (SELECT url_fiche_officielle FROM personnes WHERE id_personne = a.cible_id)) AS source_url,
            json_extract(a.details_json, '$.type') AS type
     FROM audit_et_reseau a WHERE a.type_lien = 'graphe_lien' AND (a.id_personne = ? OR a.cible_id = ?)`, [id, id]);
  const suppleants = all<{ cible_id: string; source_url: string }>(s.db,
    "SELECT cible_id, source_url FROM audit_et_reseau WHERE id_personne = ? AND type_lien = 'suppleant'", [id]);
  const noms = new Map(all<{ id_personne: string; nom: string; prenom: string; groupe_politique_abrege: string | null }>(
    s.db, "SELECT id_personne, nom, prenom, groupe_politique_abrege FROM personnes").map((r) => [r.id_personne, r]));
  console.debug(`[ottp] fiche ${id} chargée en ${Math.round(performance.now() - t0)} ms`);
  return {
    summary,
    personne: p,
    mandats,
    moyens,
    declarations,
    items,
    actes,
    retraite,
    alertes,
    liens,
    suppleants,
    noms,
  };
}

export function countScrutins(s: Snapshot): number | null {
  const r = one<{ n: number | null }>(s.db,
    "SELECT json_extract(details_json, '$.scrutins') AS n FROM audit_et_reseau WHERE type_lien = 'etl_source' AND cible_id = 'AN_SCRUTINS_L17' ORDER BY id DESC LIMIT 1");
  return r?.n ?? null;
}

export function countDeclarationsPersonnes(s: Snapshot): number {
  return one<{ n: number }>(s.db, "SELECT COUNT(DISTINCT id_personne) AS n FROM hatvp_declarations")?.n ?? 0;
}
