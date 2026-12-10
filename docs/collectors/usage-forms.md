# Collector: `usage.forms` (Forms activity, beta, optional)

Forms created and answered per user. **Optional and off by default**: the report exists only on the
beta Graph endpoint (v1.0 answers 400), and Microsoft does not support beta endpoints for production
use. It is the thirteenth usage-report collector, built on the same framework as the twelve v1.0 ones;
everything they share (concealed names, identity resolution, change detection, totals) is on
[usage-reports.md](usage-reports.md). Only what is specific to this report is below.

| | |
|---|---|
| Endpoint | `GET https://graph.microsoft.com/beta/reports/getFormsUserActivityUserDetail(period='D30')` (302 to a CSV) |
| Version | **beta** (flagged `detail.beta = true` on every run) |
| Application permissions | `Reports.Read.All`; `ReportSettings.Read.All` (optional) |
| Depends on | `entra.users` |
| Default schedule | Weekly, but the collector is **skipped** while the switch is off |
| Switch | `app_config.forms_usage_enabled`, off by default; Settings, Collection, "Forms usage report (beta)" |
| Tables | `usage_report_rows` (`report_id = forms`), `usage_report_totals` |
| Join key | `User Principal Name` (resolved to the Entra object ID through `principals`; `object_id` is `NULL` and `resolved_by = unresolved` when there is no match; not joinable when names are concealed) |

## Columns kept

Every row also keeps `report_refresh_date`, `last_activity_date`, `period_days` and, when names are
not concealed, `upn` and `display_name`. Stored in `metrics` (JSON, `int`): `forms_created`,
`forms_responded`, `responses_received`.

**The column headers are not confirmed on a live tenant.** They are taken from Microsoft Learn's beta
resource, with a few alternative spellings tried (`Col.aliases`). A header the report lacks gives
`NULL`, never an error, and the run detail lists the headers the report really had
(`detail.report_headers`), so the first live run shows what to correct. The key column
(`User Principal Name`) must exist or the run fails.

## When it is skipped

* The switch is off (the default): "The Forms usage report is off ... Turn on 'Forms usage report
  (beta)' in Settings to collect it."
* Graph answers **400, 403 or 404** for the report: skipped with the HTTP status and Graph's message,
  because a beta report can be removed or changed without notice and some tenants do not serve it.
  Other failures (throttling that outlasts the retries, network errors) fail the run as usual.
* The start gate when `Reports.Read.All` is missing from the token.

## Feeding the classic pages

The rows are in `usage_report_rows` under `report_id = forms`, so the classic "Forms per person"
visuals can read them through the existing usage measure helper
(`_usage("forms_created", "Forms created", "forms", _num("forms_created"))`) and drop their "not
available" note. That change is in `api/routers/classic/overview_people.py` and is left to the
classic-pages owner; nothing here edits the classic pages.

Run it on its own: `python -m worker.run usage.forms`.
