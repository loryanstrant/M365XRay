# Calculations and decisions

Every value M365 X-Ray derives, with its exact rule, thresholds, the Settings key that changes it
and the file that implements it. This describes what the code does. If it differs from
[plan/insights.md](plan/insights.md), the code is right and the difference is a discrepancy to fix
in one of the two. Per-collector behaviour (what is read, change detection, caps) is in
[collectors/](collectors/).

**Teams app scope** (`api/teams_app_inventory.py`, no Settings override). Store IDs in
`CORE_FEATURES` are features. A store ID in `DEFAULT_CANDIDATES` is a likely default
only if its install count equals the number of non-deleted teams with a known app
count and that number is at least 10. Other entries, including unknown publishers,
stay in Other. Apps excludes features but includes likely defaults. Unclassified
per-person and per-team totals still include features. Installation policy is not collected.

**My M365 activity** (`api/routers/footprint.py`). Each organisation median requires
at least 10 distinct reporting members for the same metric, report date and period.
Include reported zeros and exclude invalid or absent readings. No Settings override.

**Service inventory** (`frontend/src/components/ServiceInventory.tsx`). Change is the
current count minus the last comparable snapshot on the UTC day 30 days earlier.
Missing baselines are unavailable, not zero. No Settings override.

Conventions used below:

* "Days" are elapsed time divided by 86,400 seconds. Where the code floors to whole days the text
  says so. `<` and `<=` are stated for every boundary.
* A date with no time of day is treated as midnight UTC (`shared/group_activity.py`, `aware`).
* "Settings key" is the name in `app_config.thresholds` (Settings, Concern thresholds). A value
  outside its range, or one that breaks an ordering rule, is ignored and the default is used
  (`shared/threshold_settings.py`, `effective`).

## Thresholds and Settings keys

Defaults are in `shared/thresholds.py`; the editable ones are `EDITABLE`. The derive steps, the
pages and the concern checks read the effective values through
`shared.threshold_settings.load_thresholds`, so a page state and its concern always agree.

| Settings key | Default | Range | Used by |
|---|---|---|---|
| `app_credential_warn_days` | 90 days | 1 to 365 | App credential state (Expiring when the soonest-expiring valid credential ends in under this many days); concerns `app_credential_expiring`, `app_credential_expired` |
| `own_credential_warn_days` | 30 days | 1 to 365 | X-Ray's own app credential: Admin overview banner and concern `own_app_credential` when the newest credential ends in under this many days (or has ended) |
| `run_stale_days` | 3 days | 1 to 90 | Admin overview and concern `collection_stale`: no collector run succeeded or was partial for this many days |
| `app_unused_days` | 90 days | 7 to 730 | Service principal Unused (no sign-in for this many days or more); concern `sp_unused` |
| `admin_inactive_days` | 90 days | 7 to 730 | Admin activity (Inactive at or above it); concern `inactive_admin` |
| `guest_never_signed_in_grace_days` | 30 days | 1 to 365 | Concern `guest_never_signed_in` |
| `guest_active_days` | 90 days | 7 to 730 | Guest activity (Active below it) |
| `guest_stale_days` | 365 days | 30 to 1,825 | Guest activity (Stale at or above it); concern `guest_inactive` |
| `device_active_days` | 90 days | 7 to 730 | Device state (Active below it); concern `device_stale`. Labelled "Device stale after" in Settings |
| `device_stale_days` | 365 days | 30 to 1,825 | Device state (Dormant at or above it). Labelled "Device dormant after" |
| `bookings_active_days` | 90 days | 7 to 365 | Bookings activity (Active below it) |
| `bookings_dormant_days` | 180 days | 14 to 365 | Bookings activity (Dormant below it) |
| `bookings_inactive_days` | 365 days | 30 to 365 | Bookings activity (Stale at or above it) |
| `shared_channel_external_members` | 1 person | 1 to 1,000 | Concern `shared_channel_external_members` |
| `group_active_days` | 90 days | 7 to 730 | Group activity (Active below it) |
| `group_dormant_days` | 180 days | 14 to 1,095 | Group activity (Dormant below it) |
| `group_inactive_days` | 365 days | 30 to 1,825 | Group activity (Stale at or above it); concern `group_stale` |
| `calendar_mailboxes_per_run` | 50,000 mailboxes | 100 to 400,000 | Calendar sharing collector: most mailboxes read per run ([page](collectors/exchange-calendar-permissions.md)) |
| `calendar_refresh_days` | 7 days | 1 to 90 | Calendar sharing collector: a mailbox's sharing is read again after this many days ([page](collectors/exchange-calendar-permissions.md)) |
| `powerbi_max_workspaces_per_run` | 30,000 workspaces | 100 to 50,000 | Power BI inventory collector: most workspaces scanned per run, in batches of 100 ([page](collectors/powerbi-inventory.md)) |
| `site_stale_days` | 180 days | 30 to 1,825 | SharePoint site activity (Stale at or above it; the overview, the Sites list filter and Site 360 agree); concern `site_stale` |
| `profile_extras_refresh_days` | 7 days | 1 to 90 | Profile photo and To Do collector: a user is read again after this many days |
| `profile_extras_per_run` | 20,000 users | 100 to 500,000 | Profile photo and To Do collector: most users read per run ([page](collectors/users-profile-extras.md)) |
| `licence_at_risk_percent` | 75 % | 1 to 100 | Licence health |
| `licence_nearly_exhausted_percent` | 90 % | 1 to 100 | Licence health |
| `licence_at_risk_seats_left` | 5 seats | 0 to 1,000 | Licence health |
| `licence_nearly_exhausted_seats_left` | 2 seats | 0 to 1,000 | Licence health |

Ordering rules (`ORDERED_PAIRS`; a stored set that breaks one falls back to the defaults for that
pair, and Settings refuses to save it): `guest_active_days < guest_stale_days`,
`device_active_days < device_stale_days`, `bookings_active_days < bookings_dormant_days < bookings_inactive_days`, `group_active_days < group_dormant_days < group_inactive_days`,
`licence_at_risk_percent < licence_nearly_exhausted_percent` (all strict), and
`licence_nearly_exhausted_seats_left <= licence_at_risk_seats_left` (equal is allowed).

Fixed values (not editable):

| Constant | Value | File |
|---|---|---|
| `LICENCE_SEATS_RULE_MIN_RATIO` | 0.50: the seats-left rules apply only once at least half the seats are assigned | `shared/thresholds.py` |
| `SUCCESSFUL_SIGN_IN_SINCE` | 1 December 2023 UTC: `lastSuccessfulSignInDateTime` exists only from this date | `shared/guest_activity.py` |
| `CONCERNS_MAX_PER_CHECK` | 100,000 concern rows stored per check (counts stay exact) | `shared/thresholds.py` |
| `MICROSOFT_TENANT_IDS` | `f8cdef31-a31e-4b4a-93e4-5f571e91255a`, `72f988bf-86f1-41af-91ab-2d7cd011db47` | `shared/app_risk.py` |
| Mailbox quota | No fixed size: each mailbox is measured against its own quota from the mailbox usage report (`shared/mailbox_quota.py`): the Prohibit Send/Receive quota, else Prohibit Send, else Issue Warning, whichever is first above zero; no quota means no ratio | `shared/mailbox_quota.py` |
| `ITEM_COUNT_CAP` | 100,000: SharePoint list item counting stops here and the row is flagged capped | `worker/collectors/sharepoint_common.py` |
| `LARGE_LIST_ITEMS` | 100,000: a generic list at or above this, or capped, is a `large_list` concern | `shared/concerns.py` |
| `LARGE_BYTES` | 104,857,600 (100 MB): media files strictly larger are listed; first size-band boundary | `shared/files_search.py` |
| `MAX_FILES`, `MAX_ENUMERATED` | 1,000 media files; 1,000 Loop, Fluid and Whiteboard hits per kind | `sharepoint_media_files.py`, `onedrive.py` |
| Calendar refresh | Mailbox re-read after 7 days; no-mailbox re-checked after 30 days | `worker/collectors/exchange_calendar.py` |
| SharePoint lists refresh | A site's lists re-read after 30 days or when the site changed; a list recounted when its own modified time moved | `worker/collectors/sharepoint_sites.py` |
| Power BI scan | Full scan every 7 days; incremental watermark older than 29 days forces a full scan; `modifiedSince` at least 31 minutes back | `worker/collectors/powerbi_inventory.py` |
| History retention | `app_config.retention_weeks`: 104 weeks by default (was 26), editable 4 to 260 in Settings; `run_metrics` and `object_changes` older than this are pruned after every run (`worker/retention.py`) | `shared/history.py` |
| `app_config.search_region` | Microsoft 365 geography code for Microsoft Search (media and OneDrive files collectors); empty skips them | Settings |
| Bookings acronyms | `app_config.bookings_name_acronyms`, up to 20 entries of up to 40 characters (Settings) | `shared/bookings_naming.py` |

## Group activity

Files: `shared/group_activity.py` (`classify`, `surface_rows`, `mailbox_attributed`, `group_activity_row`), `shared/group_activity_store.py`
(`rebuild`), derive step `groups.activity`. Only current Microsoft 365 groups (`group_type = m365`)
get a row; `group_activity` is deleted and rewritten in full on every derive run.

**Signals.** The newest date among the connected surfaces of the group and three other sources (issue #145).
Each surface keeps its own last-activity date, so the Group / Team 360 page can show which surfaces are active:

| Source (`last_activity_source`) | Surface | Value | Where from |
|---|---|---|---|
| `teams_usage` | Teams | The later of `Last Activity Date` of the team's row in the Teams team activity report (the team ID is the group ID) and the newest message in the team's own channels (`channels.last_message_at`, [page](collectors/teams-channel-messages.md)) | `usage_report_rows`, `report_id = teams_team` ([page](collectors/usage-teams-team.md)) |
| `files` | SharePoint site files and pages | `last_activity_date` of the group's site in the site usage report (newest if several) | `sites.group_id` joined to `site_usage` (`sharepoint.sites`, [page](collectors/sharepoint-sites.md)) |
| `lists` | SharePoint lists | Newest `last_item_modified_at` across the group's site's lists. Libraries, hidden and system lists are excluded (libraries are files, already in the site report) | `site_lists` (`sharepoint.lists`, [page](collectors/sharepoint-lists.md)) |
| `mailbox` | Group mailbox and calendar | The newest delivered conversation (`last_delivered_at`, asked of every group in the report, [page](collectors/groups-mailbox-activity.md)) when it was read; otherwise the groups activity report's date, **only when mail is the one active workload** in that report (mail received above 0, SharePoint and Viva Engage not active). The report gives one date across mail, files and Engage, so otherwise it cannot be credited to the mailbox | `group_report_activity` ([page](collectors/groups-mailbox-activity.md)) |
| `planner` | Planner | Newest `last_task_created` across the group's plans | `planner_plans` (`groups.planner`) |
| `engage` | Viva Engage | `Last Activity Date` of the community report row, for a community connected to Microsoft 365: matched on the group ID where the report resolved one, else on the lower-cased name with `office365_connected` true. Empty on many tenants: the surface shows "No data" | `usage_report_rows`, `report_id = engage_community` ([page](collectors/usage-engage-community.md)) |
| `report` | (unattributed) | `last_activity_date` of the groups activity report, the latest of mail, files and Viva Engage; kept as a source so a mailbox-or-files day still counts when the surface cannot be told | `group_report_activity` |
| `teams` | (Teams structure) | The later of the group's newest **own** channel creation (incoming channels excluded) and the team's own creation date | `channels`, `teams` |
| `renewed` | | `renewed_date_time` of the group, **ignored if it is in the future** | `groups` |
| `created` | | `created_date_time` of the group | `groups` |

OneNote is not a source. Channel messages count through both Teams sources; private and group chats belong to
people, not teams, so they don't. `group_activity.teams_message_count` is the report's `channel_messages`
(posts and replies over its 30 days), `NULL` when the team has no row. It is shown, not used by the rule.

**Per-surface table.** `group_activity.surfaces` holds one entry per surface (Teams, SharePoint site files
and pages, SharePoint lists, Group mailbox and calendar, Planner, Viva Engage), each with `last_activity_at`
and a `status`: `dated` (a last-activity date), `active` (the report shows mailbox activity but the date
cannot be separated), `none` (the source has the group but no activity) or `no_data` (the source cannot say
anything for this group; the entry's `detail` always says why: not a team, no site linked, no plans, not
connected to Viva Engage, collector not run, no row in the report). The per-surface dates are also columns:
`teams_usage_at`, `files_activity_at`, `lists_activity_at`, `mailbox_activity_at`, `engage_activity_at`,
`planner_activity_at`.

**Rule** (`classify`), with `age = floor((now - newest) / 86,400 s)`, never below 0:

| Order | Condition | State |
|---|---|---|
| 1 | No source has a date | Unknown |
| 2 | `age < group_active_days` (default 90) | **Active** |
| 3 | `age >= group_active_days` and the report has never been collected | Unknown (newer mail or file activity cannot be ruled out) |
| 4 | `age < group_dormant_days` (default 180) | **Dormant** |
| 5 | `age < group_inactive_days` (default 365) | **Inactive** |
| 6 | otherwise | **Stale** |

"Report collected" means `group_report_activity` has at least one current row
(`report_collected`). A recent date is enough for Active whether or not the report exists. The state uses
the **most recent date across every source**, and its reason names the source that set it (for example
"Latest activity: sharepoint lists, 12 days ago."). On a tie between sources the earlier in the order
Teams activity, files, lists, mailbox, Viva Engage, report, planner, Teams channel, renewed, created is
reported (the more specific surface wins). A group whose only use is a SharePoint list is therefore judged
on that list, not called stale.

**Worked examples** (report collected, defaults):

| Newest signal | `age` | State |
|---|---|---|
| 89 days 23 hours ago | 89 | Active |
| exactly 90 days ago | 90 | **Dormant** (`90 < 90` is false) |
| 179 days 23 hours | 179 | Dormant |
| exactly 180 days | 180 | Inactive |
| exactly 365 days | 365 | **Stale** |
| Created 100 days ago, no other signal | 100 | Dormant (creation counts as activity) |
| 200 days old, report never collected | 200 | Unknown |
| Site files 400 days ago, a list item 12 days ago | 12 | Active, reason names SharePoint lists |

The stale concern reads these rows: see `group_stale` below.

## Minimum-date sentinels (#146)

File: `shared/dates.py`. Graph and the usage reports have returned `0001-01-01T00:00:00Z` (or `0001-01-01`) for
"never". Every date before the year 2000 is read as **null**, so it counts as "never" and not as decades stale.
`parse_iso_datetime` (Graph date-times) and `parse_report_date` (report cells) apply the rule where a date is
parsed: sign-in dates, device sign-in, role schedule dates, credential end dates, Bookings appointments,
site and group activity, usage-report last-activity dates. `clean_datetime` applies it again where stored
values are read for a state (guest, admin, group, Bookings, device, credential, concern helpers), so a
sentinel stored by an earlier run is also treated as null. A guest whose only sign-in date is the minimum date is
**Never signed in**.

## Guest activity

File: `shared/guest_activity.py`; derive step `guests.activity` (`worker/collectors/entra_guests.py`).

**Sign-in date used** (`activity_basis`):

1. `last_successful_sign_in_date_time` if present.
2. Otherwise the later of the interactive and non-interactive sign-in dates, **only if it is before
   1 December 2023** (an attempt older than the field's introduction is the best evidence there is).
3. Otherwise none. A newer attempt with no successful sign-in is a failed one and counts for nothing.

**State** (`activity_state`), `days = (now - basis) / 86,400 s` (fractional):

| Condition | State |
|---|---|
| Sign-in activity not collected for the guest (`sign_in_collected_at` empty) | `unknown` |
| No sign-in date used | `never_signed_in` |
| `days < guest_active_days` (90) | `active` |
| `days < guest_stale_days` (365) | `inactive` |
| otherwise | `stale` |

`activity_at` (the date used) is stored only for active, inactive and stale. The derive step also
sets `domain` (`guest_domain`: the domain of `mail`; else, for an `#EXT#` UPN, the text after the
last `_` before `#EXT#` if it contains a dot; else the domain of a UPN without `#EXT#`), and
writes run metrics `guests.total`, `guests.activity` per state, `guests.without_sponsor`
(`sponsor_count = 0`) and `guests.domains`. Guests whose `users` row is gone are soft-deleted.

Boundary examples: exactly 90 days is `inactive` (`90.0 < 90` is false); exactly 365 days is `stale`. Guests are
matched on `user_type` case-insensitively everywhere (the derive step, the concerns, the lists).
Concern `guest_inactive` flags only `stale` guests (at or above `guest_stale_days`); the `inactive`
band is shown on the page but is not a concern.

## Admin role activity

File: `shared/role_activity.py` (`admin_activity`), same sign-in date rule as guests.

| Condition | State |
|---|---|
| User not known, or sign-in not collected | `unknown` (never flagged: missing data is not evidence) |
| No sign-in date used | `never_signed_in` |
| `(now - basis) / 86,400 s >= admin_inactive_days` (90) | `inactive` (**at or above**, like guests, devices and groups) |
| otherwise | `active` |

`is_inactive` is true for `inactive` and `never_signed_in`. Exactly 90 days is `inactive`; 90 days
less one second is `active`. (Before #130 the rule was strictly more than 90 days; the inclusive
boundary now matches every other age rule.) Which roles count: see `inactive_admin`.

## Device state

File: `api/routers/devices.py` (`device_state` for one device, `_state_expr` for list filters and
counts; both draw the lines from `device_cutoffs`). The input is `approximate_last_sign_in_date_time`.

| Condition | State |
|---|---|
| No date | `never` |
| `age < device_active_days` (90) | `active` |
| `age < device_stale_days` (365) | `stale` |
| otherwise | `dormant` |

The list filter (`_state_expr`) and `device_state` use the same cut-off dates (`device_cutoffs`): a
sign-in strictly after `now - 90 days` is Active, so at *exactly* 90 days both say Stale, and at
exactly 365 days both say Dormant (before #130 the filter said Active at exactly 90 days). The
concern `device_stale` flags the same devices (every state but Active that has a sign-in date): see
below.

## Licences: free and trial

File: `shared/licence_classification.py` (`classify_sku`, `classify_row`), applied on read by
`GET /inventory/licences`; nothing is stored, so a change to the rule applies at once.

Graph's `subscribedSku` has no free or trial flag, but `GET /directory/subscriptions` (companySubscription)
has `isTrial`. `licences.skus` reads both and stores, per SKU, `has_trial_subscription`,
`all_subscriptions_trial`, `trial_units` (sum of `totalLicenses` on trial subscriptions), `trial_ends_at`
(earliest `nextLifecycleDateTime` of an Enabled or Warning trial) and `subscription_count`; deleted
subscriptions are ignored and a SKU can have several. All are null when the subscriptions call was refused or
the SKU has none listed. Part numbers are split into words on anything that is not a letter or digit.
Tested in this order, first match wins:

| Order | Condition | Class |
|---|---|---|
| 1 | Part number or friendly name has the word `VIRAL`, `vTrial` or `FREE`; **or** enabled units are a Microsoft seed allocation (exactly `SEED_UNITS_EXACT` = 10,000, or `SEED_UNITS_MIN` = 1,000,000 and more) and `all_subscriptions_trial` is not true. The reason names the signal that fired | Free |
| 2 | SKU id is in `FREE_SKU_IDS` (Microsoft SKU ids known to be free, e.g. Power BI (free), Microsoft Teams Exploratory) or part number is in `KNOWN_FREE` | Free |
| 3 | `all_subscriptions_trial` is true (Microsoft flags every subscription of the SKU as a trial) | Trial |
| 4 | Only when subscriptions were not collected (`all_subscriptions_trial` null): SKU id is in `TRIAL_SKU_IDS`, part number is in `KNOWN_TRIAL`, or a `TRIAL` word is in the part number or name | Trial |
| 5 | otherwise | Paid |

**Partial trials.** If only some subscriptions of a SKU are trials, the SKU stays paid; the API returns
`trial_units` and `trial_ends_at` and the page says "Includes N trial licences, ending <date>". A trial SKU shows
"Trial ends <date>".

**Why.** Maintainer decision, 11 December 2026: viral and seed SKUs are free, never trial, and Microsoft's
`isTrial` is authoritative for trials. Microsoft gives free self-service SKUs a large seed allocation (live:
1,000,000 for Power BI (free) and Stream, 10,000 for Power Automate free, Power Apps viral and developer plans), and
reports `isTrial` false for them; paid SKUs on a lab tenant have tens of units, but a 330,000-user tenant can hold
a paid SKU with more than 10,000 units, so the rule matches the seed amounts exactly (10,000, or at least
1,000,000) rather than "lots of units". The seed rule never overrides Microsoft's trial flag. The id lists are the
curated list the maintainer kept for the earlier solution; the trial list is now only a fallback. Windows Store for Business stays free by the maintainer's list even though Microsoft flags its subscription as a trial, because the curated free list is checked before the trial flag. Name matching
is on whole words (`CAREFREE_SUITE` is paid).

**API filters**: `exclude_free` and `exclude_trial` (both default `true`, so the page shows paid
licences only). A SKU left out is out of the list, the totals (`skus`, `enabled`, `assigned`,
`available`, `utilisation`) and the health counts; `totals.hidden_free` and `hidden_trial` say how
many were left out, and `free_in_tenant` / `trial_in_tenant` how many exist. Each SKU carries `kind`
(`free`, `trial`, `paid`), `is_free`, `is_trial` and `kind_reason`, `has_trial_subscription`, `trial_units` and `trial_ends_at`. The page holds the filters in the URL
(`?free=show`, `?trial=show`) and shows a note while either is excluded.

**What still includes free and trial**: the concerns `licence_exhausted`, `licence_nearly_exhausted`,
`licence_at_risk` and `licence_inactive` (and the `licences.health` run metric) are computed for every
collected SKU not on the ignore list, free and trial included. They are unchanged by these filters.
The `Need attention` summary on Licences follows the free and trial scope and so may
differ from the concern counts. Search and Health narrow the displayed rows, not that
summary. Use Columns to expose Type, Status or the part number. Assigned and enabled
are displayed together but can be sorted separately.

## Licence health

File: `shared/licence_health.py` (`licence_health`, `sku_health`); derive step `licences.metrics`.
Inputs per SKU: `consumed_units` (assigned), `enabled_units`, `suspended_units`, `warning_units`,
`locked_out_units`, `capability_status`. Negative and missing numbers count as 0.

Derived: `available = max(0, enabled - consumed)`; `utilisation = consumed / enabled` (none when
`enabled = 0`).

**Usage state**, tested in this order (`few` means `utilisation >= 0.50`):

| Order | Condition | Usage state |
|---|---|---|
| 1 | `consumed > 0` and `consumed >= enabled` (includes over-assigned, and assigned with none enabled) | Exhausted |
| 2 | `consumed > 0` and (`utilisation >= nearly percent / 100` (0.90), or `few` and `available <= licence_nearly_exhausted_seats_left` (2)) | Nearly exhausted |
| 3 | `consumed > 0` and (`utilisation >= at-risk percent / 100` (0.75), or `few` and `available <= licence_at_risk_seats_left` (5)) | At risk |
| 4 | otherwise (including `consumed = 0`) | Healthy |

**Subscription risk**: At risk if `capability_status` is `Warning`, `Suspended` or `LockedOut`, or
any warning, suspended or locked-out units are above 0.

**Final state**: Inactive if there is no subscription risk, `capability_status` is `Deleted`, and
`enabled = 0` and `consumed = 0`. Otherwise the worse of the subscription state (At risk when there
is risk, else Healthy) and the usage state, with order Healthy, At risk, Nearly exhausted,
Exhausted. Every reason is kept, the one that explains the final state first.

**Worked examples** (defaults):

| Enabled | Assigned | Utilisation | Left | State and why |
|---|---|---|---|---|
| 100 | 90 | 0.90 | 10 | Nearly exhausted (`0.90 >= 0.90`) |
| 100 | 89 | 0.89 | 11 | At risk (`>= 0.75`) |
| 100 | 75 | 0.75 | 25 | At risk (`>= 0.75`) |
| 100 | 74 | 0.74 | 26 | Healthy |
| 25 | 24 | 0.96 | 1 | Nearly exhausted |
| 20 | 18 | 0.90 | 2 | Nearly exhausted |
| 10 | 8 | 0.80 | 2 | Nearly exhausted (`few` and `2 <= 2`) |
| 10 | 5 | 0.50 | 5 | At risk (`few`: `0.50 >= 0.50`, and `5 <= 5`) |
| 10 | 4 | 0.40 | 6 | Healthy (seat rules need half assigned) |
| 5 | 5 | 1.00 | 0 | Exhausted |
| 0 | 3 | none | 0 | Exhausted ("3 assigned with no enabled units") |
| 50 | 10, with 2 suspended units | 0.20 | 40 | At risk (suspended units) |
| 0 | 0, status `Deleted` | none | 0 | Inactive |

Settings keys: `licence_at_risk_percent`, `licence_nearly_exhausted_percent`,
`licence_at_risk_seats_left`, `licence_nearly_exhausted_seats_left`. The derive step writes
`licences.assigned`, `licences.enabled` and `licences.available` per SKU ID and `licences.health` per
state (ignored SKUs, listed in `licence_sku_ignore`, are left out of the health counts only).

## App risk

File: `shared/app_risk.py`; the flags are stored by `entra.applications`, `entra.service_principals`
and `reference.permissions`, and rolled up by the derive steps `apps.applications` (order 150) and
`apps.service_principals` (151).

**Permission flags** (`permission_risk(name)`):

| Flag | Rule |
|---|---|
| `is_all` (scope risk) | The last dot-separated segment equals `All` exactly (`Mail.Read.All` yes; `All.Something` no) |
| `is_write` (write risk) | The name contains `Write` (so `ReadWrite` and `Write`) or `FullControl` |
| Unnamed permission (ID only) | Neither (`(False, False)`): the risk cannot be judged |

For a delegated grant's space-separated `scope`, `scopes_risk`: `is_all` if any scope is, `is_write`
if any scope is. `risk_level`: `high` when both `has_all` and `has_write`; `elevated` when either;
else `none`. (`reference.permissions` stores the same flags with `risk_flags`: `endswith(".All")`
and `"Write"` or `"FullControl"` in the value.)

**Granted, not requested.** The risk flags on a service principal come from what it has been
**granted** (application permissions assigned to it and delegated grants), never from what its app
registration asks for; the registration's own `required_*` flags describe the request.

**Roll-ups.** Registration (`apps.applications`): `required_permission_count`, `required_has_all`,
`required_has_write` over its current `application_permissions`. Service principal
(`apps.service_principals`): `app_role_count`, `delegated_grant_count` (every current grant of that
client, whatever the consent type), `has_all_scope` and `has_write_scope` (any current app role or
grant with the flag).

**Publisher** (`publisher_kind`): no owner organisation ID gives `unknown`; one of the two Microsoft
tenant IDs gives `microsoft`; equal to the configured tenant gives `this_tenant`; else
`other_tenant`. Concerns treat everything that is not `microsoft` as third party.

**Credential state** (`credential_status`). Expired means every credential has ended: the *newest*
end date (`credentials_latest_expiry`, the maximum over secrets and certificates) is past, so a
rotated secret is not a problem. Otherwise the warning is judged on the **soonest-expiring
credential still valid** (`credentials_next_expiry`: the earliest end date not before the run time;
if it has passed since the collection, the newest end date stands in; `soonest_expiry`):

| Condition | State |
|---|---|
| No credentials | `none` |
| `latest_end < now` | `expired` |
| `soonest_end < now + app_credential_warn_days` (90) | `expiring` |
| otherwise | `valid` |

Boundaries: an end date exactly equal to `now` is not `< now`, so it is `expiring`, not `expired`; a
soonest end date exactly 90 days ahead is `valid` ("under 90 days" warns); one second less is
`expiring`. The Apps list filter (`_cred_state_cond`) is the SQL twin and uses the same boundaries.
Before #139 the warning was 30 days and judged on the newest credential.

**Permission names.** `resolve_permission`: the name from the tenant's own copy of the resource
(`appRoles`, `oauth2PermissionScopes`; entries with no value are skipped) first, then the
`reference.permissions` catalogue, else the ID.

The derive step `apps.applications` writes metrics `apps.applications`, `apps.credential_state` per
state and `apps.without_owner` (`owner_count = 0`); `apps.service_principals` writes
`apps.service_principals`, `apps.service_principals_by_publisher`, `apps.third_party_with_risk`
(dimension `all` or `write`, non-Microsoft only) and `apps.delegated_grants`.

## Teams app permissions

File: `shared/teams_apps.py`. A resource-specific consent permission name has the shape
`Resource.Verb.Group` (or `.Chat`).

* `rsc_is_write(name)`: take the middle part (for two segments the second one; for three or more,
  everything between the first and last) and test it against
  `Write|FullControl|Create|Delete|Send|Update|Manage|Add|Remove|Install`. So `ChannelMessage.Send.Group`
  and `TeamsTab.ReadWrite.Group` are write; `ChannelSettings.Read.Group` is not. A name with one
  segment has no middle and is not write.
* `publisher(distributionMethod)`: `store`, `organization`, or `sideloaded` (anything else,
  including unknown).

### Teams apps per person (#181)

File: `shared/teams_apps.py` (`is_builtin`, `other_distribution`), `worker/collectors/teams_user_apps.py`.

* **Built in** = the installed app is in the Teams app catalogue (`teams_apps`) with `distribution_method`
  `store`. **Other** = anything else: `organization` when the catalogue lists it as the organisation's own app,
  `sideloaded` when the catalogue does not list it (sideloaded apps never appear in it). The catalogue has no
  publisher, so a store app from another publisher is also built in.
* `total_installs` = distinct apps installed by the person (the same app twice counts once; an install without an
  app ID counts once each as other); `builtin_installs` + `other_installs` = `total_installs`.
* `teams_apps.user_install_count` = people who have the app installed (built-in apps included; zero when nobody
  does; not written when any person's read failed, because it would be a lower bound).
* Classic pages: "Teams apps installed" per person is `total_installs`; "Average Teams apps per user" is the sum of
  `total_installs` over the people read divided by their number (one decimal), and the "not built in" figure
  beside it uses `other_installs` the same way.

## Overview figures

File: `shared/overview.py`; derive step `metrics.overview` (order 930) writes them to `run_metrics`
and the API reads the same function, so a figure and its trend always agree. Only current (not
soft-deleted) rows count.

| KPI | Rule | Source |
|---|---|---|
| Members, guests (`overview.users`) | Count of `users` by `user_kind`: `guest` when `user_type` is `Guest` (any case, trimmed), otherwise `member` (null counts as member) | `users` |
| Members, guests: `enabled`, `disabled`, `unknown` | The same people split by `account_enabled` (true, false, null when Graph didn't return it); the three add up to the figure. Read live by the Overview API (no trend), shown on the Overview cards and given to Ask | `users` |
| Groups (`overview.groups`) | Count by `group_type` (`unknown` when null) | `groups` |
| Teams (`overview.teams`) | Groups with `is_team` | `groups` |
| Devices (`overview.devices`) | All current devices | `devices` |
| Licences assigned and enabled | Sum of `consumed_units` and of `enabled_units` over SKUs **not** ignored, **not** tenant-wide (`applies_to = Company`) and whose health is not Inactive | `licence_skus` |
| Bookings (`overview.bookings`, `.published`) | Count of calendars, and those with `is_published` true | `bookings_businesses` |

**Trends** (`build_series`): up to the latest 12 runs that have a value, ordered by run start then
ID. A run without the KPI's own metric uses its fallback (`objects.current` for groups, devices and
bookings, so history from before the step existed still plots); a run with neither is a gap, not a
zero.

**Changed since last run** (`summarise_changes`): for each object type, the figures of the latest
run that recorded any change for it: distinct objects added, removed and changed, and per field the
distinct objects whose field changed (sorted by count then label). Types with a total of zero are
left out.

**Freshness** (`freshness_state`), per collector, first match wins:

| Order | Condition | State |
|---|---|---|
| 1 | Collector disabled, or schedule is `off` | `off` |
| 2 | Latest run `failed` or `cancelled` | `failed` |
| 3 | Latest run `skipped` | `skipped` |
| 4 | No collected-at time | `never` |
| 5 | `now - collected_at > STALE_AFTER[schedule]` | `stale` |
| 6 | otherwise | `current` |

`STALE_AFTER`: daily 2 days, weekly 9 days, fortnightly 16 days, monthly 34 days (an unknown
schedule uses the weekly value). The comparison is strictly greater than.

## SharePoint overview (#47, #165)

File: `shared/sharepoint_states.py`; API `api/routers/sharepoint_overview.py` (`/inventory/sharepoint/overview`,
`/storage`, `/hubs`, `/team-storage`, `/site-360/{id}`). Sites are non-personal; usage joins on
`sites.site_collection_id = site_usage.site_id`.

- **Site activity:** *Active* when the last activity date is under `site_stale_days` (default 180, editable in
  Settings, Concern thresholds) days ago, otherwise *Stale*. A site in the
  usage report with no last activity date is *Never active* (its own state, not Stale). A site with no usage row is
  *Unknown*.
- **Zero page views:** a reported `page_view_count = 0`. A blank count is "Not reported" and is shown apart, never
  as 0.
- **Test-named:** case-insensitive whole-word match on "test" in the title (letters and digits are word characters,
  so "Contest" and "Tests" don't match; "site-test" and "Test_2" do).
- **Histograms (page views, file counts):** 0, 1 to 10, 11 to 100, 101 to 1,000, 1,001 to 5,000, over 5,000. Each
  upper bound is inclusive, so every reported value lands in exactly one bin (15 page views: "11 to 100").
- **Storage:** used = sum of `storage_used_bytes`; **sum of site quotas** = sum of `storage_allocated_bytes` (not
  the tenant's pool, see DECISIONS, #158); remaining = quota sum minus used. Sites with no quota are counted apart.
- **Storage pool, estimated from licences (#158)** (`shared/sharepoint_pool.py`, labelled "Estimated from licences"
  beside used storage on the overview and in the storage response). The tenant's real pool is only in the SharePoint
  admin centre (SharePoint REST with certificate sign-in, which X-Ray does not use), so it is estimated with
  Microsoft's published rule: **1 TB + 10 GB per eligible licence + 1 GB per Office 365 Extra File Storage unit**
  (1 TB = 1,024 GB, binary, as the admin centre counts). An *eligible licence* is one unit (`enabled_units`) of a
  user-assigned SKU whose status is Enabled or Warning and whose service plans include a SharePoint Online plan that
  is not Disabled: `SHAREPOINTSTANDARD`, `SHAREPOINTENTERPRISE` and their `_EDU` and `_GOV` variants. Frontline
  (`SHAREPOINTDESKLESS`) and OneDrive-only plans are not eligible; suspended, deleted and locked-out SKUs add
  nothing. The *add-on* is the SKU `SHAREPOINTSTORAGE` (SKU ID `99049c9c-6011-4908-bf17-15f496e6519d`, also matched
  by service plan or the name "Extra File Storage"); it is never counted as a licence. A person with two eligible
  SKUs counts twice, as Microsoft does. With no licence SKU collected there is no estimate ("Not collected", with the
  reason), never 0. The estimate can differ from the admin centre (trial and free SKUs, plans not in the list above).
- **Sites list additions (#47).** Each row carries `activity_state` (the rule above), `days_since_activity` (today
  minus the last activity date; blank when none) and `root_web_template`. New filters: `created` (`30d`, `90d`, `1y`:
  created within that many days; `older`: created more than 365 days ago; an unknown value is a 422) and, from the
  optional admin-list source only, `hub` (`yes`, `no`, or one hub's site ID), `sharing` (the capability value, or
  `none`) and `guest` (`yes`, `no`). The page shows the hub, sharing, guest sign-in and creator columns and filters
  only when the source has returned values (`admin_list.has_data`); otherwise those columns read "Not collected".
  New sorts: `template`, `active_files`, `quota`, `hub`, `sharing`.
- **Lists additions (#47).** `/inventory/sharepoint/lists` takes `group` (the list's site is group- or
  team-connected: `yes`/`no`) and `hub` (the site is in a hub: `yes`/`no`, shown only with the admin-list source) and
  returns `histogram`: lists by items in the chosen type (0, 1 to 10, 11 to 100, 101 to 5,000, 5,001 to 99,999,
  100,000 or more). A list whose counting stopped at the 100,000 cap is in the last band; a list with no count is
  "Not counted", apart from the bands.
- **OneDrive accounts (#47).** `pct_used` = used / allocated x 100 and `pct_active` = active files / files x 100, one
  decimal, blank when the denominator is missing or zero. The summary's `charts.pct_used` bands are under 10%,
  10 to 24%, 25 to 49%, 50 to 74%, 75 to 89% and 90% or more (lower bound inclusive; over 100% is in the last band);
  deleted accounts and accounts with no allocation are left out of the bands (the latter counted apart).
  `charts.top_storage` is the ten live OneDrives with the most storage used.
- **Per person, Loop and Whiteboard (#47).** `/inventory/onedrive/files` returns `people`: per matched owner, the
  stored Loop and Fluid files, the stored Whiteboard files, and the lists in their OneDrive (system-created lists
  excluded, complete). File counts come from the capped stored sample.
- **Media files (#47).** Each stored file has a `size_band` (the search index's size bands) and, when its site is
  collected, `site_360_id` and `site_name`. Totals, types, size bands and creators are complete; the file table is the
  sample of files over 100 MB.
- **Site 360 concerns (#47).** `/site-360/{id}` returns `concerns`: the rows of the `concerns` table for that site
  (Stale site, Site allows anyone links), A to Z by title.
- **Drill-through (#47).** Every chart slice opens `/sharepoint-sites` filtered, with the filter in the URL query
  string and in the page's filter drop-downs; the overview counts sites only, so the link adds `kind=site`.
  `/inventory/sharepoint/sites` takes `activity` (`active`, `stale`, `never-active`, `unknown`: the states above),
  `template` (the usage report's template code, or `none`), `test_named` (`yes` or `no`, the whole-word rule above),
  `page_views` (`0`, `1-10`, `11-100`, `101-1000`, `1001-5000`, `5001+`) and `storage` (`0gb-1gb`, `1gb-10gb`,
  `10gb-100gb`, `100gb-1024gb`, `1024gb+`; lower bound inclusive, upper exclusive), where `not-reported` means the
  usage row has no figure. The storage bands are a new overview chart (Under 1 GB, 1 to 10 GB, 10 to 100 GB,
  100 GB to 1 TB, 1 TB or more). An unknown slug is a 422. Each slice's count equals the filtered list's total.
- **Hubs** (optional admin-list source only): sites grouped by `hub_site_id`; the hub's name is the title of the site
  whose collection id equals the hub id. With the source off, hubs, sharing and guest columns are "Not collected".
- **Team and channel storage:** one row per team for the team site (storage shown once), one row per channel.
  Standard channels show no storage of their own; private and shared channels join `channels.files_site_id` to a
  site (by site id or collection id); incoming channels are hosted by another tenant and have none.
- **Sharing activity, last 30 days (#62, phase 1):** the four counts per site are sharing **events** in the beta site usage
  report's period (how many times items were shared with an Anyone link, a People in your organisation link, or specific
  people who are guests or members), **not** links that exist today. A count the report doesn't carry is NULL, never 0.
  Joined to `sites` on the site-collection GUID. The Sites list filter `sharing_activity` is `anyone`, `organisation`,
  `guest`, `member` (that count above 0) or `any` (any of the four above 0); an unknown value is a 422. The overview chart
  "Sharing activity by link type" shows, per type, the number of non-personal sites with that count above 0 (each bar opens
  the Sites list with the same filter, so the bar and the list total agree) and the total events as a footnote. "Not
  collected" when no site has a reported count; "no sharing events" when every reported count is 0. No concern is raised
  yet: whether to, and the threshold, is in `docs/plan/open-questions.md`. Source and caveats:
  [sharepoint-sharing-activity](collectors/sharepoint-sharing-activity.md).

## Trends (issue #140)

File: `shared/trends.py`; derive step `metrics.trends` (order 940); API `GET /metrics/trends` and
`/metrics/trends/types` (adoption); page `/trends`. Only current (not soft-deleted) rows count.

| Series | Rule | Source metric |
|---|---|---|
| Members, guests, groups, teams, devices, licence seats assigned and purchased, Bookings calendars | The Overview figures above, with their fallbacks | `overview.*` (groups, devices and Bookings fall back to `objects.current`) |
| SharePoint sites, Power Platform environments, Power Apps, Power Automate flows, Power BI workspaces and items, Teams apps (catalogue), Planner plans, app registrations, service principals | Count of current rows of the tracked object type (SharePoint sites include OneDrive personal sites) | `objects.current`, dimension = object type, written by `metrics.objects` |
| OneDrive accounts | Count of `onedrive_accounts` rows that are current and not deleted in the report | `trends.count`, dimension `onedrive_accounts` |
| OneDrive storage used | Sum of `storage_used_bytes` over those accounts; no figure when no account has one | `trends.storage_bytes`, dimension `onedrive` |
| SharePoint storage used | Sum of `storage_used_bytes` over current, not-deleted `site_usage` rows (site collections, from the site usage report); no figure when the sum is null | `trends.storage_bytes`, dimension `sites` |

**Series** (`build_trend_series`): the same rule as the Overview trends (`build_series`) without the
12-run cap: every run in the range that has a value, ordered by run start then ID. A run with
neither the metric nor its fallback is a gap, not a zero, so a source that was never collected has an
empty series and the page says so. **Range** is the last 13, 26, 52 or 104 weeks by run start, or
everything kept; it can never reach past retention (default 104 weeks, editable 4 to 260 in Settings).

## Principal resolution

File: `shared/principals.py`. The `principals` table maps every known identifier to an Entra object
ID, with columns `identifier`, `kind`, `object_id`, `principal_type` and `source`, unique on
`(identifier, kind)`.

**Kinds and priority** (`KIND_PRIORITY`): `object_id`, `upn`, `smtp`, `proxy`, `onedrive_url`. When one
identifier maps to different objects under different kinds, the earlier kind wins.

**Where rows come from.** `entra.users`: for each user the object ID, the UPN, the `mail` (as `smtp`),
each `smtp:` entry of `proxyAddresses` (as `proxy`) and `mySite` as a OneDrive URL (type `user` or
`guest`). `entra.groups`: the object ID, `mail` and `smtp:` proxy addresses (type `group`). `entra.devices`
also contributes user rows from the owner payloads it reads (`rows_from_user`).

**Normalisation:**

| Kind | Rule |
|---|---|
| Object ID | Trim, remove braces, lower case; must match the GUID pattern |
| UPN | Trim, lower case; must contain `@` (a guest `#EXT#` suffix is kept) |
| Address | Trim, remove a leading `smtp:` (any case), lower case; must match `x@y.z` |
| Proxy addresses | Only entries starting `smtp:` (not `X500:`, `SIP:`, `SPO:`); de-duplicated |
| OneDrive URL | Scheme and host required; path (percent-decoded) must start `/personal/<site>`; result `https://<host>/personal/<site>` lower case |

**Resolving a raw value** (`resolve`, `Resolver.resolve`), per distinct value:

1. Blank values count as `empty`.
2. A 32-hex-digit upper-case value (a concealed report name) is `concealed`, not looked up.
3. `classify`: a GUID is an object ID; text starting `http://` or `https://` is a OneDrive URL (none
   if it is not a personal site); text starting `smtp:` is an address; anything else is tried as a
   UPN or address (it must contain `@`).
4. The normalised identifier is looked up in `principals` under **any** kind; if several rows match,
   the kind priority above picks one.
5. An object ID resolves only when `principals` already knows it; an ID never seen is
   **unresolved**, so a deleted or foreign object is not silently treated as known.

**Unresolved values** are not an error. The caller keeps the original value (for example the
Bookings `email`), stores `NULL` for the resolved column, and the count goes in the run detail
`principals`: `identifiers`, `resolved`, `unresolved`, `concealed`, `empty` and up to 20 unresolved
samples. Resolver results are cached for the run.

Used by: `bookings.businesses` (calendar mailbox owner and staff), the usage-report collectors (UPN-keyed reports), `powerplatform.*` (owners and creators), `powerbi.inventory` and `powerbi.widely_shared` (when `graphId` is missing). `onedrive.accounts`, the media and Loop files collectors and `exchange.calendar_permissions` match against `users` directly and do not use `principals`. `entra.groups` and `entra.users`
write the rows. The groups activity report resolves by group ID and display name in
`shared/group_activity_report.py` (`resolve_rows`), not through `principals`; see
[its page](collectors/groups-mailbox-activity.md#identity-resolution-resolve_rows).

## Concern checks

Files: `shared/concerns.py` (the checks, pure functions) and `shared/concerns_store.py` (reading,
rebuild, "collected" state); derive step `concerns.build` (order 800).

**Engine.**

* `concerns` is deleted and rebuilt in full on every derive run, after the other derived states.
* Each check runs over current rows only. A finding is a failing object; the same `(check, object)`
  is stored once.
* The full count per check is always kept in `run_metrics` (`concerns.check`, `concerns.severity`,
  `concerns.total`), but at most **100,000** rows per check are stored (`CONCERNS_MAX_PER_CHECK`); when
  a check passes that, the rest are counted but not stored.
* A check is **collected** when every collector it needs has at least one `succeeded` or `partial`
  run, or its source table holds current rows (`collected`). A check that is not collected is shown
  as not collected, never as passing, and has no `concerns.check` metric.
* Severity comes from the check, unless a finding overrides it (only `teams_app_rsc_write`).
* "Links to" is the object's own page; where the object has none (or the link is empty) the check's
  list page is the destination.
* Rows with a missing value are not flagged where the value means "not read" (owner counts, sponsor
  counts, sign-in dates): no evidence either way.

| Id | Title | Severity | Needs collectors | Condition | Threshold (Settings key, default) | Object and link |
|---|---|---|---|---|---|---|
| `app_credential_expired` | App credential expired | High | `entra.applications` | `credential_status = expired`: the newest secret or certificate end is before now | None | App registration, `/apps/{appId}` |
| `app_credential_expiring` | App credential expiring | Medium | `entra.applications` | `credential_status = expiring`: some credential is still valid and the soonest-expiring one ends before now plus the warning days (the newest credential may be far off) | `app_credential_warn_days`, 90 | App registration, `/apps/{appId}` |
| `own_app_credential` | X-Ray's own app credential ending | High | `entra.applications` | The application whose `app_id` equals the configured client ID (case-insensitive) has `credentials_latest_expiry` before now plus the warning days, or already past (evidence `state` = `expiring` or `expired`). No end date or no matching application: no finding. The Admin overview shows the same state (`ok`, `expiring`, `expired`, `unknown`, `not_collected`) and a banner | `own_credential_warn_days`, 30 | Application, `/apps/{appId}`; list is Admin overview |
| `collector_failing` | Collector failing | Medium | none (reads run history) | The collector's last 2 finished runs (`succeeded`, `partial`, `failed`; skipped and running are ignored) both `failed` | None | Collector (id), `/run-history` |
| `collection_stale` | No recent successful run | High | none (reads run history) | At least one finished run exists, and the latest `succeeded` or `partial` run finished at least `run_stale_days` ago (or there never was one). No runs at all: no finding | `run_stale_days`, 3 | Collection, `/run-history` |
| `app_without_owners` | App without owners | Medium | `entra.applications` | `owner_count = 0` exactly (`NULL` means owners not read) | None | App registration, `/apps/{appId}` |
| `sp_tenant_wide_permission` | Service principal with tenant-wide permission | High | `entra.service_principals` | Publisher is not `microsoft`, and at least one current application permission (app role) has `is_all`, or an admin-consented (`AllPrincipals`) delegated grant has a scope ending in `.All` (evidence "delegated, all users"). Based on permissions granted, not published | None | Service principal, `/apps/{appId}` |
| `sp_write_permission` | Service principal with write permission | Medium | `entra.service_principals` | Publisher is not `microsoft`, and at least one app role has `is_write`, or **any** current delegated grant of the client (whatever the consent type, as `has_write_scope`) has a write scope | None | Service principal, `/apps/{appId}` |
| `sp_unused` | Unused service principal | Low | `entra.service_principals` | See below | `app_unused_days`, 90 | Service principal, `/apps/{appId}` |
| `inactive_admin` | Inactive admin | High | `entra.role_assignments`, `entra.users` | See below | `admin_inactive_days`, 90 | User, `/users/{id}` |
| `permanent_privileged_assignment` | Permanent privileged assignment | Medium | `entra.role_assignments` | Assignment `kind = active`, `permanent` true, and the role's `is_privileged` is not false | None | Role assignment (name "principal, role"); `/users/{id}` when the principal is a user, else the Admin roles list |
| `guest_never_signed_in` | Guest never signed in | Low | `entra.users`, `entra.guests` | Sign-in collected, no sign-in date used (see Guest activity) and `created_date_time` at least the grace period ago (age >= 30 days) | `guest_never_signed_in_grace_days`, 30 | User, `/users/{id}` |
| `guest_inactive` | Inactive guest | Medium | `entra.users`, `entra.guests` | Sign-in collected, a sign-in date exists and `days >= guest_stale_days` | `guest_stale_days`, 365 | User, `/users/{id}` |
| `guest_without_sponsor` | Guest without sponsor | Low | `entra.guests` | `sponsor_count = 0` exactly (`NULL` means sponsors not read) | None | User, `/users/{id}` |
| `group_without_owners` | Group without owners | High | `entra.groups` | `group_type` is `m365` or `security`, `owners_supported` is not false, and `owner_count = 0` exactly | None | Group, `/groups/{id}` |
| `group_single_owner` | Group with a single owner | Low | `entra.groups` | Same population, `owner_count = 1` | None | Group, `/groups/{id}` |
| `group_with_guests` | Group with guests | Low | `entra.groups` | `guest_count > 0` (any group type) | None | Group, `/groups/{id}` |
| `group_stale` | Stale group | Low | `entra.groups`, `groups.mailbox_activity` | `group_activity.activity_state = stale` | `group_inactive_days`, 365 | Group, `/groups/{id}` |
| `user_in_external_channels` | People in external shared channels | Low | `teams.external_tenants` | One finding per distinct person with a current outbound `external_user_profiles` row (a profile shared with another tenant, which shared channels use). Evidence: the number of partner tenants (`tenants`) and their names; people no longer in the directory are left out (issue #163) | None | User, `/users/{id}`; list is Shared channels |
| `shared_channel_external_members` | Shared channel with external members | Medium | `teams.shared_channels` | Hosted shared channel with `external_member_count >= threshold`; the count includes people who reach the channel through a team in another tenant (`origin = "via team"`, #136) | `shared_channel_external_members`, 1 | Channel, key `{team}/{channel}`, Shared channels list |
| `teams_app_rsc_write` | Teams app that can change team content | Medium; **High** when the app is not from the store | `teams.installed_apps` | App has at least one write RSC grant (see below) | None | Teams app, `/apps/{clientAppId}` when it has an Entra app, else `/teams-apps` |
| `device_stale` | Stale device | Low | `entra.devices` | See below | `device_active_days`, 90 | Device, Devices list |
| `licence_exhausted` | Licence exhausted | High | `licences.skus` | Licence health state is Exhausted | See Licence health | Licence SKU, Licences list |
| `licence_nearly_exhausted` | Licence nearly exhausted | Medium | `licences.skus` | Licence health state is Nearly exhausted | `licence_nearly_exhausted_percent` 90, `licence_nearly_exhausted_seats_left` 2 | Licence SKU, Licences list |
| `licence_at_risk` | Licence at risk | Low | `licences.skus` | Licence health state is At risk | `licence_at_risk_percent` 75, `licence_at_risk_seats_left` 5 | Licence SKU, Licences list |
| `calendar_shared_externally` | Calendar shared outside the organisation | Medium base; per role below | `exchange.calendar_permissions` | Current `calendar_permissions` row with `is_external` true, not the default entry, and a `role` that is set and not `none` | None | Calendar grant, key `{user id}/{permission key}`, `/calendar-sharing` |
| `large_list` | Large list | Low | `sharepoint.lists` | Current `site_lists` row with `template = genericList` and (`item_count_capped` true or `item_count >= 100,000`). Document libraries and other templates are not checked (issue #137) | None (fixed `LARGE_LIST_ITEMS`) | List, key `{site id}\|{list id}`, `/sharepoint-lists` |
| `site_stale` | Stale SharePoint site | Low | `sharepoint.sites` | A site that is not OneDrive (`is_personal_site` false) and not archived (`archive_status` empty), whose usage report `last_activity_date` is `site_stale_days` or more days before today. A site with no activity date ("Never active") or no usage row is not judged (issue #47) | `site_stale_days`, 180 | Site, `/sharepoint-sites/{id}`; list is SharePoint sites (`?concern=site_stale`) |
| `site_anyone_links` | Site allows anyone links | Medium | none can answer it yet | **Not collected, never raises findings.** `sites.sharing_capability` only holds "On"/"Off" (the admin list's ExternalSharing flag), and `anonymous_link_count` counts links that exist, so no field says whether a site's sharing level allows anyone links. The check is registered so it shows as "Not collected" with that reason; it starts once a source with the level is collected (issue #47) | None | Site; list is SharePoint sites |
| `powerbi_published_to_web` | Power BI item published to the web | High | `powerbi.widely_shared` | Current `powerbi_widely_shared` row with `share_kind = published_to_web`; one finding per item (`artifact_id`) | None | Item, key `{artifact id}`, `/power-bi?tab=widely-shared` |
| `powerbi_workspace_without_admin` | Power BI workspace without admin users | Medium | `powerbi.inventory` | Current workspace that is not personal (type starting `Personal`) and not deleted, with no workspace-level access row where `access_right = Admin` and principal type is User (null counts as User) | None | Workspace, key `{workspace id}`, `/power-bi/workspaces/{id}` |
| `powerbi_duplicate_models` | Duplicate semantic models | Low | `powerbi.inventory` | Two or more current semantic models whose normalised full name is the same; one finding per model (issue #162). See below | None | Semantic model, key `{item id}`, `/power-bi?tab=duplicates` |
| `bookings_named_after_organisation` | Bookings calendar named after the organisation | Low | `bookings.businesses` | See below | None (acronyms are Settings text) | Bookings calendar, Bookings list |

Notes on the checks whose condition needs more than a line:

**`sp_unused`** (`eval_sp_unused`). Considered only when the publisher is not `microsoft`, sign-in
activity has been collected at all (`app_sign_in_activity` has any row, otherwise the check cannot
judge), the principal's type is `Application` (a missing type counts as `Application`; managed
identities and others are skipped), and `account_enabled` is not false. Then:

* if the app has a last sign-in: flagged when `last_sign_in <= now - app_unused_days` (no sign-in
  for 90 days or more: exactly 90 days is flagged, and the Service principals list uses the same
  line);
* if it has never signed in: flagged only when `created_date_time <= now - app_unused_days`; a
  newer app, or one with no created date, is not.

This is narrower than "no sign-in for 90 days" alone: Microsoft first-party principals, managed
identities and other non-`Application` types, disabled principals, and every principal while
sign-in activity is not available are never flagged.

The last sign-in is `last_sign_in_date_time` of `app_sign_in_activity` joined on `appId`.

**`inactive_admin`** (`eval_inactive_admin`, `admin_rows`). The population is users who hold a role
*directly* (assignments whose principal is a user; groups holding roles are not expanded), whose
`users` row is current. Of their roles only **privileged** ones count: `is_privileged` is not false,
so a role whose privilege is unknown counts ("missing a privileged admin is worse than one extra
row"). Both active and eligible assignments count. The user is flagged when `admin_activity` is
`inactive` (`admin_inactive_days` or more since the sign-in date used) or `never_signed_in`; `unknown`
is not flagged. Evidence lists up to 10 role names and whether every held role is only eligible.

**`device_stale`** (`eval_device_stale`). With a last sign-in: not flagged while
`floor(days since) < device_active_days`, so flagged at 90 whole days or more. With none: flagged only
if `registration_date_time` is `device_active_days` or more ago; with neither date it is not
flagged. (A device that never signed in is state `never` on the Devices page.)

**`teams_app_rsc_write`** (`teams_app_rows`). The population is catalogue apps plus sideloaded installs
whose app is not in the catalogue. An app joins its grants through its Entra application (client) ID:
current `team_permission_grants` with `is_write` and a `client_app_id`. Apps with no client ID cannot
be judged. Evidence: up to 10 permission names, the count, number of teams and the publisher.
Severity is High unless the publisher is `store`.

**`calendar_shared_externally`** (`eval_calendar_shared_externally`, `shared/concerns.py`; rows from
`_source_calendar_sharing`). `is_external` is set by the collector: `isInsideOrganization` is false, the entry
is not the default ("My Organization") entry, and the grant's address domain is not one of the tenant's
verified domains. Severity follows the role: `freeBusyRead` Low; `limitedRead`, `read`, `custom` and any
unknown role Medium; `write`, `delegateWithoutPrivateEventAccess` and `delegateWithPrivateEventAccess` High.
A role that is empty or `none` is not flagged. Evidence: the address, name, domain, role and its label, and
the calendar owner's UPN. Grants of the default entry are never concerns.

**`large_list`** (`eval_large_list`; rows from `_source_site_lists`). Only visible lists of non-personal,
non-archived sites are collected, so hidden lists and personal sites are never flagged. Only
`template = genericList` rows are read (issue #137): a large document library is not a concern, and the Lists
read API (`GET /inventory/sharepoint/lists`) shows generic lists only unless `libraries=true`, so its default
view and `?concern=large_list` agree with the check. Because counting
stops at 100,000, a capped list shows as "100,000+". Evidence: item count, capped flag, site name and ID.

**`bookings_named_after_organisation`** (`shared/bookings_naming.py`, `check_name`). Both the calendar
name and the organisation name are folded (lower case, accents removed, punctuation to single
spaces). The organisation name loses bracketed text and trailing legal words (`pty`, `ltd`, `inc`,
`gmbh`, `llc` and the others in `LEGAL_SUFFIXES`). The calendar is flagged when that core name appears
**anywhere** in the folded calendar name (so "ContosoCare" matches "Contoso"), or when any configured
acronym appears as a **whole word** (so "IT" matches "IT help desk", not "Fitness"). An empty
organisation name or empty calendar name never matches.

**Licence checks** (`_licence`): SKUs in `licence_sku_ignore` are skipped; the state must equal the
check's state and not be Inactive. Evidence: assigned, enabled, available, utilisation (4 decimal
places) and the reasons.

**Boundary summary** for the age-based checks, using the defaults:

| Check | Flagged when | Exactly the threshold |
|---|---|---|
| `app_credential_expiring` | soonest valid `end < now + 90 days` and `latest >= now` | 90 days ahead: not flagged |
| `sp_unused` | `last sign-in <= now - 90 days` | 90 days ago: flagged |
| `inactive_admin` | `days >= 90` | 90 days: flagged |
| `guest_never_signed_in` | `created <= now - 30 days` | 30 days: flagged |
| `guest_inactive` | `days >= 365` | 365 days: flagged |
| `device_stale` | `floor(days) >= 90` | 90 days: flagged |
| `group_stale` | `floor(days) >= 365` | 365 days: flagged |

## Values fed by the SharePoint, OneDrive, Power Platform, Power BI, usage and extras collectors

Rules the code applies when it stores or serves these collectors' data. Per-collector detail is in
[collectors/](collectors/).

| Value | Rule | File |
|---|---|---|
| OneDrive account state | In the accounts API filter: `deleted` when `is_deleted` is true; `active` when not deleted and `active_file_count > 0`; `inactive` when not deleted and `active_file_count` is 0 or `NULL`. "Matched" means `user_id` is set | `api/routers/files.py` |
| OneDrive owner match | UPN equals `users.user_principal_name` (case-insensitive), else the personal-site URL segment equals the UPN with `@` and `.` turned into `_`; otherwise `none` (row kept, `user_id` `NULL`). Rows with hashed owner names are not stored | `shared/onedrive_report.py` |
| Media and Loop file owner | Only files in a personal OneDrive (`-my.sharepoint.` or `/personal/` in the URL) are attributed, by the same URL-segment rule; team-site files have no owner | `shared/files_search.py`, `search_common.py` |
| Media size bands | Under 100 MB, 100 MB to 1 GB, 1 to 5 GB, over 5 GB (bounds 104,857,600, 1,073,741,824, 5,368,709,120 bytes); counts are the search index's approximate aggregation | `shared/files_search.py` |
| Large video file | `size > 104,857,600` bytes; the largest 1,000 are stored | `sharepoint_media_files.py` |
| Site to group | `sites.group_id` is the group whose `group_details.site_id` equals the site's composite ID; `NULL` otherwise | `sharepoint_sites.py` |
| Site usage join | `site_usage.site_id` equals `sites.site_collection_id` (the middle GUID of the composite site ID) | `sharepoint_common.py` |
| External calendar grant | See concern `calendar_shared_externally` | `exchange_calendar.py` |
| Power BI workspace owner | First user with `groupUserAccessRight = Admin` and principal type `User` (null counts as User); object ID from `graphId`, else the principals lookup | `powerbi_common.py` |
| Power BI access `resolved` | True when an Entra object ID was found, or the principal type is `None` (whole organisation) | `powerbi_common.py` |
| Power BI item counts on a workspace | Counts of reports, datasets (semantic models), dataflows, dashboards and workbooks in the scan; `user_count` is the number of users listed | `powerbi_common.py` |
| Power Platform premium | `has_premium_connector` is true when any connector of the app has tier `premium`; `connector_count` is distinct connectors | `powerplatform.py` |
| Power Platform app type | `canvas` unless `type` or `properties.appType` says model-driven | `powerplatform.py` |
| Flow state | Text from the API lower-cased; integer codes 0 draft, 1 started, 2 suspended | `powerplatform.py` |
| Power Platform maker | A distinct owner of at least one live app or flow. Matched owners are counted once by Entra object ID. Owners that did not resolve (people who have left) are still makers, counted once by the UPN or owner ID the service gave, and shown as given with "not matched". An app or flow with no owner at all adds no maker. The Makers KPI, Top makers chart, `/inventory/power-platform/makers` and the Environment 360 makers table all use this rule | `api/routers/powerplatform.py` |
| Power Platform premium app (KPI) | Live apps with `has_premium_connector` true; the apps and flows list filter also counts a resource linked to a premium connector in `pp_resource_connectors` | `api/routers/powerplatform.py` |
| Power Platform flows stopped or suspended (KPI) | Live flows whose lower-cased state is `stopped` or `suspended` | `api/routers/powerplatform.py` |
| Environment security group and creator names | The group ID is looked up in `groups` and the creator ID in `users` for the display name; an ID not found is shown as given, marked not matched | `api/routers/powerplatform.py` |
| Usage report totals | Per report and refresh date: `rows`, `with_activity` (rows with a `Last Activity Date`), `sums` of every integer and duration column, `true_counts` of every flag column; rows marked deleted are excluded | `shared/usage_reports.py` |
| Forms usage (beta, `usage.forms`) | Same framework and totals as the other usage reports (`FORMS_SPEC`); columns `forms_created`, `forms_responded`, `responses_received` are read by header or alias and are `NULL` when the report lacks them. The Forms report is always requested (no Settings switch); a refusal skips the run with a reason | `shared/usage_reports.py` |
| Usage `resolved_by` | `object_id` (ID column), `principal` (UPN found), `unresolved` (UPN not found), `name` (display name only) | `shared/usage_reports.py` |
| Profile photo present | 200 with a width and height other than the 1x1 placeholder; 404 or the placeholder is `none`; 403 is `skipped`, never "no photo" | `users_profile_extras.py` |
| To Do counts | Lists identified by `wellknownListName`: `defaultList` is the default list, `flaggedEmails` is ignored, everything else is user-created (`todo_list_count` counts those). Open tasks are `status ne 'completed'`, counted by paging each list (100 per page, at most 10 pages), split into `todo_default_open_task_count` and `todo_user_open_task_count`; at most 10 lists; `todo_tasks_capped` marks a lower bound (the page cap was hit, or more than 10 lists) | `users_profile_extras.py` |
| Secure Score percent | `round(100 * current_score / max_score, 1)`; `NULL` when either is missing or max is 0 | `api/routers/secure_score.py` |
| Secure Score date | The UTC date of `createdDateTime`; the control state is the newest `controlStateUpdates` entry by `updatedDateTime` | `security_secure_score.py` |

## Derive step order

File: `worker/derive.py` (`derive_step`, `run_derive`); steps registered by collector modules are
loaded by `load_collectors`. `run_derive` runs after every collection run (full or one collector;
called by the scheduler and by `python -m worker.run`) and executes steps by `(order, name)`.

| Order | Step | File | What it does |
|---|---|---|---|
| 10 | `change_log.removals` | `worker/derive.py` | Logs `removed` entries for objects the runner soft-deleted during this run |
| 100 | `guests.activity` | `worker/collectors/entra_guests.py` | Guest domain and activity state, wholesale; guest metrics |
| 150 | `apps.applications` | `worker/collectors/entra_applications.py` | Requested-permission roll-up and credential metrics |
| 151 | `apps.service_principals` | `worker/collectors/entra_service_principals.py` | Permission counts and flags per service principal; app metrics |
| 200 | `licences.metrics` | `worker/collectors/licences_skus.py` | Per-SKU assigned, enabled, available and health counts (does nothing when there are no SKUs) |
| 700 | `groups.activity` | `worker/derive.py` | Rebuilds `group_activity` |
| 750 | `footprint.build` | `worker/derive.py` | Rebuilds `user_footprint` and `user_footprint_column`: every current person's footprint figures (issue #58) |
| 800 | `concerns.build` | `worker/derive.py` | Rebuilds `concerns` (reads `group_activity`, so it runs after 700) |
| 900 | `metrics.objects` | `worker/derive.py` | Object counts per tracked type |
| 910 | `metrics.changes` | `worker/derive.py` | Change counts for the run |
| 920 | `metrics.principals` | `worker/derive.py` | Distinct objects per principal type |
| 930 | `metrics.overview` | `worker/derive.py` | The Overview KPIs |
| 940 | `metrics.trends` | `worker/derive.py` | OneDrive account count and SharePoint and OneDrive storage, for the Trends page |

Rules of the loop:

* Each step runs in its own session and transaction. A failing step is logged and recorded
  (`status: failed`, first 500 characters of the error); its metrics are discarded; the other steps
  still run. `run_derive` never raises because of a step.
* After the steps, `run_metrics` for the run is replaced with what the steps added, so running derive
  twice for one run gives the same result. Then the retention prune runs.
* The outcome (steps, metrics, pruned, `succeeded` or `failed`, times) is stored in
  `collection_runs.stats["derive"]`.
* Every step that uses a threshold loads the effective thresholds at that moment, so a Settings
  change takes effect on the next derive run, and states move with the calendar even when no
  collector ran for that data.

## SharePoint and search parity values (issues #133, #134, #137, #138, #148)

* **Lists, default view (#137).** `GET /inventory/sharepoint/lists` filters `site_lists.template = 'genericList'`
  unless `libraries=true` (all visible templates) or an explicit `template` is given. The summary (lists,
  sites, counted, large) follows the same filter. **Only visible, non-system `genericList` lists are counted**
  (12 Dec 2026): document libraries, the site pages library, system lists and the classic list types (events,
  tasks, announcements, discussions and so on) keep their metadata but have no count, and the API shows "not
  counted" with the reason (`not_counted_reason`), never 0. An item count below 200 comes from the `$expand` of
  the lists call (exact); 200 or more is counted by paging at 5,000 a page, stopping at 100,000, and skipped
  while the list's `lastModifiedDateTime` hasn't moved since the last count. A large list (200 to 99,999) is
  afterwards kept current from list item delta: new count = old count + items created since the previous delta
  link - items reported deleted, never below 0; an item created and deleted between two syncs can make it read
  one low, so every list is counted in full again after 90 days, or at once if Graph refuses the link.
* **Media totals (#134).** `media_creator_totals` `total` row: count and sum of `size` over every media file
  enumerated by keyset paging; valid only when the run's `totals_complete` is true. Creator rows: group by
  lower-cased `createdBy.user.email`, count and sum of `size`; the top 200 by count plus the top 200 by bytes
  are stored.
* **OneDrive lists per user (#138).** Hits of entity `list` under the personal host whose URL contains
  `/Lists/` and whose creator is not `app@sharepoint`, grouped by lower-cased personal-site URL. The tenant
  total (`onedrive_file_counts` kind `list`) is the sum of those groups, so it excludes system lists.
* **Per-site sharing, hub, guest sign-in, creator, lock state (#133).** Copied from the undocumented admin list
  (always on, no Settings switch, #180), joined on the site-collection GUID; nothing is derived and nothing is calculated from them
  yet (the "anyone links" concern needs a page round and is not built here).

## Licensed, enabled members and the Activity page (issues #56, #144, #166)

* **Licensed, enabled members (#144).** `shared.population.population_conditions("licensed_enabled")`: a current
  (not soft-deleted) user whose `user_type` is Member (a missing type counts as a member), whose
  `account_enabled` is true (unknown is not enabled) and who has at least one current row in `user_licences`.
  One definition behind the Users "Licensed" sub-figure (`totals.licensed_enabled_members` on
  `/inventory/users/facets`), the Overview Users figure (`kpis.licensed_enabled_members`), the Tenant overview
  (`users.licensed_enabled`) and the Activity page. Wider populations: `members` (every current member) and
  `all` (every current user, guests too), selected with `population=`.
* **People per tab.** For a population and the filters (department, company, country, office, licence), every
  Activity tab row is a person from `users`, left-joined by `object_id` to the latest `usage_report_rows`. A
  person with no row in a **collected** report counts as zero (numbers 0, flags false, dates empty). A report is
  collected when it has stored rows; a report with none is "Not collected" (and, when `usage_report_totals`
  says its names are concealed, joins only as tenant totals): its figures are `null`, never zero.
* **Active in a workload.** The workload's last-activity date (`usage.m365_active_users`) lies in the
  `period_days` ending at the report refresh date. "People who ..." counts are the people in the population with
  a figure above zero (or a flag set) in the report.
* **Mailbox % of quota.** Storage used divided by the mailbox's own binding quota: prohibit send and receive,
  else prohibit send, else issue warning; empty when no quota is set.
* **Adoption gaps (#166).** Over the population (so every denominator equals its headcount):
  no Power App, flow, Loop file or Whiteboard (no row owned by the person; unavailable until the source was
  collected); no profile photo (`photo_status = none` only; skipped, error and unchecked people are reported as
  unknown and not counted); no open To Do tasks (`todo_status = collected` and zero open default-list tasks;
  unread people unknown); did not post / did not like in Viva Engage (count zero or absent); and three "fewer
  than N" cards (SharePoint files viewed or edited, files synced, Viva Engage posts read: count below N or
  absent). N is the threshold `adoption_gap_threshold` (default 30, 1 to 100,000), editable in Settings under
  Concern thresholds, and overridable per view with `n=`.

## Person footprint (issues #57, #58, #157, #164)

One function, `api.footprint.footprints`, produces the per-person figures behind My footprint, User 360, Users by
manager and My team. Each column is a count of what the person **owns or belongs to**, from tables other
collectors already fill. A column whose source was never collected is `null` ("Not collected"), never 0; a column
that was collected counts 0 for someone absent from it, except calendar sharing, photo, To Do and mailbox, which stay
`null` ("Not read") until that person has been read.

| Column | Source | Counted as |
|---|---|---|
| Power BI items owned | `powerbi_items.owner_object_id` | every live item |
| Groups owned | `group_owners.principal_id` | distinct live groups |
| OneDrive used (GB) | `onedrive_accounts.storage_used_bytes` | sum over the person's undeleted accounts |
| Mailbox used (GB, % of own quota) | `usage_report_rows` report `mailbox` | `storage_bytes`; percent from the mailbox's own quota (`shared/mailbox_quota.py`) |
| Devices | `device_owners` | distinct live devices |
| Bookings calendars | `bookings_staff.user_id` and `bookings_businesses.mailbox_user_id` | distinct calendars |
| External tenants | `external_user_profiles` (outbound) and `shared_channel_members.tenant_id` | distinct tenants |
| Power Apps, flows | `pp_apps.owner_object_id`, `pp_flows.owner_object_id` | live rows |
| Loop, Whiteboard files, lists | `onedrive_files.owner_user_id` (kind), `onedrive_user_lists.list_count` | live rows, summed lists |
| Calendar shared with | `calendar_sharing_checks.permission_count` | when status is `collected` |
| Profile photo | `user_profile_extras.photo_status` | `present`, `absent` (`none`), `unknown` (`skipped` and `error`) |
| To Do open tasks, lists | `user_profile_extras` | when `todo_status = collected` |
| Teams apps, Viva Engage posts, SharePoint files | classic measures | as on the classic Users overview |

**Photo (#164).** A 404 or a 1x1 placeholder is the only "no photo" (`absent`). No permission (403, `skipped`),
throttling (429), a server error or any other failed call is `unknown` and is never counted as no photo; the pages show
the unknown count beside the gap. **Decided 11 Dec 2026:** the four stored values (`present`, `none`, `skipped`,
`error`) stay as they are, with no migration; the shared three-state mapping above (`present` is present, `none` is
absent, `skipped` and `error` are unknown) is the only place the states are derived, and every page uses it.

**Stored table (#58).** The figures are precomputed: derive step `footprint.build` (order 750) rebuilds
`user_footprint` (one row per current person, one nullable column per figure) and `user_footprint_column`
(whether each column was collected) after every collection, from `api.footprint.footprints`. My footprint, User 360,
My team and Users by manager all read this table, so they agree. A column not collected is `null` ("Not collected");
the pages say when the table has not been built yet. Users by manager and My team sort and filter on the footprint
columns on the server, over the whole line, with the state in the URL: `sort=fp_<key>` and repeated
`fp=<key>:<op>`, where `op` is `some` (more than 0), `none` (0) or `unknown` (not read). People with no figure sort
last in either direction. An unknown key or operator is a 422.

**Team views and drill-through (#58).** My team is Users by manager fixed to the session's own line (`me`) and starting
on direct reports; both pages sort A to Z by name and offer a "Direct reports / Whole line" switch (`direct_only`).
A count drills to the list behind it, filtered **on the server** to that person by Entra object ID, so the list's total is
the number in the cell (each filter has a test that seeds data and asserts it). The list shows a removable "Filtered to
<name>" chip and keeps its own role: where the viewer's role can't open the list, the count opens the person's User 360.

| Column | List (role) | Filter | List total equals |
|---|---|---|---|
| Groups owned | `/groups` (adoption) | `owner=` | live groups the person owns |
| Devices | `/devices` (admin) | `user_id=` | distinct live devices with the person as registered owner or user |
| OneDrive used (GB) | `/onedrive-accounts` (adoption) | `user_id=` | the person's accounts (a deleted account is listed, and not in the GB figure) |
| Power Apps, Power Automate flows | `/power-platform?tab=items` (adoption) | `owner=` with `kind=app` or `kind=flow` | live apps or flows the person owns |
| Power BI items owned | `/power-bi?tab=items` (adoption) | `owner_object_id=` | live items of every type the person owns |
| Bookings calendars | `/bookings` (adoption) | `user_id=` | live calendars where the person is the mailbox or a live staff member |
| Loop, Whiteboard files | `/onedrive-files` (admin) | `owner=` with `kind=loop` or `kind=whiteboard` | live stored files of that kind the person owns |
| Lists in OneDrive | `/onedrive-files` per-person table (admin) | `owner=` | the person's list count (system-created lists left out) |
| Calendar shared with | `/calendar-sharing` (admin) | `user_id=` | the stored permission count: every entry of the person's calendar, the whole-organisation default included (the unfiltered list leaves default entries out unless `kind=default`) |

Mailbox, Viva Engage posts, SharePoint files synced or viewed, To Do, profile photo, Teams apps installed and External
tenants have no list of their own to filter (they are per-person usage-report rows, flags or distinct-tenant counts), so
they open User 360. A figure that was never collected shows "Not collected", one not
yet read for this person "Not read", never 0. Departments under 5 people fold into "Other" in adoption breakdowns
(`MIN_GROUP_SIZE = 5`, default chosen 11 Dec 2026; no breakdown exists yet).

**Adoption gaps (My team, Users by manager).** Over the **enabled, licensed members** of the line (user type member,
account enabled, at least one live licence), per card: `count` = people with none of the thing, `base` = people whose
figure is known, `unknown` = people not read. Cards: no Power Apps, no flows, no Loop or Whiteboard files, no profile
photo (`absent` only), no open To Do tasks, no Viva Engage posts. Totals and gaps are computed for lines of up to
5,000 people.

**Scope.** `/me/footprint` takes the person from the session; a local account (no directory identity) gets 403.
`/inventory/users/{id}/footprint` is 404 outside the caller's scope. Calendar-sharing detail is shown to the person and
administrators only; admin roles, delegated grants and concerns only to administrators.

## Partner tenant names (issue #186)

Worked out at read time (`shared/tenant_names.py`), nothing stored. For each tenant, the first that applies:

1. `graph`: `external_tenants.display_name` when its `name_status` is `found`, or the matching `cross_tenant_partners` row with status `found`.
2. `partner`: a `cross_tenant_partners.display_name` Graph didn't confirm.
3. `member_domain`: the domains of the tenant's current external shared channel members' emails and inbound shared profile UPNs, most common first (ties A to Z); label "Unknown tenant (a.example, b.example)" (at most two). A guest UPN `name_domain#EXT#@home` counts as `domain`.
4. `none`: label "Tenant not found in Microsoft's directory" when `name_status` is `not_found`, else the tenant ID.

`not_found` is true when the source is 3 or 4 and Graph said 404. A 404 is retried after `NAME_TTL_DAYS` (30). The "People in external shared channels" concern evidence lists partner tenants by this label.

## Duplicate semantic models (issue #162)

`shared/powerbi_names.py`. A model's comparison name is its name trimmed, with runs of spaces collapsed, case folded,
and any trailing copy suffix removed, repeatedly: ` (1)`, ` (Copy)`, ` - Copy`, ` - Copy (2)`, ` Copy`. Two or more
semantic models with the same comparison name (the whole name, never a prefix) are duplicates, wherever they live. Models
are counted, not names, so three copies are three findings. A model with no name is never a duplicate. "Sales Report"
and "Sales Reporting" are different names; "Sales Report" in two workspaces is a duplicate. The same function feeds the
concern, `/inventory/powerbi/duplicates` and the summary counts.

## Power BI workbooks (issue #159)

The scanner's `workbooks` list under each workspace is stored as items of type `workbook` (name, data source usages,
users) and counted in `powerbi_workspaces.workbook_count`. Learn documents a workbook as a name and its data source
usages with no ID, so the item ID is `workbook-` plus the first 32 hex characters of SHA-1 of `{workspace id}|{name}`
when the scanner gives none (stable between runs; two workbooks of the same name in one workspace collapse into one).
## Small KPIs and chart bins (issue #155)

| Figure | Rule | Where |
|---|---|---|
| Devices per person | Distinct devices with a person (`principal_type = user`) as registered owner or user, divided by the distinct people; one decimal; devices without an owner are not counted; `None` when nobody owns a device | `api/routers/devices.py` |
| Median days since sign-in (Guests) | Median of whole days since `last_successful_sign_in_date_time`, among guests who have one (never signed in is left out); the mean of the two middle values when even; one decimal | `api/routers/guests.py` (`median_days`) |
| Plans per group | Plans divided by groups that own at least one plan; one decimal | `api/routers/planner.py` |
| Plans by number of tasks | Bins 0, 1 to 10, 11 to 100, 101 to 200, over 200 (inclusive upper bounds); plans whose tasks were not counted are a separate "Not read" bin | `api/routers/planner.py` (`TASK_BINS`) |
| Bookings activity bands | Active (last appointment within 30 days), Quiet (within 90), Dormant (longer), None in the window, Not read; the same bands as the table's Activity column | `frontend/src/pages/BookingsPage.tsx` |
| Users in external shared channels | One finding per distinct person with an outbound profile in another tenant; evidence is the number of tenants (pure functions in `shared/concerns_external_users.py`; registered as the check `user_in_external_channels`, Low, issue #163) | `shared/concerns_external_users.py` |
