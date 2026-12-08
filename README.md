# M365 X-Ray

M365 X-Ray shows everything in your Microsoft 365 tenant, connected: people, guests, groups,
Teams, SharePoint and OneDrive, devices, licences, apps and admin roles, Bookings, Planner,
OneNote, Power Platform and Power BI. It shows who owns what, how active it is, how it is linked,
how it is changing and what needs attention — beyond what the admin centres show. It replaces the
Power Platform and Power BI solution *M365 Insights* and runs anywhere Docker runs, or in Azure.

[![Deploy to Azure](https://aka.ms/deploytoazurebutton)](https://portal.azure.com/#create/Microsoft.Template/uri/https%3A%2F%2Fraw.githubusercontent.com%2Floryanstrant%2FM365XRay%2Fmain%2Finfra%2Fazuredeploy.json)

> Community project, MIT-licensed. Not covered by a Microsoft support agreement.

**Status:** in development. Nothing is ready to deploy yet. The build plan is in
[docs/plan/](docs/plan/README.md).

> **The Azure deployment has not been tested yet.** The Deploy to Azure button is wired up, but
> it is tested and documented at the end of the build, once the collectors and pages exist and
> images have been published. Use the local quick start below for now.

## Quick start (local)

This runs M365 X-Ray on your own computer so you can try it. It is not set up for other people to
reach. Contributor notes (tests, migrations, front-end checks) are in
[docs/development.md](docs/development.md).

1. **Install a container engine.** Either works:
   - **Rancher Desktop** on Windows. In *Preferences → Container Engine*, choose **dockerd
     (moby)**, not containerd. You can turn Kubernetes off; it is not needed. In *Preferences →
     Virtual Machine* (or *WSL*), give it enough memory — 6 GB or more — for Postgres, the API, the
     worker and the front-end build.
   - **Docker Desktop.**
2. **Check the ports are free.** M365 X-Ray uses port 8005 for the dashboard and 5437 for its
   database. Windows sometimes reserves ranges of ports. To see them, open a terminal and run:

   ```
   netsh int ipv4 show excludedportrange protocol=tcp
   ```

   If 8005 or 5437 falls inside a listed range, pick other numbers and set `API_PORT` or `DB_PORT`
   in `.env` (next step).
3. **Create your settings file.** Copy `.env.example` to a new file called `.env` in the same
   folder.
4. **Generate an encryption key** and paste it after `FERNET_KEY=` in `.env`. If you have Python:

   ```
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

   With no Python installed, use a container instead:

   ```
   docker run --rm python:3.12-slim python -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
   ```
5. **Set a database password.** After `POSTGRES_PASSWORD=` in `.env`, type a password made of
   letters and digits only.
6. **Start it.** In a terminal in the project folder, run:

   ```
   docker compose up -d --build
   ```

   The first run takes a few minutes while it builds.
7. **Open the dashboard** at <http://localhost:8005> (or the `API_PORT` you chose) and sign in as
   **admin** with password **change-me**. These are development defaults: change `ADMIN_PASSWORD`,
   `SECRET_KEY` and `APP_ENV` before you run it anywhere other people can reach.
8. **Stop it** with `docker compose down`. Your data is kept. To wipe the database and start
   again, run `docker compose down -v`.

### Development mode

To edit the code and see changes straight away, layer the development override on top:

```
docker compose -f docker-compose.yml -f docker-compose.dev.yml up
```

This reloads the API when you save a file and runs the front end with hot reload at
<http://localhost:5178> (or the `WEB_PORT` you chose).

## License

[MIT](LICENSE)
