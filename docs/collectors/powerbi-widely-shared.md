# Collector: `powerbi.widely_shared` (Power BI widely shared)

Power BI items published to the web or shared by a link with the whole organisation, with who shared
them. Source: `worker/collectors/powerbi_widely_shared.py`, `worker/collectors/powerbi_common.py`
(`transform_shared`).

| | |
|---|---|
| Endpoints | `GET https://api.powerbi.com/v1.0/myorg/admin/widelySharedArtifacts/publishedToWeb` and `GET .../admin/widelySharedArtifacts/linksSharedToWholeOrganization` |
| Version | Power BI REST `v1.0/myorg` |
| Token and access | As [powerbi.inventory](powerbi-inventory.md): scope `https://analysis.windows.net/powerbi/api/.default`, the tenant setting "Service principals can access read-only admin APIs", no Power BI permissions on the app |
| Rate limit | 200 requests an hour per endpoint (Microsoft Learn); not counted by the code |
| Depends on | `powerbi.inventory` |
| Default schedule | Daily (`source = powerbi`) |
| Tables | `powerbi_widely_shared` (key `id` = `<kind>\|<artifactId>\|<sharer>`; `share_kind` is `published_to_web` or `org_link`) |
| API | `GET /inventory/powerbi/widely-shared` (admin) |

## How it runs

Sequential: both endpoints are read in full, one after the other, paged by `continuationToken`. There is
no batching and no concurrency. Per entry the item ID (`artifactId`, lower-cased), type, display name,
access right, share type and sharer are kept.

**Cap.** At most **100 pages** per endpoint (`MAX_PAGES`). Reaching it makes the run **partial** with a reason
("The ... list has more than 100 pages, so only the first pages were read"), `detail.truncated` lists the
endpoints affected, the rows read are kept and nothing is swept.

**Response casing (live fact, PR #171).** The live service returns the top-level list as
`ArtifactAccessEntities` (PascalCase) although the documentation shows `artifactAccessEntities`. PR #171
makes the collector read either casing, and the continuation token in either casing. The code on `main`
at the time of writing (`read_all` in `worker/collectors/powerbi_widely_shared.py`) reads only the
camelCase names, so until #171 merges a PascalCase answer reads as zero entries.

## Change detection

* **Full read each run, no delta, no watermark, no checkpoint.**
* **Deletions.** The table is swept after a succeeded run (the collector never marks itself incomplete), so
  an item no longer widely shared disappears at the next run. A failed endpoint fails the run and a list
  cut off at the page cap makes it partial, so a half-read list is never swept.

## Identity resolution

The sharer's `graphId` is the Entra object ID and is used as it is. When it is not a GUID, the sharer's
e-mail address and then identifier are looked up through `principals`. `sharer_resolved` is true when an
object ID was found; the original identifier, e-mail and display name are always kept. Unresolved counts
are in `detail.principals`. The row key uses the sharer identifier (lower-cased), so one item shared by two
people is two rows.

## Skipped

A 401/403 ends the run **skipped** with the Power BI setup steps (anchor `power-bi`).

Run detail: `published_to_web`, `org_links`, `principals`.

Run it on its own: `python -m worker.run powerbi.widely_shared`.
