import type { Baremes, CoutVie, Mandat, Moyen, Profile } from "./types";

/** Vrai si la participation reflète surtout des positions « non-votant » (présidence de séance). */
export function presidenceDeSeance(message?: string | null): boolean {
  return !!message && message.includes("présidence de séance");
}

export function parlEnVigueur(b: Baremes) {
  const per = [...b.parlementaires.indemnite_parlementaire.periodes].sort((a, c) => a.date_debut.localeCompare(c.date_debut));
  return per[per.length - 1];
}

export function moyen(p: Profile, indicateur: string): Moyen | undefined {
  return p.moyens.find((m) => m.indicateur === indicateur);
}

export function val(p: Profile, indicateur: string): number | null {
  const m = moyen(p, indicateur);
  return m && m.statut === "DISPONIBLE" ? m.valeur : null;
}

/** Moyens annuels gérés = DFP annuelle + crédit collaborateurs annuel (barèmes officiels AN). NULL si une composante manque. */
export function moyensAnnuels(p: Profile): { total: number | null; dfp: number | null; collab: number | null } {
  const dfp = val(p, "dfp_annuelle");
  const collab = val(p, "credit_collaborateurs_annuel");
  return { total: dfp !== null && collab !== null ? dfp + collab : null, dfp, collab };
}

/** Somme des cumuls bruts estimés ; incomplet si un mandat n'a pas de barème sur toute sa période. */
export function cumulBrut(mandats: Mandat[]): { total: number | null; incomplets: Mandat[]; estimes: Mandat[] } {
  const estimes = mandats.filter((m) => m.indemnite_statut === "ESTIMEE" && m.cumul_periode_estime !== null);
  const incomplets = mandats.filter((m) => m.indemnite_statut === "PARTIELLE" || m.indemnite_statut === "NON_DISPONIBLE");
  return { total: estimes.length ? estimes.reduce((s, m) => s + (m.cumul_periode_estime ?? 0), 0) : null, incomplets, estimes };
}

export function premierMandat(mandats: Mandat[]): string | null {
  return mandats.reduce<string | null>((min, m) => (m.date_debut && (!min || m.date_debut < min) ? m.date_debut : min), null);
}

/** Années effectivement couvertes par au moins un mandat (union des périodes). */
export function anneesDeMandat(mandats: Mandat[], today = new Date()): number {
  const iv = mandats
    .filter((m): m is Mandat & { date_debut: string } => !!m.date_debut)
    .map((m) => [new Date(m.date_debut).getTime(), m.date_fin ? Math.min(new Date(m.date_fin).getTime(), today.getTime()) : today.getTime()] as const)
    .sort((a, b) => a[0] - b[0]);
  let total = 0; let cur: [number, number] | null = null;
  for (const [a, b] of iv) {
    if (!cur) { cur = [a, b]; continue; }
    if (a <= cur[1]) cur[1] = Math.max(cur[1], b);
    else { total += cur[1] - cur[0]; cur = [a, b]; }
  }
  if (cur) total += cur[1] - cur[0];
  return total / (365.25 * 86400000);
}

export function fonctionActuelle(p: Profile): string {
  const d = p.summary;
  const n = d.circonscription?.split("-")[1];
  const civ = d.civilite?.startsWith("Mme") ? "Députée" : "Député";
  return `${civ} ${d.departement ? `— ${d.departement}` : ""}${n ? ` (${n}${n === "1" ? "re" : "e"} circonscription)` : ""}`;
}

/** Coût brut mensuel de l'indemnité rapporté aux participations : indicateur calculé à partir de faits officiels. */
export function coutParParticipation(p: Profile, b: Baremes): { valeur: number | null; mois: number; participations: number | null } {
  const part = val(p, "participations");
  const debut = moyen(p, "participations")?.periode_debut;
  const fin = moyen(p, "participations")?.periode_fin;
  if (!part || !debut || !fin) return { valeur: null, mois: 0, participations: part };
  const mois = (new Date(fin).getTime() - new Date(debut).getTime()) / (30.4375 * 86400000);
  if (mois < 1) return { valeur: null, mois, participations: part };
  return { valeur: (parlEnVigueur(b).total_brut * mois) / part, mois, participations: part };
}

export function ageLegal(naissance: string | null, b: Baremes): { mois: number; date: Date } | null {
  if (!naissance) return null;
  const n = new Date(naissance + "T00:00:00");
  const row = b.retraite.age_legal_fr.table.find((r) => r.ne_avant === null || n < new Date(r.ne_avant + "T00:00:00"));
  if (!row) return null;
  const d = new Date(n); d.setMonth(d.getMonth() + row.age_mois);
  return { mois: row.age_mois, date: d };
}

// ---------------------------------------------------------------------------
// Vue B — budget de vie médian (INSEE / OLAP) et indemnités nettes cumulées
// ---------------------------------------------------------------------------
export interface HypothesesVueB {
  tauxNet: number;               // ratio net / brut appliqué aux indemnités (défaut : ratio officiel AN)
  zone: string;
  typologie: string;
  composition: "personne_seule" | "couple";
  statutLogement: "locataire" | "proprietaire_credit" | "proprietaire_sans_credit";
  doubleResidence: boolean;
}

export function mensualiteCredit(capital: number, tauxAnnuelPct: number, annees: number): number {
  const r = tauxAnnuelPct / 100 / 12; const n = annees * 12;
  return r === 0 ? capital / n : (capital * r) / (1 - Math.pow(1 + r, -n));
}

export function budgetMensuel(c: CoutVie, h: HypothesesVueB): { logement: number; panier: number; secondLogement: number; total: number } {
  const z = c.logement.zones[h.zone];
  const surf = c.logement.surface_reference_m2[h.typologie];
  let logement = 0;
  if (h.statutLogement === "locataire") logement = z.loyer_median_eur_m2 * surf;
  if (h.statutLogement === "proprietaire_credit") {
    const cr = c.logement.credit_immobilier_reference;
    logement = mensualiteCredit(z.prix_median_achat_eur_m2 * surf * (1 - cr.apport_pct / 100), cr.taux_annuel_pct, cr.duree_annees);
  }
  const panier = Object.values(c.panier_consommation_courante.postes).reduce((s, p) => s + p[h.composition], 0);
  const paris = c.logement.zones.paris;
  const secondLogement = h.doubleResidence && h.zone !== "paris" ? paris.loyer_median_eur_m2 * c.logement.surface_reference_m2.T2 : 0;
  return { logement, panier, secondLogement, total: logement + panier + secondLogement };
}

// ---------------------------------------------------------------------------
// Détails de calcul (« Détail du calcul ↓ »)
// ---------------------------------------------------------------------------
import type { Ligne } from "../components/CalculationBreakdown";
import { dateFr, eur } from "./format";

export const MOIS_MOYEN = 365.25 / 12;
export type Segment = [string, string, string | null, number, number]; // début, fin, clé barème, mensuel brut, écrêtement mensuel

export function segments(m: Mandat): Segment[] {
  if (!m.detail_calcul) return [];
  try { return JSON.parse(m.detail_calcul) as Segment[]; } catch { return []; }
}

export function moisEntre(a: string, b: string): number {
  return ((new Date(b).getTime() - new Date(a).getTime()) / 86400000 + 1) / MOIS_MOYEN;
}

const RETENUES_LIB: Record<string, string> = {
  pension_10_85_pct: "cotisation pension (10,85 %)",
  csg_crds: "CSG et CRDS",
  famdre: "FAMDRE (assurance chômage des députés)",
  transition_professionnelle: "contribution transition professionnelle",
};

export function lignesIndemniteBrute(b: Baremes): Ligne[] {
  const p = parlEnVigueur(b);
  return [
    { libelle: "Indemnité parlementaire de base", valeur: eur(p.base_brut, true) },
    { op: "+", libelle: "Indemnité de résidence (3 % de la base)", valeur: eur(p.residence_brut, true) },
    { op: "+", libelle: "Indemnité de fonction (25 % de base + résidence)", valeur: eur(p.fonction_brut, true) },
    { op: "=", libelle: "Indemnité brute mensuelle", valeur: eur(p.total_brut, true) },
  ];
}

export function lignesIndemniteNette(b: Baremes): Ligne[] {
  const p = parlEnVigueur(b);
  const ret = p.retenues ?? {};
  const totalRet = Object.values(ret).reduce((s, v) => s + v, 0);
  return [
    { libelle: "Indemnité de base", valeur: eur(p.base_brut, true) },
    { op: "+", libelle: "résidence (3 %)", valeur: eur(p.residence_brut, true) },
    { op: "+", libelle: "fonction (25 %)", valeur: eur(p.fonction_brut, true) },
    ...Object.entries(ret).map(([k, v]) => ({ op: "−" as const, libelle: RETENUES_LIB[k] ?? k, valeur: eur(v, true) })),
    { op: "", libelle: "(total des retenues obligatoires)", valeur: `(${eur(totalRet, true)})` },
    { op: "=", libelle: "Indemnité nette mensuelle", valeur: eur(p.net_mensuel ?? p.total_brut - totalRet, true) },
  ];
}

const CLE_LIB: Record<string, string> = {
  parlementaire: "indemnité parlementaire", depute_europeen: "indemnité de député européen",
};
export function libelleCle(c: string | null): string {
  if (!c) return "barème";
  if (c.startsWith("gouvernement:")) return `traitement — ${c.split(":")[1]}`;
  return CLE_LIB[c] ?? c.replace(/_/g, " ");
}

/** Détail période par période d'un mandat : barème × mois − écrêtement. */
export function lignesMandat(m: Mandat): Ligne[] {
  const segs = segments(m);
  const lignes: Ligne[] = segs.map(([a, b, cle, mt, ecr], i) => {
    const mois = moisEntre(a, b);
    return {
      op: i === 0 ? "" : "+",
      libelle: `Du ${dateFr(a)} au ${dateFr(b)} — ${libelleCle(cle)}`,
      sousTexte: `${eur(mt, true)} × ${mois.toFixed(2).replace(".", ",")} mois${ecr ? ` − écrêtement ${eur(ecr, true)} × ${mois.toFixed(2).replace(".", ",")} mois` : ""}`,
      valeur: eur((mt - ecr) * mois),
    };
  });
  lignes.push({ op: "=", libelle: "Cumul brut estimé du mandat", valeur: eur(m.cumul_periode_estime) });
  return lignes;
}

export function lignesCumulCarriere(mandats: Mandat[], tauxNet: number): Ligne[] {
  const est = mandats.filter((m) => m.indemnite_statut === "ESTIMEE" && m.cumul_periode_estime !== null)
    .sort((a, b) => (a.date_debut ?? "").localeCompare(b.date_debut ?? ""));
  const brut = est.reduce((s, m) => s + (m.cumul_periode_estime ?? 0), 0);
  return [
    ...est.map((m, i) => ({
      op: (i === 0 ? "" : "+") as Ligne["op"],
      libelle: `${m.libelle}${m.territoire_libelle ? ` — ${m.territoire_libelle}` : ""}`,
      sousTexte: `${dateFr(m.date_debut)} → ${m.en_cours ? "aujourd'hui" : dateFr(m.date_fin)}${m.ecretement_estime ? ` · écrêtement ${eur(m.ecretement_estime)}` : ""}`,
      valeur: eur(m.cumul_periode_estime),
    })),
    { op: "=", libelle: "Cumul brut estimé", valeur: eur(brut) },
    { op: "×", libelle: "ratio net / brut (AN 2024 : 5 953,34 ÷ 7 637,39)", valeur: `${(tauxNet * 100).toFixed(2).replace(".", ",")} %` },
    { op: "=", libelle: "Cumul net estimé sur la carrière visible", valeur: eur(brut * tauxNet) },
  ];
}
