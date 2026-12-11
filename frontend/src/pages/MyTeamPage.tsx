import { TeamLine } from "./UsersByManagerPage";

// My team (issue #58): the signed-in manager's own reporting line with each person's footprint and the team's
// adoption-gap cards. It is the same server-sorted, server-filtered table as Users by manager, fixed to the
// session's own line ("me": the server derives the manager, never the browser) and starting with direct reports.
// Another manager's line is only open to adoption and admin roles, on Users by manager.
export default function MyTeamPage() {
  return (
    <TeamLine
      fixed="me"
      defaultDirect
      title="My team"
      intro="Your direct reports and what each of them uses in Microsoft 365, with where adoption is thin. You only see your own reporting line; switch to the whole line to include people further down."
    />
  );
}
