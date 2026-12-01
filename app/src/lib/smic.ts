import type { Ligne } from "../components/CalculationBreakdown";
import { eur } from "./format";
import type { ReferentielSmic } from "./types";

const fr = (x: number, d = 2) => x.toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d });

export interface CalculSmic {
  periode: ReferentielSmic["smic"]["periodes"][number];
  brutMensuel: number; netMensuel: number; brutAnnuel: number;
  cumulNet10: number; cumulNetCarriere: number; annees: number;
  cnavMensuel: number; points: number; pointsAn: number; tauxCalculPct: number; valeurService: { valeur: number; confiance: string; date_debut: string };
  agircMensuel: number; retraiteMensuelle: number;
  lignes: { net10: Ligne[]; netCarriere: Ligne[]; cnav: Ligne[]; agirc: Ligne[]; total: Ligne[] };
}

function enVigueur<T extends { date_debut: string }>(xs: T[], ref = new Date()): T {
  const iso = ref.toISOString().slice(0, 10);
  return [...xs].sort((a, b) => a.date_debut.localeCompare(b.date_debut)).filter((x) => x.date_debut <= iso).at(-1) ?? xs[0];
}

/** Salarié(e) au SMIC à temps plein toute sa carrière (euros constants) : cumuls et retraite à taux plein. */
export function calculSmic(r: ReferentielSmic): CalculSmic {
  const periode = enVigueur(r.smic.periodes);
  const annees = r.carriere.duree_complete_annees;
  const brutMensuel = periode.mensuel_brut, netMensuel = periode.mensuel_net, brutAnnuel = brutMensuel * 12;
  const cumulNet10 = netMensuel * 12 * 10, cumulNetCarriere = netMensuel * 12 * annees;
  const sam = Math.min(brutAnnuel, r.regime_general.pass_annuel_2026);
  const cnavAnnuel = sam * (r.regime_general.taux_plein_pct / 100) * (r.carriere.trimestres_requis / r.carriere.trimestres_requis);
  const cnavMensuel = cnavAnnuel / 12;
  const aa = r.agirc_arrco;
  const tauxCalculPct = aa.taux_cotisation_tranche1_pct / (aa.taux_appel_pct / 100);
  const pointsAn = (brutAnnuel * tauxCalculPct / 100) / aa.valeur_achat_point_2026;
  const points = pointsAn * annees;
  const valeurService = enVigueur(aa.valeur_service_point);
  const agircMensuel = (points * valeurService.valeur) / 12;
  const retraiteMensuelle = cnavMensuel + agircMensuel;
  return {
    periode, brutMensuel, netMensuel, brutAnnuel, cumulNet10, cumulNetCarriere, annees, cnavMensuel, points, pointsAn,
    tauxCalculPct, valeurService, agircMensuel, retraiteMensuelle,
    lignes: {
      net10: [
        { libelle: "SMIC net mensuel", valeur: eur(netMensuel, true) },
        { op: "×", libelle: "12 mois × 10 ans", valeur: "120" },
        { op: "=", libelle: "Cumul net sur 10 ans (euros constants)", valeur: eur(cumulNet10) },
      ],
      netCarriere: [
        { libelle: "SMIC net mensuel", valeur: eur(netMensuel, true) },
        { op: "×", libelle: `12 mois × ${annees} ans (${r.carriere.trimestres_requis} trimestres)`, valeur: String(12 * annees) },
        { op: "=", libelle: "Cumul net sur une carrière complète", valeur: eur(cumulNetCarriere) },
      ],
      cnav: [
        { libelle: `Salaire annuel moyen : ${eur(brutMensuel, true)} × 12 (sous le plafond de ${eur(r.regime_general.pass_annuel_2026)})`, valeur: eur(sam, true) },
        { op: "×", libelle: "Taux plein", valeur: `${r.regime_general.taux_plein_pct} %` },
        { op: "×", libelle: "Durée validée / durée requise", valeur: `${r.carriere.trimestres_requis} / ${r.carriere.trimestres_requis}` },
        { op: "=", libelle: "Pension de base annuelle", valeur: eur(cnavAnnuel, true) },
        { op: "÷", libelle: "12 mois", valeur: "12" },
        { op: "=", libelle: "Régime général (CNAV) brut mensuel", valeur: eur(cnavMensuel, true) },
      ],
      agirc: [
        { libelle: `Points par an : ${eur(brutAnnuel, true)} × (${fr(aa.taux_cotisation_tranche1_pct)} % ÷ ${aa.taux_appel_pct} %) ÷ ${fr(aa.valeur_achat_point_2026, 4)} €`, valeur: `${fr(pointsAn)} pts` },
        { op: "×", libelle: `${annees} années de cotisation`, valeur: `${fr(points)} pts` },
        { op: "×", libelle: `Valeur de service du point (depuis le ${valeurService.date_debut.split("-").reverse().join("/")})`, valeur: `${fr(valeurService.valeur, 4)} €` },
        { op: "÷", libelle: "12 mois", valeur: "12" },
        { op: "=", libelle: "Agirc-Arrco brut mensuel", valeur: eur(agircMensuel, true) },
      ],
      total: [
        { libelle: "Régime général (CNAV)", valeur: eur(cnavMensuel, true) },
        { op: "+", libelle: "Retraite complémentaire Agirc-Arrco", valeur: eur(agircMensuel, true) },
        { op: "=", libelle: `Retraite brute à taux plein à ${r.carriere.age_depart} ans`, valeur: eur(retraiteMensuelle, true) },
      ],
    },
  };
}
