import ChartCard from "../../../components/ChartCard";
import DataTable, { type Column, type SortState } from "../../../components/DataTable";

/**
 * A table in a card. It is the shared DataTable underneath, so it is A-Z by
 * default with sortable columns and a filter bar (the table rule). Mark
 * low-cardinality columns `filter: "select"`. Rows are usually already narrowed
 * by the page's slicers (applySlicers) before they get here.
 */
export default function ClassicTable<Row>({
  title,
  subtitle,
  info,
  columns,
  rows,
  getRowKey,
  initialSort,
  emptyMessage,
  maxBodyHeight = "min(28rem, 60vh)",
  className = "col-span-12",
}: {
  title: string;
  subtitle?: string;
  info?: string;
  columns: Column<Row>[];
  rows: Row[];
  getRowKey: (row: Row, index: number) => string | number;
  initialSort?: SortState;
  emptyMessage?: string;
  maxBodyHeight?: number | string;
  className?: string;
}) {
  return (
    <ChartCard title={title} subtitle={subtitle} info={info} flush className={className}>
      <DataTable
        columns={columns}
        rows={rows}
        getRowKey={getRowKey}
        initialSort={initialSort}
        emptyMessage={emptyMessage}
        maxBodyHeight={maxBodyHeight}
        searchPlaceholder={`Search ${title.toLowerCase()}`}
      />
    </ChartCard>
  );
}
