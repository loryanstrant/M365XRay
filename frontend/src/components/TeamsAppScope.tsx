import { useSearchParams } from "react-router-dom";
import type { TeamsAppScope } from "../api/teamsApps";

const SCOPES: Record<TeamsAppScope, string> = {
  apps: "Apps excluding built-in features",
  all: "All entries including features",
  feature: "Built-in features only",
  likely_default: "Likely default apps only",
  other: "Other apps only",
};

export function useTeamsAppScope(fallback: TeamsAppScope = "apps") {
  const [params, setParams] = useSearchParams();
  const value = params.get("scope") as TeamsAppScope | null;
  const scope = value && Object.prototype.hasOwnProperty.call(SCOPES, value) ? value : fallback;
  function change(next: TeamsAppScope) {
    const out = new URLSearchParams(params);
    if (next === fallback) out.delete("scope");
    else out.set("scope", next);
    setParams(out, { replace: true });
  }
  const control = (
    <label className="text-sm font-medium">
      Teams app scope
      <select className="input mt-1 block max-w-full" value={scope} onChange={(e) => change(e.target.value as TeamsAppScope)}>
        {Object.entries(SCOPES).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select>
    </label>
  );
  return { scope, control, reset: () => change(fallback) };
}

export const SCOPE_NOTE = "Built-in features such as Calling are identified by Teams store ID. Likely defaults are known Microsoft tabs found in every team with a count (at least 10). Install origin is unknown; counts do not prove a default, user choice or use.";
