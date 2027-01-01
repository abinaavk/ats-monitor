# Global-only mode (control mode)

In global-only mode the Monitor is the one control plane. It owns the server registry, and every ATS, including one on the
Monitor's own machine, is a paired server. Nothing is called "Local" any more, and the Monitor needs no ATS checkout.

```
browser / app ──► Monitor (registry, rules, secrets) ◄── outbound HTTPS long-poll ── ATS on each server
```

## How a server connects

Each ATS keeps an HTTPS long-poll open to the Monitor it joined (`POST /agent/v1/poll`, held up to 25 seconds). The
Monitor hands its requests down that connection; the ATS answers on the next poll. A server therefore needs **no public
API route**: it only has to reach the Monitor over HTTPS, so a machine behind NAT works.

Security is the same as for the inbound channel it replaces:

- every request the Monitor sends is signed with that server's key (method, path, body hash, server ID, time, one-use
  nonce) and checked by ATS with the same code as an inbound request before anything runs;
- every poll is signed by the server with the same key, so the Monitor knows who is asking and trusts the replies it carries;
- the server sends the ID of the Monitor it joined with every poll; a different Monitor at that address is refused, and
  the Monitor refuses a server that joined someone else;
- certificate checks are never disabled, redirects are never followed.

Servers paired the old way (inbound `/v1/request` through their tunnel) keep working: the Monitor uses the outbound
connection when the server is connected (it polled in the last 75 seconds) and the inbound address otherwise.

## Setting up a Monitor in control mode

The simplest way is Docker: [docker.md](docker.md) covers a new Monitor and moving an existing one, step by step. By hand:

1. Give the Monitor a private registry and start it with it:

   ```ini
   # in the Monitor's systemd unit
   Environment="MONITOR_CONTROL_DB=/var/lib/ats-monitor/control.sqlite3"
   Environment="MONITOR_PUBLIC_URL=https://monitor.example.com"
   ```

   ```sh
   sudo -u <monitor user> MONITOR_CONTROL_DB=/var/lib/ats-monitor/control.sqlite3 python3 monitor_cli.py init --name "My Monitor"
   ```

2. Run the background work (fleet watcher, alerts, daily registry backups) as a second unit:

   ```ini
   ExecStart=/path/to/venv/bin/python /path/to/ats-monitor/monitor_cli.py control
   Environment="MONITOR_CONTROL_DB=/var/lib/ats-monitor/control.sqlite3"
   ```

3. Add servers: Settings → Servers → **Add a server with one command** makes a one-time code and shows the command, or
   `monitor_cli.py join-code`. On the server:

   ```sh
   sudo python3 app.py server join --monitor https://monitor.example.com --code ABCD-EFGH-JKLM
   sudo systemctl restart ats
   ```

The registry file holds every server's key. Keep it 0600 in a 0700 directory, outside the served tree, and back it up
privately.

## Moving from a primary Local

Nothing here runs by itself; each step is a command you choose to run.

1. Back up: `sudo python3 app.py server backup --encrypt` on the Local, and copy `/etc/ats` and the Monitor's `instance/`.
2. Copy the registry into the Monitor (the old file is only read):

   ```sh
   MONITOR_CONTROL_DB=/var/lib/ats-monitor/control.sqlite3 python3 monitor_cli.py init --name "Gaia Monitor"
   MONITOR_CONTROL_DB=/var/lib/ats-monitor/control.sqlite3 python3 monitor_cli.py migrate --from /etc/ats/cluster.sqlite3
   ```

   Paired Globals, push mappings, mutes and alert settings come across; existing Globals keep working over their inbound
   addresses straight away. The old Local is listed as waiting to join, with its own ID, so its mappings still point at it.
3. Restart the Monitor with `MONITOR_CONTROL_DB` set, and start the control unit.
4. Switch each existing Global to the outbound connection (optional, no code needed because the Monitor already has its key):
   `sudo python3 app.py server join --monitor https://monitor.example.com` and restart its ATS.
5. Join the old Local. Its ATS stops receiving pushes, so the Monitor takes over the port in the same go: stop ATS, run
   `sudo python3 app.py server convert-to-global`, start the Monitor with `MONITOR_HOOKS_BIND=127.0.0.1:9999`, join it with a code
   and start ATS. In Docker, `docker/move.py join` does all of this and goes back by itself if it fails.

To go back before step 5, remove `MONITOR_CONTROL_DB` from the Monitor's unit and restart it: the old Local registry was
never changed.

## Pushes

GitHub, Forgejo, Gitea and Gogs deliveries arrive at the Monitor itself, at `https://YOUR-MONITOR/webhook` (`push_api.py`). With
`MONITOR_HOOKS_BIND` it also listens on a second port, for webhooks made for an earlier receiver; only the webhook path answers
there. The Monitor:

1. refuses what is too large (2 MB), too often (120 a minute from one address) or not a delivery;
2. checks the Git host's signature (`X-Hub-Signature-256`, `X-Forgejo-Signature`, `X-Gitea-Signature` or `X-Gogs-Signature`)
   against the mapping's secret;
3. accepts only `ping` and pushes to the tracked branch, and drops duplicates by delivery ID and by content;
4. records the delivery before answering, and answers with the status the Git host should see (202, 200, 400, 401);
5. hands it to the mapped server from the control service (`monitor_cli.py control`), which follows the server's update job and
   records the result in `webhook_events` and in Activity → Full log.

Pushes that never arrive are found by `control/ats_catchup.py`: it asks each server for the newest commit on its branches
(`GET /api/manage/pushes/heads`, run there with `git ls-remote`) and writes a missing one down as a delivery. [docker.md](docker.md#pushes)
says what it leaves alone and how the webhooks on the repositories are set.

## Git hosts, Cloudflare and AI rules for every server

Settings → **Git & Cloudflare** holds connections the Monitor uses for all servers:

- **Forgejo and Gitea** (`git_hosts.py`, `/api/git/...`): add each host with a personal access token. Repositories can then be
  listed, and any address form is understood (`https://host/owner/name`, `git@host:owner/name.git`, `ssh://git@host:port/...`).
  `POST /api/git/webhook {repository, server_id, service, branch}` routes pushes on a repository to a service and adds the push
  webhook to the repository (GitHub through the existing GitHub connection, Forgejo/Gitea through their token), pointing at the
  Monitor, with the routing secret. Running it again keeps the secret and updates the hook instead of adding another.
  `POST /api/git/deploy-key` adds a read-only deploy key.
- **Cloudflare DNS** (`cloudflare_central.py`, `/api/cloudflare-dns/...`): one token on the Monitor lists zones and adds, changes
  and removes A, AAAA, CNAME and TXT records. `point_to_tunnel(hostname, tunnel_id)` makes a proxied CNAME to the tunnel and never
  replaces an A/AAAA record; `remove_tunnel_record` removes it only while it still points at that tunnel. The per-server token
  (Manage → Cloudflare) keeps working.

Tokens are stored in the Monitor's private security database, never returned by any endpoint, never logged and never sent to
servers. Requests go only to the host's own https address (or api.cloudflare.com) and redirects are not followed.

Settings → AI access → **Between servers** (`ai_rules_api.py`, `/agent/v1/ai`): every AI request from a joined server comes here
first. The default is that AI may act on its own server and on no other; each pair of servers and kind of action (see, create,
edit, deploy, start/stop, delete) can be allowed or turned off. The target server's own Allow / Ask / Off rules still apply.

## Backups for all servers

Settings → **Git, DNS & backups** → Backups for all servers (`central_backups.py`, `/api/central-backups`). A schedule covers one
service or `*` (every service on the server; services with a database on another host are skipped), runs every 1 to 720 hours and
keeps 1 to 100 copies. Two ways to upload:

- **By the server**: the server makes the backup and uploads it with its own rclone remote (ATS's Google Drive backup). The Monitor
  only starts it on time.
- **Through the Monitor**: the server makes the backup; the Monitor copies it off in 2 MiB parts over the signed channel
  (`/api/manage/backups/part`), checks its SHA-256, encrypts it, uploads it with the Monitor's own rclone remote to
  `<remote>/<server>/<service>/<file>`, and deletes copies beyond the number to keep. Servers need no rclone or storage keys.

Set up the Monitor's remote once: `sudo -u ats-monitor rclone config --config /var/lib/ats-monitor/rclone.conf`, then name it, for
example `gdrive:ats-backups`. The control service runs due schedules every minute; a failure goes to the alert channels.

### Encrypted uploads and recovery keys

Every upload of the Monitor is encrypted with the Monitor's own key and named `<file>.enc` (`backup_vault.py`). Uploads from before that are
not encrypted, stay where they are and can still be given back. Once a week the newest upload of each service is fetched, decrypted and
compared with what was uploaded; a failure goes to the alert channels.

**Recovery keys** on the same page shows the Monitor's key and the key of every server (they encrypt their own Google Drive copies), to keep
in a password manager. Without the key nobody can open an upload, so the page says which keys were never kept. After a disk died, add the
kept key to the new Monitor or the new server under "Add a key from before". By hand, without a Monitor:

```
openssl enc -d -aes-256-cbc -pbkdf2 -in FILE.zip.enc -out FILE.zip -pass file:key.txt
```

### The way back

**Uploaded backups** lists what is in the storage, also from servers that are gone. "Give it back" decrypts one on the Monitor and hands it to
a server over its signed connection. It appears in that server's own list of backups; nothing is restored until you press Restore there. A
service's backup needs a service of that name on the server. A database's becomes available under "Bring back a backup".

### Do the backups come back?

Each server restores its newest backups every day in a place of their own, opens the databases in them and reports what it found. ATS's
`docs/restore-tests.md` says what that covers. Daily, weekly or off is chosen per server.

Tests: `tests/test_central_backups.py`, `tests/browser_backups.py` (needs Playwright; not run by CI), and `tests/backups_rehearsal.py`, where a server dies
and its site comes back on another one (real Monitor, real ATS, real PostgreSQL).
