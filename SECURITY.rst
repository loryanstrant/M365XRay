M365 X-Ray security and privacy
==============================

Report a security concern privately
-----------------------------------

Do not put incident details, tenant identifiers, screenshots, logs or credentials
in a public issue or pull request. Use the repository's private vulnerability
reporting option if available. Otherwise, contact the maintainer privately or
request a private contact route without describing the issue publicly.

Include the affected release or commit, deployment method, impact and a sanitised
description using fictional data. If your organisation may be affected, notify
your incident response team immediately. Do not wait for a maintainer response.

Before connecting a tenant
--------------------------

* Assign owners for the deployment, the Entra registration and the information
  collected. Agree on a purpose, permitted audiences and retention periods.
  Use fictional demo data until the collection scope has been approved.
* Separate **what the application can collect** from **what people can view**.
  The worker uses application permissions, independent of the person viewing
  a report. Restricting dashboard access does not reduce the app's grants.
* Review the in-app Setup guide and `collector reference <docs/collectors/README.md>`_.
  Select only the required permissions. For example, directory access alone
  does not cover sign-in activity or Bookings. Check workload-specific requirements
  before enabling Power BI or Power Platform.
* Disabling a collector does not withdraw consent or erase earlier records.
  Review unused grants in Entra when the reporting scope changes.

Who should have access?
-----------------------

Configure **Settings > Sign-in and access** before opening access to others.
Where a pilot is intended, restrict report access to the pilot group; do not
assume that leaving the administrator group empty restricts ordinary sign-in.

* **My M365** is the signed-in person's own view. A local administrator is
  not a substitute for a directory user when checking personal reports.
* **My team** follows collected manager relationships. Check the reporting
  hierarchy, including indirect reports, before giving managers access.
* **Adoption** can expose named information across the organisation. Grant
  it deliberately rather than using it as the default for team managers.
* **Administrators** can change collection settings and access sensitive reports.
  Keep this group small and protect the local recovery account separately.

Review these assignments when people change roles. A missing activity date
can reflect collection coverage or reporting delays. Do not treat a usage
count as evidence of individual performance.

What leaves the installation?
-----------------------------

Collection contacts Microsoft services. The Setup guide lists network
destinations. The local PostgreSQL database can contain names, guest addresses,
group memberships, app permissions, sharing information, activity dates and
history. Protect the host, volumes, backups, exports and diagnostic logs as
organisational data.

**Ask is optional.** When enabled, the configured language model receives
questions and the X-Ray data retrieved to answer them. Review the provider,
processing location, data handling and conversation retention settings first.
Local retention settings do not determine the provider's retention policy.

Operational safeguards
----------------------

* Keep evaluation instances on loopback. For shared access, use HTTPS, restrict
  network access to the intended audience and keep database and backend ports
  private. Do not expose development servers.
* Protect the environment file and use distinct random secrets per installation.
  The Fernet key protects stored application secrets, not the entire database.
  Keep a recoverable copy of the matching key separately from database backups.
  Replacing the key alone will not re-encrypt existing values.
* Track the Entra credential expiry. Before expiry, provision a replacement,
  save it in Settings, confirm the connection and a collection, then retire
  the old credential. If exposure is suspected, follow incident procedures
  immediately and revoke affected credentials.
* When retiring an installation, stop collection, remove its access and
  credentials, and dispose of data and backups according to policy. Confirm
  whether a registration is shared before removing it. Stopping containers
  alone does not delete the database.

See the `operator guide <docs/operator-guide.rst>`_ for installation and recovery.
