"""Where the Power Platform HTTP access lives: hosts, token scopes, URLs, paging.

Everything that depends on *which route* the app uses to reach Power Platform is
here, so the route can be swapped in one place (``DECISIONS.md`` -> "Power
Platform access"). Two routes are described; ``ROUTE`` picks the one in use:

* ``admin`` (**primary**, verified live app-only across every environment): the
  admin endpoints behind the Power Platform admin centre. BAP admin environments
  (``api.bap.microsoft.com``, with ``$expand=properties.capacity``), PowerApps admin
  apps and connections (``api.powerapps.com``, api-version ``2016-11-01``,
  ``nextLink`` paging) with a token for ``https://service.powerapps.com/.default``,
  and Flow admin ``v2/flows`` (``api.flow.microsoft.com``) with a token for
  ``https://service.flow.microsoft.com/.default``. Needs the management-app
  registration, which is tenant-wide, so new environments are covered.
* ``platform`` (alternative): the Power Platform API (``api.powerplatform.com``,
  scope ``https://api.powerplatform.com/.default``, api-version ``2024-10-01``).
  Live it still answers 403 "Caller is not an authorized app" app-only; switch
  ``ROUTE`` if that starts returning 200.

The transforms read the same data shapes (environments, apps, flows, connectors,
connections) from either route. No imports from ``worker.graph``: it reads
``HOST_SCOPES`` from here.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

ROUTE = "admin"

# --- admin route ------------------------------------------------------------------------
BAP_HOST = "api.bap.microsoft.com"
POWERAPPS_HOST = "api.powerapps.com"
FLOW_HOST = "api.flow.microsoft.com"
POWERAPPS_SCOPE = "https://service.powerapps.com/.default"
FLOW_SCOPE = "https://service.flow.microsoft.com/.default"
BAP_VERSION = "2021-04-01"
LEGACY_VERSION = "2016-11-01"

# --- Power Platform API route -------------------------------------------------------------
HOST = "api.powerplatform.com"
BASE = f"https://{HOST}"
SCOPE = f"{BASE}/.default"
API_VERSION = "2024-10-01"
#: App ID of Microsoft's "Power Platform API" service principal (must exist in the tenant).
API_APP_ID = "8578e004-a5c6-46e7-913e-12f58912df43"

APPS_PAGE = 100
#: Safety stop only: never follow one list further than this many pages (a runaway ``nextLink``
#: loop). Far above any real environment; a run that reaches it is partial, with the reason.
MAX_PAGES = 20_000

#: Token scope per host, read by ``worker.graph``. Hosts not listed get the Graph token.
HOST_SCOPES: dict[str, list[str]] = {
    BAP_HOST: [POWERAPPS_SCOPE],
    POWERAPPS_HOST: [POWERAPPS_SCOPE],
    FLOW_HOST: [FLOW_SCOPE],
    HOST: [SCOPE],
}

NOT_REGISTERED = (
    "Power Platform refused the app: it is not registered as a Power Platform management app. "
    "Register it (pac admin application register --application-id <client ID>, or run the "
    "setup script's Power Platform section), then test again."
)
NO_ROLE = (
    "Power Platform refused the app: it is registered but has no Power Platform role. Give "
    "its service principal the Power Platform Reader role at tenant scope (Setup guide, Power "
    "Platform), then test again."
)


def refusal_reason(message: str = "") -> str:
    """What a 401/403 from Power Platform means for the route in use, and the fix."""
    if ROUTE == "admin":
        return NOT_REGISTERED
    return NOT_REGISTERED if "not an authorized app" in message.lower() else NO_ROLE


def admin_host_scope(host: str) -> list[str]:
    return HOST_SCOPES[host]


# --- URLs -------------------------------------------------------------------------------
def environments_url(top: int | None = None) -> str:
    if ROUTE == "admin":
        return (f"https://{BAP_HOST}/providers/Microsoft.BusinessAppPlatform/scopes/admin/environments"
                f"?api-version={BAP_VERSION}&$expand=properties.capacity")
    extra = f"&$top={top}" if top else ""
    return f"{BASE}/environmentmanagement/environments?api-version={API_VERSION}{extra}"


def _powerapps_admin(environment_id: str, leaf: str) -> str:
    return (f"https://{POWERAPPS_HOST}/providers/Microsoft.PowerApps/scopes/admin/environments/"
            f"{environment_id}/{leaf}?api-version={LEGACY_VERSION}")


def apps_url(environment_id: str, top: int = APPS_PAGE) -> str:
    if ROUTE == "admin":
        return _powerapps_admin(environment_id, "apps")
    return f"{BASE}/powerapps/environments/{environment_id}/apps?api-version={API_VERSION}&$top={top}"


def flows_url(environment_id: str) -> str:
    if ROUTE == "admin":
        return (f"https://{FLOW_HOST}/providers/Microsoft.ProcessSimple/scopes/admin/environments/"
                f"{environment_id}/v2/flows?api-version={LEGACY_VERSION}&include=includeSolutionCloudFlows")
    return f"{BASE}/powerautomate/environments/{environment_id}/cloudFlows?api-version={API_VERSION}"


def connections_url(environment_id: str) -> str:
    if ROUTE == "admin":
        return _powerapps_admin(environment_id, "connections")
    return f"{BASE}/connectivity/environments/{environment_id}/connections?api-version={API_VERSION}"


def custom_connectors_url(environment_id: str) -> str:
    """Custom connectors of one environment (admin scope): the PowerApps ``apis`` list, custom only."""
    return (f"https://{POWERAPPS_HOST}/providers/Microsoft.PowerApps/scopes/admin/environments/"
            f"{environment_id}/apis?api-version={LEGACY_VERSION}"
            f"&$filter=environment%20eq%20%27{environment_id}%27%20and%20isCustomApi%20eq%20%27True%27")


#: DLP policies (tenant and environment level), BAP admin. ``v2`` carries ``connectorGroups``; the
#: older list carries ``definition.apiGroups`` (hbi / lbi). Both shapes are read.
DLP_VERSION = "2016-11-01"


def dlp_policies_url(v2: bool = True) -> str:
    leaf = "v2/apiPolicies" if v2 else "apiPolicies"
    return (f"https://{BAP_HOST}/providers/Microsoft.BusinessAppPlatform/scopes/admin/{leaf}"
            f"?api-version={DLP_VERSION}")


# --- paging -----------------------------------------------------------------------------
def next_link(body: Any) -> str | None:
    """The next-page URL, whichever spelling the endpoint uses."""
    if not isinstance(body, Mapping):
        return None
    for key, value in body.items():
        if isinstance(key, str) and key.lower() in ("@odata.nextlink", "nextlink") and value:
            return str(value)
    return None


def items_of(body: Any) -> list[dict[str, Any]]:
    """The ``value`` array of a list response (empty for a 204's empty body)."""
    if not isinstance(body, Mapping):
        return []
    return [i for i in body.get("value") or [] if isinstance(i, dict)]


async def list_pages(graph: Any, url: str, *, max_pages: int | None = None) -> tuple[list[dict[str, Any]], bool]:
    """Every item across pages, and whether the page cap stopped the read with more still to come."""
    items: list[dict[str, Any]] = []
    nxt: str | None = url
    pages = 0
    max_pages = MAX_PAGES if max_pages is None else max_pages
    while nxt and pages < max_pages:
        body = await graph.request(nxt)
        items.extend(items_of(body))
        nxt = next_link(body)
        pages += 1
    return items, bool(nxt)


async def list_all(graph: Any, url: str) -> list[dict[str, Any]]:
    """Every item across pages (``graph`` is the shared client; retries and gates apply)."""
    return (await list_pages(graph, url))[0]
