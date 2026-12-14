M365 X-Ray operator guide
=========================

Start with a local evaluation
-----------------------------

Follow the `local quick start <../README.md#quick-start-local>`_ to prepare
the environment file and start the containers. Confirm that the dashboard
is accessible only from the intended network. Sign in with the bootstrap
administrator and use **Load demo data** to explore without connecting a tenant.

Connect a tenant
----------------

1. Review `security and privacy <../SECURITY.rst>`_ and the
   `permissions for each collector <collectors/README.md>`_. Decide which
   reports to enable and who can see the results.
2. Select **Settings > Clear demo data**. Follow the
   `first-run checklist <../README.md#first-run-checklist>`_ to register the
   application, save the connection details and test the connection.
3. Review the `configuration settings <../README.md#configuration>`_, including
   access groups and schedules. Start a collection from **Run history**.
4. Confirm the required collectors completed and check **Data freshness**.
   Compare a familiar group and its owners with Entra before using the reports.

Run the service
---------------

* **After a scheduled run:** investigate failures and skipped collectors
  before interpreting missing data. Check the `calculation rules <calculations.md>`_
  if an activity or ownership status is unexpected.
* **When access changes:** review group assignments and reporting lines.
  Check what a non-administrator can see before widening access.
* **Before an upgrade:** record the revision, back up PostgreSQL and preserve
  the matching configuration and encryption key separately. Test recovery in
  isolation. Follow the `upgrade and troubleshooting steps <../README.md#operations-and-troubleshooting>`_.
* **Before retiring the service:** stop collection, review grants and
  credentials, and apply the organisation's retention policy to stored data,
  backups and exports.
