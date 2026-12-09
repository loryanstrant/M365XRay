// Types for /inventory/calendar-sharing (api/routers/calendar_sharing.py).
import type { RunFreshness } from "./apps";

export interface CalendarGrantRow {
  user_id: string;
  permission_key: string;
  owner_name: string | null;
  owner_upn: string | null;
  shared_with_address: string | null;
  shared_with_name: string | null;
  shared_with_user_id: string | null;
  shared_with_domain: string | null;
  role: string | null;
  role_label: string | null;
  is_external: boolean;
  is_inside_organization: boolean | null;
  is_default_entry: boolean;
  demo: boolean;
}

export interface CalendarSharingSummary {
  totals: {
    mailboxes_read: number;
    no_mailbox: number;
    out_of_scope: number;
    grants: number;
    external_grants: number;
    calendars_shared_externally: number;
    calendars_shared: number;
  };
  roles: { role: string; label: string; count: number }[];
  default_roles: { role: string | null; label: string; count: number }[];
  external_domains: { domain: string; count: number }[];
  freshness: RunFreshness;
}
