import BarBase, { type ClassicChartProps } from "./BarBase";

/** Horizontal bar chart (categories down the side). A click can set a slicer. */
export default function ClassicBar(props: ClassicChartProps) {
  return <BarBase {...props} horizontal />;
}

export type { ClassicChartProps, ClassicDatum } from "./BarBase";
