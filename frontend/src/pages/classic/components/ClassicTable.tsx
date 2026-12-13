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
  pageSize,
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
  /** @deprecated Accepted for compatibility. Use pageSize for long lists. */
  maxBodyHeight?: number | string;
  pageSize?: number;
  className?: string;
}) {
  return (
    <ChartCard title={title} subtitle={subtitle} info={info} flush className={`min-w-0 ${className}`}>
      <DataTable
        columns={columns}
        rows={rows}
        getRowKey={getRowKey}
        initialSort={initialSort}
        emptyMessage={emptyMessage}
        pageSize={pageSize}
        searchPlaceholder={`Search ${title.toLowerCase()}`}
      />
    </ChartCard>
  );
}
