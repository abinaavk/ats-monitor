# ATS Monitor

Flask dashboard for ATS server monitoring, fleet management and remote terminals.

**Tech stack:** Python, Flask, Flask-SocketIO, gevent, SQLite and browser JavaScript; companion ATS CLI.

**Status:** TODO — owner to confirm active / finished / archived. See the existing verification notes for current implementation limits.


Server monitoring and service management dashboard.

## Run

To run the Monitor on its own, as the controller of all your ATS servers, use Docker: [docs/docker.md](docs/docker.md). It also
explains how to move a Monitor that runs as a service, and back. The rest of this section is about a Monitor beside an ATS.

Use a Python virtual environment, install `requirements.txt`, and run `gunicorn --config gunicorn.conf.py app:app` from this directory. It binds to `127.0.0.1:9998` by default. The matching ATS checkout/transport and private access settings are required; follow [multi-server setup](docs/multi-server.md) and [terminal deployment](docs/terminal-server.md). Do not run the privileged management dashboard against production during a trial setup.

For Terminal and Docker Shell support, use the single-worker WebSocket server
configuration in [the deployment guide](docs/terminal-server.md). Generic ATS
Python worker settings are not suitable for this Socket.IO application.

For the required ATS transport module and custom installation paths, see
[the multi-server setup guide](docs/multi-server.md#startup-dependency-and-non-sibling-installations).

## Settings and device security

Settings includes profile, appearance and registered-device controls. Standard sessions expire after 10 minutes; password-confirmed trusted devices authenticate persistently for up to 30 days, with individual and all-other-device revocation. See [deployment, migration and security behavior](docs/settings-devices.md) before upgrading: HTTPS and persistent private storage for `ATS_SECURITY_DB` are required, and existing sessions need one fresh login.

## People, API and MCP

Several people can sign in, each with access to the servers, services and databases an administrator chooses: see [docs/accounts.md](docs/accounts.md).
Claude and your own programs can use the Monitor within the same limits, over MCP or an HTTP API: see [docs/api.md](docs/api.md).
Everything anyone does is in Activity → Full log.

## Pushes

The Monitor receives pushes from GitHub, Forgejo and Gitea, adds the webhooks to your repositories, hands each push to the server
that runs the site, and finds the ones that never arrived: see [docs/docker.md](docs/docker.md#pushes). No other service is needed.

## Fleet panel

Which page holds what: [docs/where-things-are.md](docs/where-things-are.md).

What is started in the Monitor finishes on the server, also when the connection is lost: see [docs/jobs.md](docs/jobs.md).

Overview, updates, key rotation, pairing codes, webhook mappings, alerts, registry backups and the audit trail: see [docs/fleet.md](docs/fleet.md).
An alert also when the Monitor and every server lose power or internet together: see [docs/outside-check.md](docs/outside-check.md).
Visits and errors of every site over time, without anything in front of the sites: see [docs/visits.md](docs/visits.md). An alert when a site is up but its pages fail: see [docs/error-alerts.md](docs/error-alerts.md).

Running one site on several servers, with a takeover when a copy fails: see [docs/load-balancing.md](docs/load-balancing.md). Moving a site to another server with its data, and back: [docs/moving-a-site.md](docs/moving-a-site.md). A live copy on a second server, database included: [docs/live-copies.md](docs/live-copies.md).

### Updating an existing Global pairing

Update the companion ATS checkout first. Settings → Servers → **Update ID and
passkey** verifies a new private pairing file's details before replacing the
saved entry. Connection state is preserved; explicit webhook routes move
atomically when the ID changes. Old jobs retain their originating ID. A failed
verification changes nothing. An unconfirmed revocation blocks reconnect until
a fresh key is verified. Secrets are never returned by the API or stored in
browser storage. Global CLI option 12 now offers automatic API service and
existing Cloudflare config setup; see the ATS automatic-global-setup guide.

## Databases

The databases ATS makes on the target server (create, link to a service, secrets, outside access, backups, restore, delete), and
where each service keeps its data. See [docs/databases.md](docs/databases.md).

## AI Sessions

The **AI Sessions** tab shows Claude Code, Codex and Antigravity CLI (`agy`) sessions on the server picked in **Target
server** at the top (the same switcher every other page uses): the ones open now, token use (today, the last 7 or 30 days or
the year, as a chart split by tool where you tap or point at a bar to see that day or month, with the change from the period
before, the busiest day, use by tool and the sessions that used the most), and the history, newest first.
Each server's ATS reads its own session files (`ats_ai_sessions.py` in ATS) and sends only summaries and text messages: tool
calls, tool output and thinking stay on the server, and anything that looks like a key or password is masked. The Local server
is read directly; Globals answer over the signed ATS channel. A server whose ATS is too old is named and skipped, and the rest
still show. Opening a session shows its messages newest first, text only, and the command to resume it.

**New session** starts Claude Code, Codex or Antigravity on the target server in a chosen folder (or continues an ended
session). When the server cannot start one, the dialog says why and what to do. That server's ATS runs it in its own tmux
server, as the AI user (`ai_user:` in `/etc/ats/config.yml`, else `ATS_TERMINAL_USER`, else the ATS service user; never root
unless `ai_allow_root: true`), in its own systemd scope. A program that quits right after starting (often: not signed in
for that login) fails the start with its own last lines on screen. It does not use the Monitor's resources, and it keeps
running when the Monitor restarts or the browser closes. Opening it attaches the Monitor's terminal (xterm.js) to the tmux
session; closing the view only detaches. It ends only with **End session** in the Monitor, or when the program exits.
Each server needs `tmux` and the tool installed and signed in for the AI user (see "AI sessions" in ATS's
`docs/multi-server.md`). Set the AI options in `/etc/ats/config.yml`, not only in a service unit: the Monitor reaches the Local
ATS through `sudo`, which drops the environment.

Protection: every route needs the Monitor sign-in; starting and ending need the Monitor's own request header and the same
origin; Globals are reached only over the signed ATS channel; starts and ends are written to the audit log; ATS accepts only a
known tool, an existing folder and a session id, and builds the command itself. `AI_SESSIONS_HOMES` (home folders separated
by `:`) limits which homes are read on the Local server. See `ai_sessions.py`.

## License

[MIT](LICENSE). Bundled files in `static/vendor/` keep their own licenses.

## Initial access and rotation

Set `ATS_ACCESS_PASSWORD` privately before the first startup. A missing or empty value stops a fresh installation; existing account hashes are preserved. The former shared default was also used in Hey Gaia, so rotate any account that still uses it through Settings and revoke other trusted devices/sessions. Changing a bootstrap environment variable alone does not rotate an existing stored password.
