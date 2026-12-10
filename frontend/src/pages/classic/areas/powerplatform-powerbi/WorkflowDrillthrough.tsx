import ClassicPage from "../../components/ClassicPage";
import DrillLink from "../../components/DrillLink";
import NotAvailable from "../../components/NotAvailable";

export default function WorkflowDrillthrough() {
  return (
    <ClassicPage
      title="Workflow drill-through"
      subtitle="Run history for one flow: items processed, start, end, run time and status."
    >
      <NotAvailable
        title="Workflow runs"
        missing="Run history per flow (start, end, run time, status, item count)"
        why="This came from a custom workflow-status table in a Dataverse environment, not from Microsoft 365. X-Ray lists flows but does not collect their run history."
        className="col-span-12"
      />
      <p className="col-span-12 text-sm">
        <DrillLink slug="power-apps-automate" carry={false}>Back to Power Apps and Automate</DrillLink>
      </p>
    </ClassicPage>
  );
}
