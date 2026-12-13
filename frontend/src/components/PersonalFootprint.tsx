import type { FootprintSection, NamedItem, PersonalFootprint } from "../api/footprint";
import { fmtDate } from "../lib/format";
import type { Column } from "./DataTable";
import { formatValue, PHOTO } from "./Footprint";

type Field = Column<NamedItem>;
type Source = FootprintSection<NamedItem>;
type Facts = Record<string, string | number | null | undefined>;

export interface Topic {
  title: string;
  badge: string;
  facts?: Facts;
  note?: string | null;
  rows?: NamedItem[];
  columns?: Field[];
  limited?: boolean;
}

function text(key: string, header: string, select = false): Field {
  return { key, header, filter: select ? "select" : "text", accessor: (r) => (r[key] as string) || "Unknown" };
}

function date(key: string, header: string): Field {
  return {
    key, header, type: "date", accessor: (r) => r[key] as string | null,
    render: (r) => r[key] ? fmtDate(String(r[key])) : "Unknown",
  };
}

const name = text("name", "Name");
export const guestColumns: Field[] = [
  text("name", "Guest"), text("email", "Email address"), date("created_at", "Account created"),
  { ...text("invitation_state", "Invitation", true), accessor: (r) =>
    r.invitation_state === "PendingAcceptance" ? "Pending" : String(r.invitation_state || "Unknown") },
];
const fileName: Field = {
  ...name,
  render: (r) => typeof r.web_url === "string" && /^https:\/\//i.test(r.web_url) ? (
    <a className="text-brand-700 hover:underline dark:text-brand-300" href={r.web_url}
       target="_blank" rel="noopener noreferrer">
      {r.name || "Open file"} <span aria-hidden>↗</span>
    </a>
  ) : r.name || "Unknown",
};

function reading(n: number | null | undefined, unit = "") {
  return n == null ? "Unknown" : `${n.toLocaleString()}${unit}`;
}

function list(title: string, source: Source, columns: Field[], options: {
  rows?: NamedItem[];
  badge?: string;
  facts?: Facts;
  note?: string;
  limit?: number;
} = {}): Topic {
  const rows = options.rows ?? source.items;
  if (!source.available && !rows.length) return { title, badge: "Not collected", note: source.reason };
  const limited = rows.length >= (options.limit ?? 200);
  return {
    title, rows, columns, limited, facts: options.facts, note: options.note,
    badge: options.badge ?? `${rows.length.toLocaleString()}${limited ? "+" : ""}`,
  };
}

/** Only the data already authorised for /me. No object drill links into inventory. */
export function personalGroups(data: PersonalFootprint): { title: string; topics: Topic[] }[] {
  const s = data.sections;
  const { files, licences, activity, teams_apps: installs, todo_photo: tasks, calendar_sharing: calendar } = s;
  const account = s.onedrive.account;
  const column = (key: string) => data.columns.find((c) => c.key === key);
  function figure(key: string) {
    const c = column(key);
    if (data.footprint_state?.computed === false) return "Not computed";
    if (!c?.available) return "Not collected";
    return formatValue(c, data.footprint[key]) || "Unknown";
  }
  // Usage figures can default to zero when a report exists but has no reading for this person.
  function usage(key: string, report: string, metric: string) {
    const row = activity.items.find((r) => r.id === report);
    const numbers = row?.numbers as Record<string, number> | undefined;
    if (numbers?.[metric] != null) return numbers[metric];
    return column(key)?.available ? "Unknown" : figure(key);
  }
  const storage = usage("mailbox_gb", "mailbox", "storage_bytes");
  const mailbox = typeof storage === "number" ? reading(Number((storage / 1024 ** 3).toFixed(2)), " GB") : storage;
  const calendarRead = calendar.checked && calendar.status === "collected";
  const fileCount = (kind: "loop" | "whiteboard") =>
    files[kind] || (files.kinds_read?.includes(kind) ? 0 : "Not collected");
  const groupRows = s.groups_owned.items;
  const platform = (title: string, kind: string, key?: string) =>
    list(title, s.power_platform, [name, text("environment", "Environment", true)], {
      rows: s.power_platform.items.filter((row) => row.kind === kind),
      facts: key ? { "Total owned at last calculation": figure(key) } : undefined,
    });
  const tenant = s.teams_external;
  const photo = tasks.photo ? PHOTO[tasks.photo] : PHOTO.unknown;
  return [
    {
      title: "Account and activity",
      topics: [
        list("Licences", licences, [
          name, text("state", "State", true),
          { key: "assignment", header: "Assigned", filter: "select", accessor: (r) =>
            r.direct ? (r.via_group ? "Directly and by group" : "Directly") : r.via_group ? "By group" : "Unknown" },
        ], {
          badge: reading(licences.assigned_count),
          note: (licences.assigned_count ?? 0) > licences.items.length ? "Some assignment details are unavailable." : undefined,
        }),
        list("Devices", s.devices, [name, text("os", "Operating system", true)], {
          note: "Devices where you’re a registered owner or user. Each device is listed once.",
        }),
        {
          title: "Profile and photo", badge: tasks.available ? photo.word : "Not collected",
          note: tasks.reason ?? photo.hint,
          facts: { Account: data.user?.user_principal_name, Email: data.user?.mail, Department: data.user?.department,
            "Job title": data.user?.job_title, Office: data.user?.office_location },
        },
        {
          title: "To Do", badge: !tasks.available ? "Not collected" : tasks.todo_open == null ? "Unknown" : `${tasks.todo_open} open`,
          facts: { "Open tasks": tasks.todo_open, Lists: tasks.todo_lists, Status: tasks.todo_status?.replace(/_/g, " ") },
          note: tasks.reason ?? "Only counts are collected, not task or list names.",
        },
        list("Activity reports", activity, [
          { ...name, header: "Report" }, date("last_activity", "Last activity"),
          { key: "period", header: "Days", type: "number", accessor: (r) => r.period_days as number | null },
          { key: "numbers", header: "Figures", accessor: (r) =>
            Object.entries((r.numbers ?? {}) as Record<string, number>)
              .map(([k, v]) => `${k.replace(/_/g, " ")}: ${v.toLocaleString()}`).join(" · ") || "Unknown" },
        ], {
          limit: Infinity,
          badge: activity.items.length ? undefined : "Unknown",
          facts: {
            "Viva Engage posts": usage("engage_posts", "engage_user", "posted"),
            "SharePoint files synced": usage("sharepoint_synced", "sharepoint_activity", "synced_files"),
            "SharePoint files viewed or edited": usage("sharepoint_viewed", "sharepoint_activity", "viewed_or_edited_files"),
          },
          note: "Reports with concealed names may not match your account. Periods vary by report.",
        }),
      ],
    },
    {
      title: "Groups and Teams",
      topics: [
        list("Groups and Teams owned", s.groups_owned, [
          name, { key: "group_type", header: "Group type", filter: "select", accessor: (r) =>
            r.group_type === "m365" ? "Microsoft 365" : String(r.group_type || "Unknown").replace(/_/g, " ") },
          text("mail", "Email"),
          { key: "team", header: "Team", filter: "select", accessor: (r) => r.is_team ? "Yes" : "No" },
        ], {
          limit: 500, note: "Ownership only. Individual group memberships are not collected.",
          facts: { "Teams in this list": groupRows.filter((r) => r.is_team).length,
            "Total groups at last calculation": figure("groups_owned") },
        }),
        list("Shared channels", tenant, [name, text("team", "Team", true), text("origin", "Member through", true)],
          { rows: tenant.shared_channels }),
        list("External tenants", tenant, [name, text("domain", "Domain"), text("id", "Tenant ID")], {
          rows: tenant.external_tenants, facts: { "Shared channel tenants at last calculation": figure("external_tenants") },
          note: "These are your outbound profiles. Shared channel connections can include other tenants.",
        }),
        list("Teams apps outside the store", installs, [name, text("distribution", "Distribution", true)], {
          badge: installs.total_installs == null || installs.builtin_installs == null ? "Unknown"
            : reading(installs.total_installs - installs.builtin_installs),
          facts: { "All entries including features": installs.total_installs, "Store entries": installs.builtin_installs },
          note: "Only non-store entries are listed by name. The store count can include Teams features and third-party apps.",
        }),
        list("Guests sponsored", s.guests_sponsored, guestColumns, { limit: Infinity }),
      ],
    },
    {
      title: "Files, mail and calendars",
      topics: [
        list("SharePoint sites", s.group_sites, [fileName, text("group", "Group", true)], {
          note: "Sites connected to groups you own, not every site you can access.",
        }),
        {
          title: "OneDrive", badge: !s.onedrive.available ? "Not collected" : reading(account?.used_gb, " GB"),
          note: s.onedrive.reason ?? (account ? "Details for your largest reported account." : "No account matched you in the report."),
          facts: account ? {
            Used: reading(account.used_gb, " GB"), Allocated: reading(account.allocated_gb, " GB"),
            "Quota used": reading(account.used_percent, "%"), Files: account.files, "Active files": account.active_files,
            "Last activity": account.last_activity && fmtDate(account.last_activity),
            "All accounts at last calculation": figure("onedrive_gb"),
          } : undefined,
        },
        list("Loop and Whiteboard files", files, [
          fileName, text("kind", "Kind", true), text("location", "Location", true), date("modified_at", "Modified"),
        ], {
          facts: { Loop: fileCount("loop"), Whiteboard: fileCount("whiteboard") },
          note: "The file search can be incomplete. The newest matches are returned first.",
        }),
        {
          title: "Lists in OneDrive",
          badge: files.lists_read ? reading(files.lists) : column("onedrive_lists")?.available ? "Unknown" : "Not collected",
          note: files.lists_read ? "Only the number of personal lists is collected. System lists are excluded."
            : "No personal list count was read for this account.",
        },
        {
          title: "Mailbox", badge: mailbox,
          facts: { Used: mailbox, "Quota used": figure("mailbox_percent") },
          note: "Storage from your mailbox usage report. A percentage needs a known mailbox quota.",
        },
        list("Calendar sharing", calendar, [
          name, text("address", "Address"), text("role", "Permission", true),
          { key: "scope", header: "Audience", filter: "select", accessor: (r) =>
            r.default_entry ? "Default" : r.external ? "External" : "Internal" },
        ], {
          rows: !calendar.withheld && calendarRead ? calendar.items : [],
          badge: calendarRead ? reading(calendar.permission_count) : "Unknown",
          facts: calendarRead ? { "Shared with": calendar.permission_count, External: calendar.external_count } : undefined,
          note: !calendarRead ? "Your calendar permissions could not be checked."
            : calendar.withheld ? "Recipient details are withheld."
            : calendar.truncated ? "The collected permissions list may be incomplete." : undefined,
        }),
        list("Bookings calendars", s.bookings, [
          name, text("role", "Your role", true),
          { key: "appointments", header: "Appointments (90 days)", type: "number",
            accessor: (r) => r.appointments_past_90_days as number | null },
        ]),
      ],
    },
    {
      title: "Apps, Power Platform and Power BI",
      topics: [
        list("Apps owned", s.apps_owned, [name, text("kind", "Kind", true), date("credentials_next_expiry", "Credential expiry")],
          { limit: Infinity, note: "Up to 200 app registrations and 200 service principals." }),
        platform("Power Apps", "Power App", "power_apps"),
        platform("Power Automate flows", "Power Automate flow", "power_automate"),
        platform("Connections created", "Connection"),
        list("Power BI items owned", s.power_bi, [name, text("type", "Type", true), text("workspace", "Workspace", true)],
          { facts: { "Total owned at last calculation": figure("pbi_items") } }),
        list("Power BI items shared widely", s.power_bi, [
          name, text("type", "Type", true), text("share_kind", "Shared with", true), text("access_right", "Access", true),
        ], { rows: s.power_bi.widely_shared }),
      ],
    },
  ];
}
