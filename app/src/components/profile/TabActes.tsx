import { dateFr } from "../../lib/format";
import type { Profile } from "../../lib/types";
import { TransparencyBadge } from "../Badges";

const RELATION: Record<string, string> = {
  mentionne_nominativement_contentieux_de_sa_circonscription: "Contentieux électoral de sa circonscription",
  mentionne_nominativement_contentieux_senatorial: "Contentieux électoral sénatorial",
  mentionne_nominativement_incompatibilite_parlementaire: "Incompatibilité parlementaire",
  mentionne_nominativement_decheance_parlementaire: "Déchéance parlementaire",
};

/** Une décision n'est qualifiée de « sanction » que si sa solution le dit ET qu'elle vise la personne ;
 *  à défaut l'interface affiche toujours « mentionné(e) ». */
function estSanction(solution: string | null): boolean {
  const s = (solution ?? "").toLowerCase();
  return /(inéligibilit|ineligibilit|déchéance|decheance|annulation)/.test(s) && !/non lieu|rejet/.test(s);
}

export default function TabActes({ profile }: { profile: Profile }) {
  const s = profile.summary.statuts.actes_officiels;
  return (
    <div className="space-y-4">
      <TransparencyBadge s={s} />
      <p className="text-xs text-muted">Périmètre : décisions du Conseil constitutionnel (fonds CONSTIT de la DILA) — contentieux électoral de ses circonscriptions,
        incompatibilités, déchéances. Une décision est rattachée uniquement si l'élu(e) y est nommé(e). Être mentionné(e) n'implique pas d'être visé(e) par une sanction.</p>
      {profile.actes.length === 0 ? (
        <p className="card p-4 text-sm">Aucun acte recensé à la date du snapshot.</p>
      ) : (
        <ul className="space-y-3">
          {profile.actes.map((a) => {
            const sanction = estSanction(a.solution);
            return (
              <li key={a.id_acte} className="card p-3">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-xs text-muted">Décision n° {a.numero} du {dateFr(a.date_acte)}</div>
                    <div className="font-semibold">{a.titre}</div>
                    <div className="text-sm text-muted">{RELATION[a.relation] ?? a.relation}</div>
                  </div>
                  <span className="chip border-fact/40 text-fact">Mentionné(e)</span>
                </div>
                <p className="mt-2 text-sm">Solution : <strong>{a.solution ?? "non renseignée"}</strong></p>
                {sanction && (
                  <p className="mt-1 rounded bg-warn/10 p-2 text-xs text-warn">
                    La solution comporte une mesure (inéligibilité, annulation…) : vérifier dans la décision la personne qu'elle vise — souvent un autre candidat de la circonscription.
                  </p>
                )}
                <a className="mt-2 inline-block text-sm text-fact underline" href={a.url_officielle} target="_blank" rel="noreferrer noopener">Lire la décision sur Légifrance ↗</a>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
