/** The family of Microsoft 365 reporting tools, rendered by the About page suite block.
 *  Keep this list identical across every sibling repo — when a new solution ships,
 *  add it here and drop its thumbnail into `public/suite/<id>.png` in all repos.
 *  Customer editions (Cowork Insights) are never listed. */
export interface SuiteSolution {
  id: string;
  name: string;
  eyebrow: string;
  description: string;
  repo: string;
}

/** Identifies which entry is the solution you're currently looking at. */
export const CURRENT_SOLUTION_ID = "m365-xray";

export const SUITE: SuiteSolution[] = [
  {
    id: "insights",
    name: "Insights",
    eyebrow: "Microsoft Copilot",
    description:
      "Track Copilot adoption, assess prompt quality and see how Copilot Cowork usage translates into costs.",
    repo: "https://github.com/loryanstrant/MicrosoftCopilot-Insights",
  },
  {
    id: "agent-quality-reporter",
    name: "Agent Quality Reporter",
    eyebrow: "Copilot Studio",
    description:
      "Scores your Copilot Studio agents against a weighted catalogue of patterns and practices, with an optional LLM judge.",
    repo: "https://github.com/loryanstrant/AgentQualityReporter",
  },
  {
    id: "m365-xray",
    name: "X-Ray",
    eyebrow: "M365",
    description:
      "A connected inventory of your whole Microsoft 365 tenant — who owns what, how active it is, what changed and what needs attention.",
    repo: "https://github.com/loryanstrant/M365XRay",
  },
];
