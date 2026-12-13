const paths: Record<string, string> = {
  "/me": "M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21q0-7 8-7t8 7",
  "/my-team": "M14 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M3 20v-1q0-5 7-5t7 5v1M17 4q6 4 0 8M19 15q3 1 3 5",
  "/overview": "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  "/concerns": "M12 3 1 21h22zM12 10v4m0 3v.5",
  "/trends": "M3 3v18h18M7 15l5-6 4 3 5-7m-5 0h5v5",
  "/data-freshness": "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l4 2",
  "/ask": "M3 4h18v14H9l-6 4zM7 9h10M7 13h6",
  people: "M14 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M3 20v-1q0-5 7-5t7 5v1M17 4q6 4 0 8M19 15q3 1 3 5",
  groups: "M15 6a3 3 0 1 1-6 0 3 3 0 1 1 6 0M6 20v-3q0-5 6-5t6 5v3zM5 6q-5 3 0 6M4 15q-3 0-3 4h2M19 6q5 3 0 6M20 15q3 0 3 4h-2",
  teams: "M2 6h14v12H2zM16 10l6-3v10l-6-3z",
  "sharepoint-onedrive": "M2 5h8l2 3h10v11H2zM3 11h18",
  "calendars-bookings": "M3 5h18v16H3zM7 3v5m10-5v5M3 11h18M7 15h2m4 0h2",
  "devices-licences": "M3 4h18v13H3zM12 17v4m-5 0h10",
  "apps-access": "M12 2l10 5-10 5L2 7zM2 12l10 5 10-5M2 17l10 5 10-5",
  "power-platform-bi": "M4 21v-9h3v9zM11 21V3h3v18zM18 21V8h3v13z",
  usage: "M2 12h5l3-8 4 16 3-8h5",
  you: "M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21q0-7 8-7t8 7",
  administration: "M3 5h4m4 0h10M3 12h10m4 0h4M3 19h4m4 0h10M11 5a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0M11 19a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  help: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9a3 3 0 1 1 5 2q-2 1-2 3m0 3v.1",
  light: "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 1v2m0 18v2M1 12h2m18 0h2M4 4l1.5 1.5m13 13L20 20M4 20l1.5-1.5m13-13L20 4",
  dark: "M20 15A9 9 0 0 1 9 3a9.3 9.3 0 1 0 11 12Z",
  logout: "M10 3H3v18h7M9 12h13m-5-5 5 5-5 5",
  classic: "M3 5h2m4 0h12M3 12h2m4 0h12M3 19h2m4 0h12",
};

export default function MenuIcon({ name }: { name: string }) {
  return (
    <svg aria-hidden="true" className="h-4 w-4 shrink-0" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d={paths[name] ?? paths.classic} />
    </svg>
  );
}
