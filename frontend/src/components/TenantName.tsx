import CopyButton from "./CopyButton";

/** Worded after the API's `NOT_FOUND_LABEL` / `NOT_FOUND_HINT` (shared/tenant_names.py). */
export const TENANT_NOT_FOUND = "Tenant not found in Microsoft's directory";
export const TENANT_NOT_FOUND_HINT =
  "Microsoft's directory has no record of this tenant ID. It may have been deleted, or it may be a test tenant.";

export interface TenantNameProps {
  /** The best name known (a name, "Unknown tenant (domain)", or null when nothing names it). */
  name: string | null;
  domain: string | null;
  tenantId: string | null;
  /** Microsoft's directory reports no such tenant and nothing else names it. */
  notFound?: boolean;
  /** Where the name came from (graph, partner, member_domain, none), shown on hover. */
  source?: string | null;
  /** Hide the copy button, for dense tables. */
  compact?: boolean;
}

const SOURCE_HINT: Record<string, string> = {
  graph: "Name from Microsoft's tenant directory.",
  partner: "Name from the cross-tenant access partner configuration.",
  member_domain: "Microsoft doesn't know this tenant. The name is worked out from the email domains of its people.",
};

/** A partner tenant: name and default domain first, the tenant ID second (smaller, copyable). */
export default function TenantName({ name, domain, tenantId, notFound, source, compact }: TenantNameProps) {
  const primary = name ?? (notFound ? TENANT_NOT_FOUND : tenantId ?? "Unknown tenant");
  const tip = notFound ? TENANT_NOT_FOUND_HINT : source ? SOURCE_HINT[source] : undefined;
  return (
    <span className="block min-w-0" data-testid="tenant-name">
      <span className="block truncate font-medium text-slate-900 dark:text-slate-100" title={tip}>
        {notFound && !name && <span aria-hidden>? </span>}
        {primary}
      </span>
      {domain && (
        <span className="block truncate text-xs text-slate-500 dark:text-slate-400">{domain}</span>
      )}
      {tenantId && primary !== tenantId && (
        <span className="flex items-center gap-1 text-xs text-slate-500 dark:text-slate-400">
          <span className="truncate font-mono text-[11px]">{tenantId}</span>
          {!compact && <CopyButton text={tenantId} label="Copy ID" />}
        </span>
      )}
    </span>
  );
}
