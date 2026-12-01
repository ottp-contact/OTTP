import { useId, useState, type ReactNode } from "react";

export type Op = "+" | "−" | "×" | "÷" | "=" | "";
export interface Ligne {
  op?: Op;
  libelle: ReactNode;
  valeur?: string | null;
  fort?: boolean;
  sousTexte?: ReactNode;
}
export interface Lien { libelle: string; url: string | null | undefined }

/**
 * « Détail du calcul ↓ » : opération posée en français clair, avec les chiffres propres à l'élu
 * et le lien direct vers le texte officiel. Placé sous chaque montant.
 */
export default function CalculationBreakdown({ lignes, liens = [], note, titre = "Détail du calcul", estimation = false, ouvert = false }: {
  lignes: Ligne[]; liens?: Lien[]; note?: ReactNode; titre?: string; estimation?: boolean; ouvert?: boolean;
}) {
  const [open, setOpen] = useState(ouvert);
  const id = useId();
  return (
    <div className="mt-1 text-xs print:hidden">
      <button type="button" className={`no-print underline decoration-dotted underline-offset-2 ${estimation ? "text-sim" : "text-fact"}`}
        aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        {titre} {open ? "↑" : "↓"}
      </button>
      {open && (
        <div id={id} className={`mt-1 rounded-lg border p-2 ${estimation ? "border-sim/40 bg-sim/5" : "border-fact/30 bg-fact/5"}`}>
          {estimation && <p className="mb-1 font-medium text-sim">Estimation pédagogique (Vue B)</p>}
          <table className="w-full border-collapse font-mono text-[11px] leading-5">
            <tbody>
              {lignes.map((l, i) => (
                <tr key={i} className={l.op === "=" ? "border-t border-line font-semibold" : ""}>
                  <td className="w-4 pr-1 align-top text-muted">{l.op ?? ""}</td>
                  <td className={`pr-2 align-top font-sans ${l.fort ? "font-semibold" : ""}`}>
                    {l.libelle}
                    {l.sousTexte && <div className="text-[10px] text-muted">{l.sousTexte}</div>}
                  </td>
                  <td className={`whitespace-nowrap text-right align-top tabular-nums ${l.fort || l.op === "=" ? "font-semibold" : ""}`}>{l.valeur ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {note && <p className="mt-1 font-sans text-[11px] text-muted">{note}</p>}
          {liens.filter((l) => l.url).length > 0 && (
            <p className="mt-1 flex flex-wrap gap-x-3 font-sans">
              {liens.filter((l) => l.url).map((l) => (
                <a key={l.libelle} className="text-fact underline" href={l.url!} target="_blank" rel="noreferrer noopener">{l.libelle} ↗</a>
              ))}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
