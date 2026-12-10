import BarBase, { type ClassicChartProps } from "./BarBase";

/** Vertical column chart (categories along the bottom). A click can set a slicer. */
export default function ClassicColumn(props: ClassicChartProps) {
  return <BarBase {...props} horizontal={false} />;
}
