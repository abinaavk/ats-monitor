# ATS Monitor

Flask dashboard for ATS server monitoring, fleet management and remote terminals.

**Tech stack:** Python, Flask, Flask-SocketIO, gevent, SQLite and browser JavaScript; companion ATS CLI.

**Status:** TODO — owner to confirm active / finished / archived. See the existing verification notes for current implementation limits.


Server monitoring and service management dashboard.

## Run

Use a Python virtual environment, install `requirements.txt`, and run `gunicorn --config gunicorn.conf.py app:app` from this directory. It binds to `127.0.0.1:9998` by default. The matching ATS checkout/transport and private access settings are required; follow [multi-server setup](docs/multi-server.md) and [terminal deployment](docs/terminal-server.md). Do not run the privileged management dashboard against production during a trial setup.

For Terminal and Docker Shell support, use the single-worker WebSocket server
configuration in [the deployment guide](docs/terminal-server.md). Generic ATS
Python worker settings are not suitable for this Socket.IO application.

For the required ATS transport module and custom installation paths, see
[the multi-server setup guide](docs/multi-server.md#startup-dependency-and-non-sibling-installations).

## Settings and device security

Settings includes profile, appearance and registered-device controls. Standard sessions expire after 10 minutes; password-confirmed trusted devices authenticate persistently for up to 30 days, with individual and all-other-device revocation. See [deployment, migration and security behavior](docs/settings-devices.md) before upgrading: HTTPS and persistent private storage for `ATS_SECURITY_DB` are required, and existing sessions need one fresh login.

## Fleet panel

Overview, updates, key rotation, pairing codes, webhook mappings, alerts, registry backups and the audit trail: see [docs/fleet.md](docs/fleet.md).

### Updating an existing Global pairing

Update the companion ATS checkout first. Settings → Servers → **Update ID and
passkey** verifies a new private pairing file's details before replacing the
saved entry. Connection state is preserved; explicit webhook routes move
atomically when the ID changes. Old jobs retain their originating ID. A failed
verification changes nothing. An unconfirmed revocation blocks reconnect until
a fresh key is verified. Secrets are never returned by the API or stored in
browser storage. Global CLI option 12 now offers automatic API service and
existing Cloudflare config setup; see the ATS automatic-global-setup guide.

## AI Sessions

The **AI Sessions** tab lists the Claude Code and Codex sessions on the machine the Monitor itself runs on: the ones open now
(with their process) and the history, newest first. It reads `~/.claude/projects` and `~/.codex/sessions` of every login
(plus `CLAUDE_CONFIG_DIR` / `CODEX_HOME` of running processes), so run the Monitor as root to see every user's sessions.
`AI_SESSIONS_HOMES` (home folders separated by `:`) limits the search to those homes. The tab is read-only and always describes
this machine, whichever target server is selected. Opening a session shows its latest messages as text only, cut short, with
anything that looks like a key or password masked, and a command to resume it. See `ai_sessions.py`.

## Reuse

TODO: Confirm whether this project is intended for reuse and choose a project license. Existing dependency/font/vendor notices keep their own terms; they do not license this entire repository.

## Initial access and rotation

Set `ATS_ACCESS_PASSWORD` privately before the first startup. A missing or empty value stops a fresh installation; existing account hashes are preserved. The former shared default was also used in Hey Gaia, so rotate any account that still uses it through Settings and revoke other trusted devices/sessions. Changing a bootstrap environment variable alone does not rotate an existing stored password.
