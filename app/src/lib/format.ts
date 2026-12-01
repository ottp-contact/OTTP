const nf0 = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0 });
const nf2 = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const nf1 = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

const espace = (t: string) => t.replace(/\u202f/g, "\u00a0"); // espace insécable lisible

/** Les valeurs NULL ne sont JAMAIS formatées en « 0 » : l'appelant doit afficher un badge de statut. */
export function eur(v: number | null | undefined, decimals = false): string | null {
  if (v === null || v === undefined || Number.isNaN(v)) return null;
  return `${espace((decimals ? nf2 : nf0).format(v))}\u00a0€`;
}

export function pct(v: number | null | undefined): string | null {
  if (v === null || v === undefined || Number.isNaN(v)) return null;
  return `${espace(nf1.format(v))}\u00a0%`;
}

export function num(v: number | null | undefined): string | null {
  if (v === null || v === undefined || Number.isNaN(v)) return null;
  return espace(nf0.format(v));
}

export function dateFr(d: string | null | undefined): string {
  if (!d) return "date inconnue";
  const [y, m, j] = d.slice(0, 10).split("-");
  if (!j) return m ? `${m}/${y}` : y;
  return `${j}/${m}/${y}`;
}

export function moisAnnee(d: string | null | undefined): string {
  if (!d) return "—";
  const dt = new Date(d.slice(0, 10) + "T00:00:00");
  return dt.toLocaleDateString("fr-FR", { month: "short", year: "numeric" });
}

export function ageAns(naissance: string | null, ref = new Date()): number | null {
  if (!naissance) return null;
  const b = new Date(naissance + "T00:00:00");
  let a = ref.getFullYear() - b.getFullYear();
  const m = ref.getMonth() - b.getMonth();
  if (m < 0 || (m === 0 && ref.getDate() < b.getDate())) a--;
  return a;
}

export function anneesDepuis(d: string | null, ref = new Date()): number | null {
  if (!d) return null;
  const ms = ref.getTime() - new Date(d + "T00:00:00").getTime();
  return Math.max(0, ms / (365.25 * 86400000));
}

export function dureeTexte(jours: number | null | undefined): string {
  if (jours === null || jours === undefined) return "—";
  const a = Math.floor(jours / 365.25);
  const m = Math.floor((jours - a * 365.25) / 30.44);
  if (a === 0) return `${m} mois`;
  return m ? `${a} an${a > 1 ? "s" : ""} ${m} mois` : `${a} an${a > 1 ? "s" : ""}`;
}

export function snapshotDate(version: string, generatedAt?: string): string {
  if (generatedAt) return dateFr(generatedAt.slice(0, 10));
  return dateFr(`${version.slice(0, 4)}-${version.slice(4, 6)}-${version.slice(6, 8)}`);
}

export const RUBRIQUES: Record<string, string> = {
  activites_professionnelles: "Activités professionnelles (5 dernières années)",
  activites_conseil: "Activités de conseil",
  participations_financieres: "Participations financières",
  fonctions_dirigeantes: "Fonctions dirigeantes",
  mandats_electifs: "Mandats électifs",
  fonctions_benevoles: "Fonctions bénévoles",
  biens_immobiliers: "Biens immobiliers",
};

export const TYPE_MANDAT: Record<string, string> = {
  DEPUTE: "Député(e)",
  SENATEUR: "Sénateur / Sénatrice",
  MEMBRE_GOUVERNEMENT: "Gouvernement",
  DEPUTE_EUROPEEN: "Parlement européen",
  CONSEILLER_MUNICIPAL: "Conseil municipal",
  CONSEILLER_COMMUNAUTAIRE: "Intercommunalité",
  CONSEILLER_DEPARTEMENTAL: "Conseil départemental",
  CONSEILLER_REGIONAL: "Conseil régional",
  MEMBRE_ASSEMBLEE_TERRITORIALE: "Assemblée territoriale",
  CONSEILLER_ARRONDISSEMENT: "Conseil d'arrondissement",
};
