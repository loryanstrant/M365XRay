/** 1536 → "1.5 KB". Binary units, as SharePoint and OneDrive report storage. */
export function fmtBytes(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const units = ["B", "KB", "MB", "GB", "TB", "PB"];
  let n = Math.abs(value);
  let i = 0;
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024;
    i += 1;
  }
  const text = i === 0 || n >= 100 ? Math.round(n).toString() : n.toFixed(1);
  return `${value < 0 ? "-" : ""}${text} ${units[i]}`;
}
