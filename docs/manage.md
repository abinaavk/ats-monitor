# Services page (formerly the Manage tab)

Which page holds what, and how the menus are ordered: [where-things-are.md](where-things-are.md). Server settings and host tools are
edited in Settings → This server.
Each service's CPU and memory trends are on the Overview tab of its panel; deploy history, rollback,
health checks and backup schedules are on its "Deploys & health" tab.
It calls the ATS CLI through `manage_api.py`; deployment and server operations
belong to ATS rather than a second implementation in the monitor.

## Docker's disk space

Docker tab, **Images**: how full the disk is, what images and build cache take, and how much of what the builds of ATS's own services left can go. **Clear** does it now; the switch does it every
night, for what was not needed for the days you choose. Administrators only (`GET`/`PUT /api/manage/docker/space`, `POST /api/manage/docker/space/clear`). What is kept and why is in ATS's docs/docker-space.md.
An ATS that does not know this yet shows no such box.

## Linux updates

Settings > This server. The Linux updates that wait on the server, security updates apart from the others, with two buttons to install them. What restarts meanwhile is said before you confirm, and what is left to do afterwards is
said on the card. Administrators only (`GET /api/manage/linux/updates`, `POST /api/manage/linux/updates/check`, `/install` with `{"what": "security"}` or `"all"`, `/restart`). What is never done is in ATS's `docs/linux-updates.md`.

## App store

The App store button on the Services page. Known apps such as Jellyfin, Vaultwarden and Uptime Kuma, installed with a name, an address and, where an app needs it, a folder it may read. Each becomes an ordinary service with logs, limits and backups, and can be
behind a sign-in from its first moment. Update makes a backup first. Administrators only (`GET`/`POST /api/manage/store/apps`, `POST /api/manage/store/installed/<name>/update`, `PUT .../folders`). The apps and how they are set up are in ATS's `store/` folder
and `docs/app-store.md`.

## Private sites

The Sign-in tab of a service. Add the people who may open the site, turn the sign-in on, and list the addresses that have to stay open for webhooks and apps. The site's code does not change. Seeing it needs "See it" on the service, changing it "Change
settings" (`GET`/`PUT /api/manage/services/<name>/private` with `{"on": true, "people": [{"name": "Asha", "password": "..."}], "open": ["/api/webhook"]}`; a person without a password keeps the one they have). How it works is in ATS's `docs/private-sites.md`.

## The "Back soon" page

Settings > This server. While a site restarts or is down, its visitors see a short page that opens the site as soon as it is back, in place of Cloudflare's error. It is on by default and has a switch for each server. The
card names the sites whose visitors see it now, and offers to install nftables where a server lacks it. Administrators only (`GET`/`PUT /api/manage/soon`). How it works, and why it never hides an outage, is in ATS's `docs/back-soon.md`.

## Install together

The monitor change requires the matching ATS version with `--api` support.
Install the ATS review fixes first, then its Manage API change, then this monitor
change. Restart the existing ATS daemon as well as the monitor after upgrading;
headless requests do not launch the webhook listener. Existing monitor tabs keep working if ATS is unavailable; Manage shows
the connection or configuration error.

Configure ATS interactively once on the server before using headless mode. The
existing ATS instance configuration and database remain the source of truth.
Settings changes to the storage root affect future deployments; existing service
paths stay where they are.

Set these environment variables in the monitor's service configuration:

- `ATS_CLI`: executable command for the configured ATS instance. Default:
  `sudo -n python3 /home/gaia/ats/app.py`. The bridge appends `--api <operation>`
  and sends the request JSON over stdin. It never starts a shell.
- `ATS_MONITOR_JOBS_DIR`: optional private, persistent directory owned by the
  monitor user, for example `/var/lib/ats-monitor/jobs`. If omitted it uses a
  private directory under the system temp directory. Persistent storage keeps
  job history across machine reboots; detached jobs survive a monitor restart.

ATS requires root. If the monitor runs as another user, configure a root-owned
launcher for the intended ATS instance and a narrowly scoped noninteractive sudo
rule for that launcher. The launcher, ATS source, and every parent directory must
be protected from modification by the monitor user. Avoid granting general
passwordless Python or shell access. Configure instance variables such as
`ATS_CONFIG_FILE` in that launcher, since sudo may remove environment variables.
The monitor's existing login protects the management endpoints; management access
allows server changes and must be restricted to trusted administrators.


**Ready before it is asked.** Starting Python for every figure on a page is slow on a small server. So one ATS stays loaded beside the
Monitor and answers what only reads (`warm.py`); on a paired server the Monitor's own adapter does too. Each answer comes from a fresh
copy of it, which is gone afterwards. It ends after 15 minutes without a question and as soon as a file of ATS, of the Monitor or the
settings changed. Everything that changes something starts ATS as before, and so does every question when it is not there.
`ATS_MONITOR_WARM=0` switches it off.

## Supported controls

Select a service to view its status, resources, configuration, logs, backups,
git details and webhook settings. Start, stop, restart, update, redeploy and delete
are available there. Deploy offers Python, Node, static sites, or Docker and Docker Compose where the server has them. CPU, memory,
workers, ports, branches, environment variables and domains can be edited with
server validation. Saved domains and resource defaults are in Settings, along
with Cloudflare status, route synchronization and restart controls.

Long operations run as detached jobs. Closing a dialog or refreshing the page
does not cancel a job. The same service cannot start overlapping jobs. Failed
operations show the ATS error and progress log. Job history expires after 24 hours.

Docker is optional. A Docker deployment needs a Dockerfile in the repository
and Docker access for the configured service user. Compose deployment is not
supported. Systemd owns the container lifecycle; webhook updates rebuild the
image before restarting the service.

## Updated by pushes

The Monitor receives the pushes. A site deployed from it is connected to its repository by itself; for any other, open
**Git & Webhook** and press **Connect webhook**. The Monitor adds the webhook with the Git account connected in Settings → Git &
backups. Where that account cannot reach the repository, the tab shows the address and the secret to add there by hand
(`application/json`, push events only). Only pushes to the configured branch update the service. **Rotate secret** changes the
secret on both sides. How pushes travel, and what happens to one that never arrives: [docker.md](docker.md#pushes).

Use the Cloudflare panel to inspect route state. Sync preserves unrelated routes and the catch-all. Unowned hostnames need manual
review; the current ATS API does not automatically delete them.

## Validation and limitations

The bridge tests use a stub CLI. Browser flows exercise the real Flask bridge
with a deterministic fake ATS CLI, on desktop and phone viewports. These checks
do not verify the host's systemd, Docker daemon, Cloudflare tunnel, Google Drive
credentials or real GitHub deliveries. After installation, verify those on the
server using a disposable service before managing production services.

## Deleting services, editing the tunnel config, installing Docker and rclone

These work on whichever server is selected (Local or a Global); the work runs on that server.

* **Delete** always runs as a job and shows its steps (backup if requested, stop, disable, Cloudflare route, container and image, systemd unit,
  files, backups, record, reload). It can be repeated safely: a service whose unit never existed, a container that is already gone or a Drive backup
  that was already deleted no longer block it, and a missing Docker or rclone is reported as a note instead of failing the delete. A Cloudflare route
  that cannot be removed right now is also a note; run **Sync routes** or edit the config later. A real failure (for example the service will not stop)
  leaves everything in place so you can fix it and delete again.
* **Edit config file** (Settings → Cloudflare, or Manage → Settings → Cloudflare) opens the configured tunnel config in an editor. Saving validates
  the YAML and the ingress rules (and runs `cloudflared ingress validate` when installed), keeps the previous file as a timestamped backup
  (`config.yml.bak-YYYYmmdd-HHMMSS`, newest 10 kept), writes atomically keeping owner and mode, then restarts cloudflared. If cloudflared will not start
  with the change, the previous file is restored. An edit made on a stale copy is refused. `tunnel` and `credentials-file` cannot be removed, and
  only the file named in ATS settings is ever written.
* **Install** appears next to Docker, Docker Compose, Node.js, git, rclone or cloudflared when it is missing and the server has apt or dnf. It asks for confirmation,
  then installs the distribution package (starting Docker and adding the ATS service user to the `docker` group for Docker). cloudflared is not in
  the distributions: ATS adds Cloudflare's own signed package repository (`pkg.cloudflare.com`) and installs it from there. rclone still needs its
  Google Drive remote configured with `rclone config`.

## How a Python service starts

ATS starts Python apps with gunicorn from an *entry point*, `file:object`. It is `app:app` unless you say otherwise. The deploy dialog looks at the
code and fills in what it finds (`wsgi:application`, `server.main:create_app()`), and **Configuration → App entry point** changes it later. ASGI
apps (FastAPI, Starlette, Quart) get the server they need.

The dialog also fills in the build command, the start command and the folder with the finished files for Next.js, Vite and other frameworks.
**Configuration → Build and start** changes them later. Its button, *Save and build*, builds while the site runs; if the build fails, the running
version stays. When an app needs a newer Node.js than the server has, the dialog says so and has a button that installs one beside it. ATS's
`docs/app-types.md` describes all of it.

## Docker Compose apps

A repository with a Compose file deploys as one service: the website with its workers and its own database. The dialog finds the file and the part
that answers visitors, and shows the variables the file asks for as empty rows to fill in. When Docker Compose is missing on the server, the dialog
has a button that installs it. Only the website can be reached from outside.

The **Overview** lists the containers with their state, where the app's data is, and what ATS runs differently from the file. **Configuration → Build and
start** changes the part, its port and the name of the file. Backups hold all volumes and data folders; the app pauses for a few seconds while one is
made. Live copies work and are about a minute behind: see [live-copies.md](live-copies.md). Load balancing is refused, with the reason. ATS's
`docs/compose.md` has the rules.

## Jobs: workers and scheduled tasks

The **Jobs** tab of a service holds what it does besides answering visitors: workers, which always run beside it, and scheduled tasks, which run at
set times. Each has its state, its log and its buttons, and a task shows its next time and its last runs. The form takes a time zone and starts with
the one of your browser. Who may *deploy* a service can add, change and delete its jobs; who may *start and stop* it can also start, stop, run and
pause them. Jobs run only on the server that serves the site, and the tab says so on the others. ATS's `docs/background.md` has the rules.

## Test copies

The **Test copies** tab runs a branch or a pull request of a service at an address of its own, so that a change can be tried before it goes live.
Choose what to try, whether it gets a copy of the live data or starts empty, and when it deletes itself (7 days unless you say otherwise). The
form lists the variables it takes over from the live site. The ones that lead to a live database are left out or point at a database of the
copy's own. Untick the keys it should not have, or give test keys: with the live keys, an email it sends is a real email.

A copy follows its branch by itself. **Update now** does it at once, and a version that does not start leaves the earlier one running and says why.
Copies are not counted among the services, raise no alerts, run no jobs and are not backed up. Who may deploy the service may make and delete them.
ATS's `docs/test-copies.md` has the rules.

## Backups of one service

**Deploys & health → Scheduled backups** has one choice: the backup every night at midnight that every service starts with, or your own interval.
Turning on a health check does not touch either.

The **Backups** tab says when a backup of the service was last restored in a place of its own and what came back, and **Test** does it now for one
backup. The running service is not touched.

## Tunnels

Settings → This server → Tunnels lists every Cloudflare tunnel on the selected server: its account, whether it runs (and
Cloudflare's own status), the services and routes it serves. From there you add Cloudflare accounts (one API token each, with
Account → Cloudflare Tunnel → Edit plus Zone → Zone → Read and Zone → DNS → Edit), create tunnels, add one that already runs on the
server, rename, start, stop, restart, make one the default for new services, and delete. **Routes** under a tunnel opens the
same route panel and config editor as before, for that tunnel. A server with no tunnel shows a **Set up a tunnel** card instead,
and the deploy dialog asks for one first.

**Add account** also lists your other connected servers: tick the ones that should get the same account, and the browser sends the token to each of
them. A token that does not show its account asks for the account ID.

The deploy dialog's Address step and a service's Configuration tab have a **Cloudflare tunnel** field. Changing it moves the
service's route and DNS record to the other tunnel without restarting the app. While deploying, **New tunnel for this service…**
makes a tunnel in one of the server's accounts for it (deleted again if the deploy fails; other services can use it later).

**The server link.** The server's own address (and, on the server that runs the Monitor, the Monitor's own hostname) are marked on the
tunnel that carries them. **Use for the server link** on another tunnel moves them there, so app deploys never restart it. **Move
routes** moves any routes to another tunnel. Both add each route to the new tunnel first, point its DNS record there and remove it from
the old tunnel only once Cloudflare answers through the new one; a route ATS cannot repoint stays where it was. A **Move back** note
appears afterwards. Stopping, restarting or deleting a tunnel first lists what goes offline, and one that carries the server link needs a
ticked box. Start, stop, restart, delete and both moves run as jobs on the server, so they finish even when the change cuts the
connection to the Monitor.

**Other tunnels on this server** lists cloudflared units and config files found on the server but not in the list, each with **Add**
(one run with a token is managed in the Cloudflare dashboard and only shown). **Tunnels on your other servers** shows every other
connected server's tunnels, with **Manage** to switch to that server.

The Monitor only passes these requests to ATS (`tunnels.*`, `cloudflare.accounts.*`); tokens go to the server on stdin and are
kept there, never in the Monitor. A server whose ATS is older than this feature has no Tunnels list: the tab then shows its one
tunnel as before, and the tunnel field is hidden. Update ATS and the Monitor companion on each server (the Update button) to get it.
