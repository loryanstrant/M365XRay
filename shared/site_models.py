"""SharePoint sites, their usage and their lists (collectors ``sharepoint.sites`` and
``sharepoint.lists``, issues #42 and #43).

* ``sites``: one row per site, keyed on Graph's composite site ID
  (``host,siteCollectionId,webId``). Source: ``GET /sites/getAllSites``, which includes
  OneDrive personal sites. Hub, sharing capability and sensitivity label are not in Graph
  v1.0 (they need the SharePoint admin API, which needs a certificate), so those columns
  stay NULL and the page says "Not collected". Beta ``lockState`` and ``template`` are not
  returned for an app-only token (checked live), so they are not stored.
* ``site_usage``: the site usage report, one row per site collection, keyed on the report's
  ``Site Id``, which is the site-collection GUID (the middle part of the composite ID).
  Shared with ``usage.sharepoint_site`` (phase 6).
* ``site_lists``: the visible (non-hidden) lists of each non-personal site, with an item
  count and the newest item's modified time. Graph v1.0 has no count property, so a second
  pass counts items by paging them (``$select=id,lastModifiedDateTime``), capped at 100,000.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Index, Integer, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from shared.db import Base
from shared.history_models import ObjectMixin


class Site(ObjectMixin, Base):
    """A SharePoint site (site collection root, subsite or OneDrive personal site)."""

    __tablename__ = "sites"
    __object_type__ = "site"
    __tracked_fields__ = ("display_name", "web_url", "archive_status")
    __table_args__ = (
        Index("ix_sites_site_collection_id", "site_collection_id"),
        Index("ix_sites_group_id", "group_id"),
        Index("ix_sites_is_personal_site", "is_personal_site"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    site_collection_id: Mapped[str | None] = mapped_column(Text)
    web_id: Mapped[str | None] = mapped_column(Text)
    host_name: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    web_url: Mapped[str | None] = mapped_column(Text)
    is_personal_site: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_site_collection_root: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    data_location_code: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # siteCollection.archivalDetails.archiveStatus, when Graph returns it.
    archive_status: Mapped[str | None] = mapped_column(Text)
    # The Microsoft 365 group behind the site (from group_details); NULL for others.
    group_id: Mapped[str | None] = mapped_column(Text)
    owner_principal_name: Mapped[str | None] = mapped_column(Text)
    owner_display_name: Mapped[str | None] = mapped_column(Text)
    # Not available from Graph v1.0: NULL unless the optional, undocumented admin-list source
    # is on (``app_config.sharepoint_admin_list_enabled``, issue #133), which fills the first
    # three of these and ``allow_guest_sign_in``, ``created_by``, ``lock_state_code``, ``admin_archive_status`` and the
    # two link counts.
    hub_site_id: Mapped[str | None] = mapped_column(Text)
    hub_name: Mapped[str | None] = mapped_column(Text)
    sharing_capability: Mapped[str | None] = mapped_column(Text)
    allow_guest_sign_in: Mapped[bool | None] = mapped_column(Boolean)
    created_by: Mapped[str | None] = mapped_column(Text)
    # The list's raw ``State`` integer (undocumented values: shown as "Unknown (n)").
    lock_state_code: Mapped[int | None] = mapped_column(Integer)
    # The admin list's own ArchiveStatus text (``archive_status`` above is Graph's).
    admin_archive_status: Mapped[str | None] = mapped_column(Text)
    anonymous_link_count: Mapped[int | None] = mapped_column(Integer)
    company_link_count: Mapped[int | None] = mapped_column(Integer)
    sensitivity_label_id: Mapped[str | None] = mapped_column(Text)
    # Counters written by sharepoint.lists.
    list_count: Mapped[int | None] = mapped_column(Integer)
    lists_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SiteUsage(ObjectMixin, Base):
    """One site collection's row of the site usage report (D30)."""

    __tablename__ = "site_usage"

    site_id: Mapped[str] = mapped_column(Text, primary_key=True)
    report_date: Mapped[date | None] = mapped_column(Date)
    period: Mapped[str | None] = mapped_column(Text)
    site_url: Mapped[str | None] = mapped_column(Text)
    owner_principal_name: Mapped[str | None] = mapped_column(Text)
    owner_display_name: Mapped[str | None] = mapped_column(Text)
    root_web_template: Mapped[str | None] = mapped_column(Text)
    file_count: Mapped[int | None] = mapped_column(BigInteger)
    active_file_count: Mapped[int | None] = mapped_column(BigInteger)
    page_view_count: Mapped[int | None] = mapped_column(BigInteger)
    visited_page_count: Mapped[int | None] = mapped_column(BigInteger)
    storage_used_bytes: Mapped[int | None] = mapped_column(BigInteger)
    storage_allocated_bytes: Mapped[int | None] = mapped_column(BigInteger)
    last_activity_date: Mapped[date | None] = mapped_column(Date)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Names (URL, owner) were concealed by the tenant's report privacy setting.
    url_concealed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class SiteSharingActivity(ObjectMixin, Base):
    """One site collection's sharing EVENTS in the beta site usage report period (collector
    ``sharepoint.sharing_activity``, issue #62, phase 1).

    The four counts are how many times items were shared with each kind of link during the
    period. They are not the links that exist today. Keyed on the report's ``siteId``, the
    site-collection GUID, like ``site_usage``.
    """

    __tablename__ = "site_sharing_activity"

    site_id: Mapped[str] = mapped_column(Text, primary_key=True)
    period: Mapped[str | None] = mapped_column(Text)
    report_date: Mapped[date | None] = mapped_column(Date)
    #: Items shared with an Anyone link (``anonymousLinkCount``).
    anyone_link_events: Mapped[int | None] = mapped_column(Integer)
    #: Items shared with a People in your organisation link (``companyLinkCount``).
    organisation_link_events: Mapped[int | None] = mapped_column(Integer)
    #: Items shared with specific people who are guests (``secureLinkForGuestCount``).
    guest_link_events: Mapped[int | None] = mapped_column(Integer)
    #: Items shared with specific people who are members (``secureLinkForMemberCount``).
    member_link_events: Mapped[int | None] = mapped_column(Integer)
    external_sharing: Mapped[bool | None] = mapped_column(Boolean)
    sensitivity_label_id: Mapped[str | None] = mapped_column(Text)
    unmanaged_device_policy: Mapped[str | None] = mapped_column(Text)


#: ``list.template`` of a generic list: the default for the Lists view and the large-list check.
GENERIC_LIST = "genericList"


class SiteList(ObjectMixin, Base):
    """A visible list or library of a site."""

    __tablename__ = "site_lists"
    __table_args__ = (Index("ix_site_lists_site_id", "site_id"),)

    site_id: Mapped[str] = mapped_column(Text, primary_key=True)
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    web_url: Mapped[str | None] = mapped_column(Text)
    # list.template: genericList, documentLibrary, ...
    template: Mapped[str | None] = mapped_column(Text)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    content_types_enabled: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Counted by paging /lists/{id}/items?$select=id,lastModifiedDateTime (Graph has no count
    # property). Only these aggregates are stored, never the items. A list of 100,000 items
    # or more stops the count: item_count = 100000 and item_count_capped = true ("100,000+").
    item_count: Mapped[int | None] = mapped_column(BigInteger)
    item_count_capped: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    last_item_modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    item_count_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    item_pages: Mapped[int | None] = mapped_column(Integer)
    # List item delta for a large generic list (migration 0055): the delta link from the last sync,
    # when it was taken, and when the list was last counted in full by paging (the delta then
    # adjusts that count; a full recount happens every 90 days or when the link is refused).
    items_delta_link: Mapped[str | None] = mapped_column(Text)
    items_delta_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    items_full_count_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
