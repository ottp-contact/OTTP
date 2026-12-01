import { useState } from "react";
import { useSnapshot } from "../App";
import Drawer from "./Drawer";
import { eur } from "../lib/format";
import { anneesDeMandat, cumulBrut, parlEnVigueur } from "../lib/calc";
import { calculSmic } from "../lib/smic";
import type { Profile } from "../lib/types";

/** Comparaison côte à côte élu / référentiel SMIC sur les mêmes indicateurs. */
export default function ComparaisonSmic({ profile }: { profile: Profile }) {
  const { snapshot } = useSnapshot();
  const [open, setOpen] = useState(false);
  const r = snapshot.smic;
  const c = calculSmic(r);
  const parl = parlEnVigueur(snapshot.baremes);
  const d = profile.summary;
  const parlementaire = d.enExercice && (d.chambre === "AN" || d.chambre === "SENAT");
  const tauxNet = parl.net_mensuel ? parl.net_mensuel / parl.total_brut : parl.taux_net_indicatif;
  const cb = cumulBrut(profile.mandats);
  const annees = anneesDeMandat(profile.mandats.filter((m) => m.date_debut));
  const retraite = profile.retraite.find((x) => x.regime === "TOTAL")?.pension_brute_mensuelle_estimee ?? null;
  const ratio = (a: number | null, b: number) => (a === null ? null : `× ${(a / b).toFixed(1).replace(".", ",")}`);
  const lignes: [string, string | null, string | null, string | null, string][] = [
    ["Rémunération brute mensuelle", parlementaire ? eur(parl.total_brut) : null, eur(c.brutMensuel), parlementaire ? ratio(parl.total_brut, c.brutMensuel) : null, "Vue A"],
    ["Rémunération nette mensuelle", parlementaire ? eur(parl.net_mensuel ?? null) : null, eur(c.netMensuel), parlementaire && parl.net_mensuel ? ratio(parl.net_mensuel, c.netMensuel) : null, "Vue A"],
    [`Cumul net — carrière visible de l'élu (${annees.toFixed(1).replace(".", ",")} ans) vs SMIC sur la même durée`,
      cb.total !== null ? eur(cb.total * tauxNet) : null, eur(c.netMensuel * 12 * annees),
      cb.total !== null ? ratio(cb.total * tauxNet, c.netMensuel * 12 * annees) : null, "Vue B"],
    ["Cumul net SMIC sur 10 ans / carrière complète (43 ans)", null, `${eur(c.cumulNet10)} / ${eur(c.cumulNetCarriere)}`, null, "Vue A"],
    ["Retraite brute mensuelle estimée", retraite !== null ? `${eur(retraite)} (droits à date, mandats)` : null, `${eur(c.retraiteMensuelle)} (taux plein, 64 ans)`, null, "Vue B"],
  ];
  return (
    <>
      <button className="btn" onClick={() => setOpen(true)}>Comparer avec le SMIC</button>
      <Drawer open={open} onClose={() => setOpen(false)} title={`${d.prenom} ${d.nom} — comparaison avec le SMIC`}>
        <p className="chip border-ok/50 text-ok">{r.badge}</p>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead><tr className="border-b border-line text-left text-muted">
              <th className="py-1 pr-2">Indicateur</th><th className="py-1 pr-2">Élu(e)</th><th className="py-1 pr-2">SMIC</th><th className="py-1">Rapport</th>
            </tr></thead>
            <tbody>
              {lignes.map(([l, e, s, k, v]) => (
                <tr key={l} className="border-b border-line align-top">
                  <td className="py-1 pr-2">{l} <span className={v === "Vue B" ? "text-sim" : "text-fact"}>({v})</span></td>
                  <td className="py-1 pr-2 tabular-nums">{e ?? <span className="text-muted">non applicable</span>}</td>
                  <td className="py-1 pr-2 tabular-nums">{s}</td>
                  <td className="py-1 tabular-nums">{k ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="text-xs text-muted">Les montants de l'élu marqués Vue B sont des estimations au barème légal ; la retraite de l'élu ne couvre que ses droits liés aux mandats publics visibles (pas sa carrière privée).</p>
        <a className="btn" href="#/reference/smic" onClick={() => setOpen(false)}>Ouvrir la fiche étalon SMIC (détail des calculs)</a>
      </Drawer>
    </>
  );
}
