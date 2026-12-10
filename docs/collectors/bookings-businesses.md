# Collector: `bookings.businesses` (Bookings)

Every Bookings calendar in the tenant with its staff and roles, and appointment counts for the last
year. It feeds the Bookings page, the Overview Bookings figures and the "Bookings calendar named
after the organisation" concern. Source: `worker/collectors/bookings_businesses.py`.

| | |
|---|---|
| Endpoints | `GET /v1.0/solutions/bookingBusinesses` (optionally `?query=`); `GET /v1.0/solutions/bookingBusinesses/{id}`; `GET …/{id}/staffMembers` (header `Prefer: include-unknown-enum-members`); `GET …/{id}/calendarView?start=&end=`. Details and staff go through `POST /v1.0/$batch` |
| Version | v1.0 |
| Application permissions | **`Bookings.Read.All`** (`BookingsAppointment.ReadWrite.All` is least privileged for the details call but is a write permission, so it is not asked for) |
| Licence | None checked. A tenant without Bookings simply returns no calendars |
| Depends on | Nothing |
| Default schedule | Weekly |
| Tables | `bookings_businesses` (key `id`, the calendar's SMTP address), `bookings_staff` (key `business_id` + `id`) |
| Change log | Calendar: `display_name`, `email`, `is_published`, `business_type`. Staff member: `role`, `membership_status`, `email_address` |

Checked against Microsoft Learn on 8 December 2026 (recorded in the module docstring and
`DECISIONS.md`).

## How it runs

1. **List.** `enumerate_businesses` calls the list endpoint with no `query`. Graph returns at most
   500 businesses (`LIST_LIMIT`) and no paging, so a list of 500 or more (`is_full`) is split: one
   call per character of `abcdefghijklmnopqrstuvwxyz0123456789` appended to the query (`query=a` …
   `query=9`), and again one level deeper (`query=aa` …) for any of those that also come back full.
   `MAX_QUERY_DEPTH` is 2, so at most 1 + 36 + 1,296 list calls. Each level runs concurrently
   under the Bookings semaphore.
2. **Details and staff.** Calendar IDs are sorted and taken 10 at a time (`BUSINESSES_PER_BATCH`);
   each calendar adds two `$batch` items (details, staff members), so one batch is 20 items, the
   Graph maximum. Staff lists that continue (`@odata.nextLink`) are followed with `graph.paged`
   (a calendar has at most 100 staff).
3. **Appointments.** One `calendarView` read per calendar for the window from 365 days before the
   run (`WINDOW_DAYS`) to 90 days after it (`UPCOMING_DAYS`), UTC with a `Z`. Appointments are not
   stored (they carry customer contact details); only counts and two dates.
4. **Write.** Calendars and staff upsert after each chunk of 10, then a checkpoint is saved.

## Batch size and concurrency

* `$batch`: 10 calendars per batch (20 items).
* Concurrency: a semaphore of **4** (`BOOKINGS_CONCURRENCY`, Microsoft's published Bookings limit)
  wraps every list call, batch and calendarView read. The Graph host gate (15) sits above it.

## Appointment figures (`appointment_summary`)

An appointment is de-duplicated by ID, then counted as past when `start <= now` (so one that has
just started is past) and upcoming otherwise.

| Column | Rule |
|---|---|
| `appointments_in_window` | Past appointments in the 365-day window |
| `appointments_past_30_days` | Past appointments with `start >= now - 30 days` |
| `appointments_past_90_days` | Past appointments with `start >= now - 90 days` |
| `activity_state` (API) | Active < 90 days since the last appointment, Dormant < 180, Inactive < 365, Stale ≥ 365 (or none in the 365-day window); bands editable in Settings; `unknown` when appointments were not read |
| `appointments_upcoming` | Appointments with `start > now` (within 90 days) |
| `last_appointment_at` | Latest past start |
| `next_appointment_at` | Earliest upcoming start |
| `appointment_window_days` | 365 |

`startDateTime` is a `dateTimeTimeZone`; an IANA zone is honoured, an unknown name (such as a
Windows zone name) is read as UTC. When calendarView fails for one calendar the eight appointment
columns are `NULL` (`NO_APPOINTMENTS`) and the failure is counted.

## Change detection

* **Full enumeration, no delta.** The list is read every run; there is no watermark.
* **Checkpoint.** After every chunk of 10 calendars `done_through` (the last ID of the chunk) is
  saved. A resumed run skips IDs at or before it, and the sweep counts a row as seen from the run
  the enumeration began in, so rows written before the restart survive. The checkpoint is cleared
  when the run ends `succeeded` or `partial`.
* **Deletions.** Both tables are tracked (`ctx.track`), so rows not seen are soft-deleted by the
  runner (`worker/collectors/runner.py`, `_run_one`) only when the run is `succeeded` and
  `complete`. `complete` is `list_complete and no failures`.
* **Caps.** The list call's own cap is 500 per query. If a query at depth 2 (two characters) still
  returns 500 the list is not complete: the run is **partial**, nothing is swept, and the detail
  says "Some Bookings list queries still returned the 500-calendar maximum, so some calendars may
  be missing. Nothing was removed this run." Staff are capped by Graph at 100 per calendar.

## Identity resolution

`shared.principals.Resolver` (see [calculations](../calculations.md#principal-resolution)) maps:

* the calendar's `email` (or, when absent, its ID, which is an SMTP address) to
  `bookings_businesses.mailbox_user_id`;
* each staff member's `emailAddress` to `bookings_staff.user_id`.

Both are looked up in `principals` by lower-cased address (kinds in priority order object ID, UPN,
SMTP, proxy). An address with no match leaves the column `NULL`: the row is still stored with the
original `email` / `email_address`, and the count goes into the run detail `principals`
(`identifiers`, `resolved`, `unresolved`, `concealed`, `empty`, `unresolved_sample` of up to 20).
Unresolved addresses never fail the run.

## Skipped and partial

* A 403 or a licence error from Graph ends the run **skipped** (runner: `GraphPermissionError` or
  `GraphLicenceError`), with the Setup guide link.
* The start gate also skips it when `Bookings.Read.All` is not in the token (`worker/collectors/prereq.py`).
* A 404 on a calendar's details (deleted between the list and the read) is ignored silently.
* Any other per-calendar error (details, staff or appointments) is collected in `failures`; the
  run is **partial**, the rest are written, and nothing is swept.

## Live check

Endpoints checked against Microsoft Learn on 8 December 2026. The 0.2.0 release (phase 1, which
includes this collector) is recorded in `CHANGELOG.md` as "checked live against the test tenant by
the maintainer"; no separate per-collector result is recorded.

Run it on its own: `python -m worker.run bookings.businesses`.
