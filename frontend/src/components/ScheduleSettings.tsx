import CollapsibleCard from "./CollapsibleCard";
import DataTable from "./DataTable";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { CollectorSchedule, RunRequestResult, ScheduleConfig } from "../api/types";
import {
  DAY_NAMES,
  SCHEDULE_LABEL,
  fmtWhen,
  queuedMessage,
  stateLook,
} from "../lib/runStatus";

interface Note {
  ok: boolean;
  text: string;
}

function noteClass(ok: boolean): string {
  return ok
    ? "bg-green-50 text-green-700 dark:bg-green-900/20 dark:text-green-400"
    : "bg-red-50 text-red-700 dark:bg-red-900/20 dark:text-red-400";
}

function errText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

/**
 * Collection schedule (issue #6): the weekly full run, in the organisation's
 * time zone, and a per-collector override. Rendered from SettingsPage; it
 * loads and saves on its own so the page's main form is untouched.
 */
export default function ScheduleSettings() {
  const [schedule, setSchedule] = useState<ScheduleConfig | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [enabled, setEnabled] = useState(true);
  const [day, setDay] = useState(5);
  const [time, setTime] = useState("01:00");
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState<Note | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  function apply(s: ScheduleConfig) {
    setSchedule(s);
    setEnabled(s.enabled);
    setDay(s.day_of_week);
    setTime(s.time);
  }

  useEffect(() => {
    api<ScheduleConfig>("/admin/schedule")
      .then(apply)
      .catch((err) => setLoadError(errText(err, "Couldn't load the schedule.")));
  }, []);

  async function save() {
    setSaving(true);
    setNote(null);
    try {
      apply(
        await api<ScheduleConfig>("/admin/schedule", {
          method: "PUT",
          body: JSON.stringify({ enabled, day_of_week: day, time }),
        }),
      );
      setNote({ ok: true, text: "Schedule saved." });
    } catch (err) {
      setNote({ ok: false, text: `Not saved — ${errText(err, "try again")}.` });
    } finally {
      setSaving(false);
    }
  }

  async function setOverride(c: CollectorSchedule, value: string) {
    setNote(null);
    try {
      apply(
        await api<ScheduleConfig>(`/admin/collectors/${encodeURIComponent(c.id)}/schedule`, {
          method: "PUT",
          body: JSON.stringify({ schedule: value === "" ? null : value }),
        }),
      );
      setNote({
        ok: true,
        text: `${c.title}: ${value === "" ? `back to its default (${(SCHEDULE_LABEL[c.default_schedule] ?? c.default_schedule).toLowerCase()})` : (SCHEDULE_LABEL[value] ?? value).toLowerCase()}.`,
      });
    } catch (err) {
      setNote({ ok: false, text: `${c.title} not changed — ${errText(err, "try again")}.` });
    }
  }

  async function run(c: CollectorSchedule | null) {
    const what = c ? `Run ${c.title}` : "Run now";
    setBusy(c?.id ?? "*");
    setNote(null);
    try {
      const res = await api<RunRequestResult>("/admin/runs", {
        method: "POST",
        body: JSON.stringify({ collector_id: c?.id ?? null }),
      });
      setNote({ ok: true, text: queuedMessage(res.deduplicated, res.ahead, what) });
    } catch (err) {
      setNote({ ok: false, text: `${what} couldn't be queued — ${errText(err, "try again")}.` });
    } finally {
      setBusy(null);
    }
  }

  const summary = !schedule ? undefined : enabled ? `Weekly, ${DAY_NAMES[day] ?? ""} ${time}` : "Scheduled runs off";

  return (
    <CollapsibleCard id="schedule" title="Collection schedule" summary={summary} bodyClassName="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            One full collection a week by default, in your organisation&rsquo;s time zone. Set
            a collector to run more or less often below. Results are in{" "}
            <Link to="/run-history" className="font-medium text-brand-700 hover:underline dark:text-brand-400">
              Run history
            </Link>
            .
          </p>
        </div>
        <button
          type="button"
          onClick={() => run(null)}
          disabled={busy !== null || !schedule}
          className="btn-secondary"
        >
          {busy === "*" ? "Queuing…" : "Run now"}
        </button>
      </div>

      {loadError && (
        <div className={`rounded-lg px-4 py-3 text-sm ${noteClass(false)}`}>○ {loadError}</div>
      )}

      {schedule && (
        <>
          <div className="grid max-w-3xl gap-4 sm:grid-cols-3">
            <label className="flex items-center gap-2 self-end pb-2 text-sm font-medium text-slate-700 dark:text-slate-300">
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500 dark:border-slate-600 dark:bg-slate-900"
              />
              Run on a schedule
            </label>
            <div>
              <label htmlFor="sched-day" className="mb-1 block text-sm font-medium text-slate-700 dark:text-slate-300">
                Weekly run on
              </label>
              <select
                id="sched-day"
                value={day}
                onChange={(e) => setDay(Number(e.target.value))}
                disabled={!enabled}
                className="input disabled:opacity-60"
              >
                {DAY_NAMES.map((name, i) => (
                  <option key={name} value={i}>
                    {name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="sched-time" className="mb-1 block text-sm font-medium text-slate-700 dark:text-slate-300">
                At
              </label>
              <input
                id="sched-time"
                type="time"
                value={time}
                onChange={(e) => setTime(e.target.value)}
                disabled={!enabled}
                className="input disabled:opacity-60"
              />
            </div>
          </div>
          <p className="text-xs text-slate-400 dark:text-slate-500">
            Times are in {schedule.time_zone} (change it under Your organisation → Time zone).{" "}
            {schedule.enabled && schedule.next_run_at
              ? `Next full run: ${fmtWhen(schedule.next_run_at, schedule.time_zone)}.`
              : "Nothing runs on a schedule while this is off; Run now still works."}{" "}
            Daily collectors run every day at the same time.
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" onClick={save} disabled={saving} className="btn-primary">
              {saving ? "Saving…" : "Save"}
            </button>
          </div>

          {note && (
            <div role="status" className={`rounded-lg px-4 py-3 text-sm ${noteClass(note.ok)}`}>
              {note.ok ? "● " : "○ "}
              {note.text}
            </div>
          )}

          <div className="border-t border-slate-200 pt-5 dark:border-slate-700">
            <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200">
              Per-collector schedule
            </h3>
            <p className="mt-1 text-xs text-slate-400 dark:text-slate-500">
              Changes save straight away. <span className="font-medium">Off</span> means the
              collector isn&rsquo;t collected on a schedule or by Run now; its own Run button
              still works.
            </p>
          </div>

          {schedule.collectors.length === 0 ? (
            <div className="rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:bg-amber-900/20 dark:text-amber-400">
              No collectors are registered yet. They arrive phase by phase, starting with
              tenant.organisation; each appears here once it&rsquo;s built.
            </div>
          ) : (
            <DataTable
              filterable
              rows={schedule.collectors}
              getRowKey={(c) => c.id}
              initialSort={{ key: "collector", dir: "asc" }}
              columns={[
                {
                  key: "collector",
                  header: "Collector",
                  accessor: (c) => c.title,
                  render: (c) => (
                    <>
                      <div className="font-medium text-slate-800 dark:text-slate-100">{c.title}</div>
                      <code className="text-xs text-slate-400 dark:text-slate-500">{c.id}</code>
                    </>
                  ),
                },
                {
                  key: "default",
                  header: "Default",
                  filter: "select",
                  accessor: (c) => SCHEDULE_LABEL[c.default_schedule] ?? c.default_schedule,
                },
                {
                  key: "schedule",
                  header: "Schedule",
                  filter: "select",
                  accessor: (c) => (c.override ? SCHEDULE_LABEL[c.override] ?? c.override : "Use default"),
                  render: (c) => (
                    <>
                      <select
                        value={c.override ?? ""}
                        onChange={(e) => setOverride(c, e.target.value)}
                        aria-label={`Schedule for ${c.title}`}
                        className="input w-auto py-1.5"
                      >
                        <option value="">
                          Use default ({(SCHEDULE_LABEL[c.default_schedule] ?? c.default_schedule).toLowerCase()})
                        </option>
                        {schedule.choices.map((v) => (
                          <option key={v} value={v}>
                            {SCHEDULE_LABEL[v] ?? v}
                          </option>
                        ))}
                      </select>
                      {c.schedule_note && (
                        <p className="mt-1 max-w-xs text-xs text-slate-500 dark:text-slate-400">
                          <span aria-hidden>ⓘ </span>
                          {c.schedule_note}
                        </p>
                      )}
                    </>
                  ),
                },
                {
                  key: "last",
                  header: "Last run",
                  filter: "select",
                  accessor: (c) => (c.last_status ? stateLook(c.last_status).word : "Not run yet"),
                  render: (c) => {
                    const last = stateLook(c.last_status);
                    return c.last_status ? (
                      <span className="whitespace-nowrap">
                        <span className={last.tone}>
                          <span aria-hidden>{last.mark} </span>
                          {last.word}
                        </span>
                        <span className="text-xs text-slate-400 dark:text-slate-500">
                          {" "}
                          · {fmtWhen(c.last_run_at, schedule.time_zone)}
                        </span>
                      </span>
                    ) : (
                      <span className="text-slate-400 dark:text-slate-500">Not run yet</span>
                    );
                  },
                },
                {
                  key: "run",
                  header: "",
                  filterable: false,
                  align: "right",
                  render: (c) => (
                    <button
                      type="button"
                      onClick={() => run(c)}
                      disabled={busy !== null}
                      className="whitespace-nowrap rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-700"
                    >
                      {busy === c.id ? "Queuing…" : `Run ${c.title}`}
                    </button>
                  ),
                },
              ]}
            />
          )}
        </>
      )}
    </CollapsibleCard>
  );
}
