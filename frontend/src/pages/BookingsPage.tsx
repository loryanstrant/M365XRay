import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import DataTable, { type Column } from "../components/DataTable";
import { LoadDemoDataButton } from "../components/DemoDataCard";
import BarList from "../components/BarList";
import ChartCard from "../components/ChartCard";
import ConcernFilterBanner, { useConcernParam } from "../components/ConcernFilterBanner";
import EmptyState from "../components/EmptyState";
import KpiCard from "../components/KpiCard";
import PersonFilterChip, { usePersonParam } from "../components/PersonFilterChip";
import { useDemoStatus } from "../hooks/useDemoStatus";
import { fmtDate, fmtDateTime } from "../lib/format";

// Types for /inventory/bookings (api/routers/bookings.py). Kept beside the page so the
// shared api/types.ts isn't a merge hot spot.
export interface BookingBusinessRow {
  id: string;
  display_name: string | null;
  email: string | null;
  mailbox_user_id: string | null;
  business_type: string | null;
  is_published: boolean | null;
  public_url: string | null;
  web_site_url: string | null;
  created_date_time: string | null;
  staff_count: number | null;
  administrator_count: number | null;
  appointment_window_days: number | null;
  appointments_past_30_days: number | null;
  appointments_past_90_days: number | null;
  appointments_in_window: number | null;
  appointments_upcoming: number | null;
  last_appointment_at: string | null;
  next_appointment_at: string | null;
  days_since_last_appointment: number | null;
  named_after_organisation: boolean;
  naming_match: string | null;
  demo: boolean;
}

export interface BookingsView {
  businesses: BookingBusinessRow[];
  summary: {
    calendars: number;
    published: number;
    staff: number;
    appointments_past_90_days: number;
    appointments_upcoming: number;
    without_appointments: number;
    named_after_organisation: number;
  };
  naming: {
    organisation_name: string | null;
    organisation_match: string | null;
    acronyms: string[];
  };
  freshness: {
    collected_at: string | null;
    last_success_at: string | null;
    last_run_at: string | null;
    last_run_status: "succeeded" | "partial" | "failed" | "skipped" | "running" | null;
    last_run_reason: string | null;
  };
}

interface StaffMember {
  id: string;
  display_name: string | null;
  email_address: string | null;
  user_id: string | null;
  role: string | null;
  membership_status: string | null;
  availability_is_affected_by_personal_calendar: boolean | null;
  use_business_hours: boolean | null;
}

interface StaffView {
  business_id: string;
  display_name: string | null;
  staff: StaffMember[];
}

/** Bookings staff roles in the words the Bookings app uses. */
const ROLE_LABEL: Record<string, string> = {
  administrator: "Administrator",
  scheduler: "Scheduler",
  teamMember: "Team member",
  viewer: "Viewer",
  guest: "Guest",
  externalGuest: "External guest",
};

const MEMBERSHIP: Record<string, { mark: string; word: string }> = {
  active: { mark: "●", word: "Active" },
  pendingAcceptance: { mark: "◐", word: "Invitation pending" },
  rejectedByStaff: { mark: "○", word: "Declined" },
};

const TONE = {
  good: "text-emerald-700 dark:text-emerald-400",
  warn: "text-amber-700 dark:text-amber-400",
  bad: "text-red-700 dark:text-red-400",
  muted: "text-slate-500 dark:text-slate-400",
};

/** How recently a calendar was used, as shape plus word. */
function activity(row: BookingBusinessRow): { mark: string; word: string; tone: string } {
  if (row.appointment_window_days === null) {
    return { mark: "?", word: "Not read", tone: TONE.muted };
  }
  const d = row.days_since_last_appointment;
  if (d === null) {
    return { mark: "○", word: `None in ${row.appointment_window_days} days`, tone: TONE.bad };
  }
  if (d <= 30) return { mark: "●", word: "Active", tone: TONE.good };
  if (d <= 90) return { mark: "◐", word: "Quiet", tone: TONE.warn };
  return { mark: "○", word: "Dormant", tone: TONE.bad };
}

/** The page's activity bands, in the order the chart lists them. */
const BAND_ORDER = ["Active", "Quiet", "Dormant", "None in the window", "Not read"] as const;

/** Chart band label: the "None in N days" word is shown as one band whatever the window. */
function bandOf(row: BookingBusinessRow): (typeof BAND_ORDER)[number] {
  const word = activity(row).word;
  return word.startsWith("None in") ? "None in the window" : (word as (typeof BAND_ORDER)[number]);
}

const STAFF_COLUMNS: Column<StaffMember>[] = [
  {
    key: "name",
    header: "Name",
    accessor: (m) => m.display_name ?? m.email_address,
    render: (m) =>
      m.user_id ? (
        <Link
          to={`/users/${m.user_id}`}
          className="font-medium text-brand-600 hover:underline dark:text-brand-400"
        >
          {m.display_name ?? m.email_address}
        </Link>
      ) : (
        <span className="font-medium">{m.display_name ?? "—"}</span>
      ),
  },
  { key: "email", header: "Email", accessor: (m) => m.email_address },
  {
    key: "role",
    header: "Role",
    filter: "select",
    accessor: (m) => ROLE_LABEL[m.role ?? ""] ?? m.role,
  },
  {
    key: "membership",
    header: "Membership",
    filter: "select",
    accessor: (m) => MEMBERSHIP[m.membership_status ?? ""]?.word ?? m.membership_status,
    render: (m) => {
      const ms = MEMBERSHIP[m.membership_status ?? ""];
      return ms ? (
        <Mark mark={ms.mark} word={ms.word} tone={m.membership_status === "active" ? TONE.good : TONE.warn} />
      ) : (
        (m.membership_status ?? "—")
      );
    },
  },
  {
    key: "availability",
    header: "Availability",
    filter: "select",
    accessor: (m) => (m.use_business_hours === false ? "Own hours" : "Business hours"),
    render: (m) =>
      `${m.use_business_hours === false ? "Own hours" : "Business hours"}${
        m.availability_is_affected_by_personal_calendar ? " · checks their calendar" : ""
      }`,
  },
];

function Mark({ mark, word, tone }: { mark: string; word: string; tone: string }) {
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap ${tone}`}>
      <span aria-hidden>{mark}</span> {word}
    </span>
  );
}

function num(value: number | null): string {
  return value === null ? "—" : value.toLocaleString();
}

export default function BookingsPage() {
  const { user } = useAuth();
  const { demoLoaded } = useDemoStatus();
  const concern = useConcernParam();
  const isAdmin = Boolean(user?.is_admin);

  const [data, setData] = useState<BookingsView | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [staff, setStaff] = useState<StaffView | null>(null);
  const [staffError, setStaffError] = useState<string | null>(null);

  // `?user_id=` lists the calendars one person is the mailbox or a staff member of (drill-through, issue #58).
  const personId = usePersonParam("user_id");

  useEffect(() => {
    let live = true;
    const qs = new URLSearchParams();
    if (concern) qs.set("concern", concern);
    if (personId) qs.set("user_id", personId);
    api<BookingsView>(`/inventory/bookings${qs.toString() ? `?${qs}` : ""}`)
      .then((d) => {
        if (!live) return;
        setData(d);
        setSelected((s) => (s && d.businesses.some((b) => b.id === s) ? s : null));
      })
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 403) setForbidden(true);
        else setError(e instanceof Error ? e.message : "Couldn't load Bookings");
      });
    return () => {
      live = false;
    };
  }, [demoLoaded, concern, personId]);

  useEffect(() => {
    if (!selected) {
      setStaff(null);
      return;
    }
    let live = true;
    setStaffError(null);
    api<StaffView>(`/inventory/bookings/${encodeURIComponent(selected)}/staff`)
      .then((d) => live && setStaff(d))
      .catch((e) => live && setStaffError(e instanceof Error ? e.message : "Couldn't load staff"));
    return () => {
      live = false;
    };
  }, [selected]);

  useEffect(() => {
    if (!selected) return;
    document.getElementById("booking-details")?.scrollIntoView({ block: "start" });
    document.getElementById("back-to-calendars")?.focus({ preventScroll: true });
  }, [selected]);

  const columns = useMemo<Column<BookingBusinessRow>[]>(
    () => [
      {
        key: "name",
        header: "Calendar",
        accessor: (r) => r.display_name ?? r.id,
        fill: true,
        render: (r) => (
          <button
            type="button"
            className="block w-full min-w-0 text-left"
            aria-expanded={selected === r.id}
            onClick={(event) => {
              event.stopPropagation();
              setSelected((cur) => (cur === r.id ? null : r.id));
            }}
          >
            <span className="block truncate font-medium text-brand-700 hover:underline dark:text-brand-300">
              {r.display_name ?? r.id}
            </span>
            <span className="block truncate text-xs text-slate-500 dark:text-slate-400">
              {r.email ?? r.id}
            </span>
          </button>
        ),
      },
      {
        key: "published",
        header: "Booking page",
        accessor: (r) => (r.is_published ? "Published" : "Not published"),
        filter: "select",
        render: (r) =>
          r.is_published ? (
            <Mark mark="●" word="Published" tone={TONE.good} />
          ) : (
            <Mark mark="○" word="Not published" tone={TONE.muted} />
          ),
      },
      {
        key: "staff",
        header: "Staff",
        type: "number",
        align: "right",
        accessor: (r) => r.staff_count,
        filterable: false,
      },
      {
        key: "past90",
        header: "Last 90 days",
        type: "number",
        align: "right",
        accessor: (r) => r.appointments_past_90_days,
        filterable: false,
      },
      {
        key: "upcoming",
        header: "Upcoming",
        type: "number",
        align: "right",
        accessor: (r) => r.appointments_upcoming,
        filterable: false,
      },
      {
        key: "last",
        header: "Last appointment",
        type: "date",
        accessor: (r) => r.last_appointment_at,
        render: (r) => fmtDate(r.last_appointment_at),
        filterable: false,
      },
      {
        key: "days",
        header: "Days since",
        type: "number",
        align: "right",
        accessor: (r) => r.days_since_last_appointment,
        filterable: false,
        render: (r) => num(r.days_since_last_appointment),
      },
      {
        key: "activity",
        header: "Activity",
        accessor: (r) => activity(r).word,
        filter: "select",
        render: (r) => <Mark {...activity(r)} />,
      },
      {
        key: "naming",
        header: "Naming",
        accessor: (r) => (r.named_after_organisation ? "Named after the organisation" : "Other name"),
        filter: "select",
        render: (r) =>
          r.named_after_organisation ? (
            <span title={r.naming_match ? `Matches “${r.naming_match}”` : undefined}>
              <Mark mark="◆" word="Named after the organisation" tone={TONE.warn} />
            </span>
          ) : (
            <Mark mark="◇" word="Other name" tone={TONE.muted} />
          ),
      },
    ],
    [selected],
  );

  const topCalendars = useMemo(
    () =>
      [...(data?.businesses ?? [])]
        .filter((b) => (b.appointments_past_90_days ?? 0) > 0)
        .sort(
          (a, b) =>
            (b.appointments_past_90_days ?? 0) - (a.appointments_past_90_days ?? 0) ||
            (a.display_name ?? a.id).localeCompare(b.display_name ?? b.id),
        )
        .slice(0, 5),
    [data],
  );
  const bandCounts = useMemo(() => {
    const counts: Record<string, number> = Object.fromEntries(BAND_ORDER.map((b) => [b, 0]));
    for (const b of data?.businesses ?? []) counts[bandOf(b)] += 1;
    return counts;
  }, [data]);

  const s = data?.summary;
  const naming = data?.naming;
  const chosen = data?.businesses.find((b) => b.id === selected) ?? null;

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Bookings</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Every Bookings calendar in the organisation: who staffs it, how busy it is and when it
          was last used. Select a calendar to see its staff.
        </p>
        {data?.freshness.collected_at && (
          <p className="mt-1 text-xs text-slate-400 dark:text-slate-500">
            Collected {fmtDateTime(data.freshness.collected_at)}
          </p>
        )}
      </div>

      <ConcernFilterBanner />
      <PersonFilterChip param="user_id" what="calendars they staff or hold the mailbox of" />

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {error}
        </div>
      )}

      {forbidden && (
        <EmptyState title="Organisation-wide views aren't included in your access">
          Ask your administrator if you need the Bookings view.
        </EmptyState>
      )}

      {data && data.businesses.length === 0 && (
        <>
          <EmptyState title="No Bookings calendars yet">
            This page fills in once the Bookings collector (
            <code className="font-mono text-xs">bookings.businesses</code>) has run. If it has run
            and found nothing, the organisation has no Bookings calendars.
            {data.freshness.last_run_status && data.freshness.last_run_reason && (
              <span className="mt-2 block">Last run: {data.freshness.last_run_reason}</span>
            )}
          </EmptyState>
          {isAdmin && demoLoaded === false && (
            <div className="flex flex-wrap gap-3">
              <LoadDemoDataButton />
            </div>
          )}
        </>
      )}

      {data && s && data.businesses.length > 0 && (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
            <KpiCard label="Calendars" value={s.calendars} hint={`${s.published} published`} />
            <KpiCard label="Staff" value={s.staff} hint="Across all calendars" />
            <KpiCard
              label="Appointments"
              value={s.appointments_past_90_days.toLocaleString()}
              hint="Last 90 days"
            />
            <KpiCard
              label="Upcoming"
              value={s.appointments_upcoming.toLocaleString()}
              hint="Next 90 days"
            />
            <KpiCard
              label="Unused calendars"
              value={s.without_appointments}
              hint="No appointment in a year"
              info="Calendars with no appointment in the 365 days the collector reads. Calendars whose appointments couldn't be read aren't counted."
            />
            <KpiCard
              label="Named after the organisation"
              value={s.named_after_organisation}
              hint="Naming check"
              info="Calendars whose name contains the organisation's name or one of the acronyms set in Settings."
            />
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <ChartCard
              title="Most used calendars"
              subtitle="Top 5 by appointments in the last 90 days"
              info="Calendars ranked by appointments in the last 90 days. Calendars with none in that time aren't listed."
            >
              <BarList
                empty="No appointments in the last 90 days."
                onPick={(k) => setSelected((cur) => (cur === k ? null : k))}
                active={selected ?? undefined}
                rows={topCalendars.map((b) => ({
                  key: b.id,
                  label: b.display_name ?? b.id,
                  value: b.appointments_past_90_days ?? 0,
                }))}
              />
            </ChartCard>
            <ChartCard
              title="Calendars by activity"
              info="Active: last appointment within 30 days. Quiet: within 90 days. Dormant: longer ago. None in the window: no appointment in the days the collector reads. Not read: the appointments couldn't be read."
            >
              <BarList
                total={data.businesses.length}
                rows={BAND_ORDER.map((b) => ({ key: b, label: b, value: bandCounts[b] }))}
              />
            </ChartCard>
          </div>

          <div id="booking-calendars" className="card scroll-mt-20 p-4">
            <DataTable
              columns={columns}
              rows={data.businesses}
              getRowKey={(r) => r.id}
              initialSort={{ key: "name", dir: "asc" }}
              filterable
              searchPlaceholder="Search calendars"
              onRowClick={(r) => setSelected((cur) => (cur === r.id ? null : r.id))}
              rowClassName={(r) =>
                `cursor-pointer ${r.id === selected ? "bg-brand-50 dark:bg-brand-900/30" : ""}`
              }
            />
            <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
              Naming check: a name containing{" "}
              {naming?.organisation_match ? (
                <span className="font-medium">“{naming.organisation_match}”</span>
              ) : (
                "the organisation name (once Organisation has run)"
              )}
              {naming && naming.acronyms.length > 0 && (
                <>
                  {" "}or{" "}
                  {naming.acronyms.map((a, i) => (
                    <span key={a}>
                      {i > 0 && ", "}
                      <span className="font-medium">“{a}”</span>
                    </span>
                  ))}
                </>
              )}
              .{" "}
              {isAdmin && (
                <Link to="/settings#bookings-naming" className="text-brand-600 hover:underline dark:text-brand-400">
                  Change the acronyms in Settings
                </Link>
              )}
            </p>
          </div>

          {chosen && (
            <div id="booking-details" className="card scroll-mt-20 p-4" data-testid="bookings-staff">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="text-lg font-semibold">{chosen.display_name ?? chosen.id}</h2>
                  <p className="text-sm text-slate-500 dark:text-slate-400">
                    {chosen.business_type ?? "Bookings calendar"} · created{" "}
                    {fmtDate(chosen.created_date_time)}
                    {chosen.next_appointment_at &&
                      ` · next appointment ${fmtDateTime(chosen.next_appointment_at)}`}
                  </p>
                </div>
                <div className="flex flex-wrap gap-3 text-sm">
                  <a id="back-to-calendars" href="#booking-calendars" className="text-brand-700 hover:underline dark:text-brand-300">
                    Back to calendars
                  </a>
                  {chosen.mailbox_user_id && (
                    <Link
                      to={`/users/${chosen.mailbox_user_id}`}
                      className="text-brand-600 hover:underline dark:text-brand-400"
                    >
                      Calendar mailbox
                    </Link>
                  )}
                  {chosen.public_url && (
                    <a
                      href={chosen.public_url}
                      target="_blank"
                      rel="noreferrer"
                      className="text-brand-600 hover:underline dark:text-brand-400"
                    >
                      Booking page ↗
                    </a>
                  )}
                </div>
              </div>

              {staffError && (
                <div className="mt-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
                  {staffError}
                </div>
              )}
              {!staff && !staffError && <div className="muted mt-4 text-sm">Loading staff…</div>}
              {staff && staff.business_id === chosen.id && staff.staff.length === 0 && (
                <EmptyState className="mt-4" title="No staff">
                  This calendar has no staff members.
                </EmptyState>
              )}
              {staff && staff.business_id === chosen.id && staff.staff.length > 0 && (
                <div className="-mx-4 mt-4">
                  <DataTable
                    columns={STAFF_COLUMNS}
                    rows={staff.staff}
                    getRowKey={(m) => m.id}
                    searchPlaceholder="Search staff"
                  />
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
