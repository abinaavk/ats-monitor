# Server settings and connection state

Install the companion ATS version that includes `Store.update_server` before this Monitor update. Monitor and ATS must use the same primary `ATS_CLUSTER_DB` and the intended ATS checkout via `ATS_MODULE_DIR`.

Settings → Servers shows the saved connection setting separately from a live signed health check. Enabled means the Local registry permits requests; Reachable means the Global answered a health request. Neither proves that every management operation or external tunnel service is healthy.

Global cards support name and HTTPS API origin editing on phones and desktops. Save and verify checks the candidate endpoint with the existing credential before committing either field; failures preserve existing settings. Editing a disconnected server preserves its disconnected state. Revoked servers require pairing again. Local identity remains configured on Local using ATS CLI option 12.

Connection actions use the authenticated Local registry, including when Global is unavailable. Disconnect needs no Global request. Reconnect and revoke need Global connectivity. Errors distinguish those actions. Switching the selected server after a change reloads the document to discard stale target state. Selected service configuration, deployment, backup and runtime options remain under Manage.

Before production rollout, verify health, selected Global service reads and a safe test service setting write end to end. Never use health alone as proof that the Global Monitor adapter is configured. See ATS `docs/persistent-startup.md` for listener startup and the required adapter environment.

## Pasting a pairing file

Both **Pair a Global server** and **Update ID and passkey** accept the whole private pairing file
(`files/pairing.json` on the Global). Paste its contents into the box at the top of the form: the
name, address, ID and passkey fields fill in and the box empties immediately, so the key is not left
on the page. Review the fields, then submit. Nothing is saved until the new credentials verify.

To replace credentials from the Local CLI instead, run
`server replace-credentials --pairing-file FILE`; the saved server is matched by the file's ID,
then address, then name (or pass `--server-id`).

## The Servers page

Settings → Servers shows one card per server with a status badge (Online, Unreachable, Needs attention,
Disconnected, Access revoked, Revocation unconfirmed), the address, a copyable server ID, whether the
Monitor adapter is ready, the last live check and its latency, and the explicit GitHub webhook mappings
for that server (repository → service @ branch; the webhook secret is never shown). The summary line counts
how many Globals are online.

Each card offers the actions that make sense for its state: **Manage this server** (switch the dashboard to it),
**Test connection** (signed health, adapter readiness and a real service read, each step with its timing and
the reason it failed), **Disconnect**, **Reconnect**, **Pair again** for a revoked server, and expandable
**Edit name and address**, **Update ID and passkey** and a **Danger zone** for revocation. **Add a Global server**
walks through the two commands to run on the Global and accepts the pasted pairing file. A troubleshooting table
explains every message. `GET /api/servers/<id>/test` backs the connection test (read-only, login required).

The Servers page also carries an **Automatic setup on a Global server** guide: what `server setup --apply` does for you (service file,
Cloudflare route, restart, verification, rollback) and what you provide first (a config-file-managed tunnel, its DNS record, an HTTPS API
address, Flask), with copy buttons for the `configure`, `setup --apply --install-monitor` and `doctor` commands. Monitor itself never runs
commands on a Global.

## Webhooks and the central receiver

GitHub deliveries go to the Local's receiver, which accepts a push only for an explicit mapping (repository → server, service, branch)
and forwards it over signed HTTPS to the mapped Global (or updates a Local service directly). Mappings are listed per server on
Settings → Servers (never with their secrets). In Manage → a service → Webhook, **Central receiver** shows whether that service is mapped;
if not, the page shows the command to run on the Local (`server map --from-service NAME`), which reuses the service's existing secret so a GitHub
webhook that already uses the payload URL and secret needs no change. For a Global service use `server map … --generate-secret`.


### Busy Settings pages

Server cards follow their own content height. Each populated webhook list starts
collapsed with its mapping count; expand it to use Test or Delete. Long lists
scroll within the card and can be reached and scrolled from the keyboard.
Alert channels share a responsive grid, followed by the thresholds and event
choices. Checkbox labels provide 44px touch targets while the checkbox itself
keeps its normal size. Backup fields align with their buttons.

`tests/browser_dense_settings.py` adds a three-server fixture with 24 Local
webhooks. It checks nine viewport widths across all four themes, normal checkbox
sizes, label targets, keyboard expansion/scrolling, and independent card heights.
Use the same environment as `tests/browser_settings.py`; set `DENSE_CAPTURE_DIR`
to save previews. Optional `DENSE_BASELINE_ASSETS` points to a prior `static/`
snapshot to record a before comparison without applying the new assertions.

## The Git and webhook tab and webhook mappings

- **A service on this (Local) server:** the tab shows the payload URL, the secret (Reveal / Copy / Rotate), whether the service is mapped, and the recent deliveries.
  Rotating changes the mapping's secret with the service's, so the new secret is the one to give GitHub. If the mapping was made with its own secret
  (Settings → Servers → *Add a webhook mapping*) the tab says so instead of showing a secret that deliveries are not checked against; Rotate puts both in step.
- **A service on a Global:** GitHub's deliveries are received by the Local, so that tab has no URL or secret of its own. It shows the Local's payload URL
  and whether a mapping exists for the service, and points to Settings → Servers (*Add a webhook mapping* on that server's card). The secret is shown once, when the mapping is created.
- **Settings → Servers → Add a webhook mapping** works on the Local card too. *Test* sends a signed ping through the receiver's real checks, confirms the public address answers and the service exists, and never deploys.
- Deliveries that need no action (another branch, an unused event) are answered `200` and are not listed as failures; the receiver records `skipped` when auto-update is off and `interrupted` for a delivery cut short by a restart.


## Choosing a repository from GitHub

The deploy dialog's **Choose from GitHub** button lists your repositories (public and private, with search) and fills in the repository
URL, the default branch (other branches are offered as suggestions) and, if empty, the service name.

**One-time setup.** The Monitor signs in with a GitHub OAuth App that you own, using GitHub's *device flow* (no callback URL, no client
secret, nothing exposed to the internet):

1. github.com/settings/developers > **New OAuth App**. Any name; the homepage and callback URL can be the Monitor's address.
2. Tick **Enable Device Flow**, register the app, copy its **Client ID**.
3. Click *Choose from GitHub*, paste the Client ID, then enter the code it shows at github.com/login/device.

**What you are granting.** GitHub has one scope that can read private repositories, `repo`, and it also allows changes to them. The
token is kept in the Monitor's private security database and is never sent to the browser: the page only learns that you are connected,
your login and repository names. *Disconnect* deletes it here; to revoke it at GitHub remove the app at
github.com/settings/applications.

**Private repositories are cloned through the GitHub CLI, not with this token.** On each server, log the service user in to
GitHub once (choose HTTPS when asked):

    sudo -u <service user> -H gh auth login

ATS then gives git `gh` as its credential helper for github.com only, so repository URLs stay plain
(`https://github.com/owner/name.git`): no token in ATS's database, the clone's `.git/config`, process arguments or logs.
`ats server doctor` shows whether `gh` is logged in. If it is not, a private clone or pull stops with the exact command to run.

Picking a repository sends only `owner/name` to the Monitor. The Monitor checks that the connected account can see exactly that
repository and sends ATS the plain URL (for a Global server it does this before forwarding). The Monitor's token never leaves it.

Services deployed earlier with a token in their URL switch over by themselves: on their next update, once `gh` can read the
repository, ATS removes the token from the database and `.git/config`. If `gh` is not ready the token URL keeps working.

Note that the service user's `gh` login is readable by the applications that run as that user, as a token in the URL was before.
Use a GitHub account (or a fine-grained token given to `gh auth login --with-token`) that can read only what that server deploys.

The picker is available when adding a service; changing an existing service's repository is still done by editing the URL.

## Cloudflare DNS records

Settings > Cloudflare > **DNS records** turns on automatic DNS for the selected server. Add a Cloudflare API token (Zone > Zone > Read
and Zone > DNS > Edit for your domains' zones) and that server's ATS creates a service's proxied CNAME to its tunnel when you deploy
it and deletes the record when you delete the service. The token is kept on that ATS server only, in its private config file; the
Monitor never receives it back, and each server (Local or Global) has its own.

- **Check DNS** lists every service as ok, missing, not proxied, conflict or not managed, and changes nothing.
- **Sync routes** also recreates missing records. A record it would have to overwrite is reported, never changed.
- Removing the token stops the automation; existing records stay in Cloudflare.

Details and safety rules: the ATS repository's `docs/cloudflare-dns.md`.
