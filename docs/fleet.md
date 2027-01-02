# Fleet panel (Settings → Servers)

The Servers page is the control point for every Global. It needs ATS from the same release on the Local; an older ATS makes
individual features answer "Update ATS on this Local server" instead of failing.

| Piece | What it does |
| --- | --- |
| **Fleet overview** | CPU (with its temperature), memory, fullest disk, uptime and ATS version for every server, plus badges for programs of the server that failed (by name; Services counts only what ATS runs), disks that are not mounted, disk health (SMART) problems and other problems (hover for names), from the ATS daemon's one-minute checks. *Check now* probes immediately and saves nothing. On phones each server is a stacked card. |
| **Update** | Shown beside a server when an update is waiting, with what it brings: each server looks which version is published ([releases.md](releases.md)) and reports the one it would get (an older ATS, which does not report it, is compared with this Local). **Check for update** tries it anyway. On this Local it updates ATS and the Monitor's own git checkout, then restarts both. Fast-forward only, refused for a dirty checkout, checked before it is kept, rolled back on failure, then ATS restarts there. |
| **Go back** | Puts the version the server ran before back. A new version that does not stay up is put back by itself, and the row says so. |
| **Versions** | What this Monitor runs and what is out for it, the newest ATS, and what changed in each version. Read from GitHub at most once an hour. |
| **Rotate key** | New key created on the Global over the signed channel, verified, then saved here. The old key works for 10 more minutes. |
| **Pair with a one-time code** | Enter the Global's address and the code from `server pair-code`; no key is pasted. |
| **Webhook mappings** | For a repository the Monitor cannot reach: create (secret shown once with the address), Test (signed ping through the real checks; never deploys) and Delete. |
| **Alerts** (Settings → Alerts) | The Monitor app on a phone ([phone-alerts.md](phone-alerts.md)), ntfy, Telegram or webhook; thresholds for failed checks, disk, memory and CPU temperature; *What to tell me about*: failed systemd services (with an ignore list), a disk listed in `/etc/fstab` that is not mounted, a disk reporting SMART problems (bad sectors, failing, too hot) and deployment, service, health and backup problems found by each server's own collector. *Send test* per channel. Tokens are masked and never returned to the browser. |
| **Registry backup** (Settings → Backups) | Status of the daily backup, *Back up now* with an optional passphrase. **Copies on other servers** shows the last encrypted copy sent to each Global and *Send a copy now* (always encrypted; needs a passphrase unless the server has `ATS_REGISTRY_BACKUP_PASSPHRASE_FILE`). Backups are restored only with the CLI. |

Manage → Settings → Cloudflare → *Edit config file* lists earlier versions of the tunnel config under *Restore an earlier version*;
a restore is validated like an edit and the current file is backed up first.

## Muted issues

The Overview status card has Errors / Warnings / Muted tabs (only when there is more than one kind) and a chevron that folds it
to its headline. ⋯ on a row mutes it for 1 hour, 1 day, or until fixed. Mutes live in the Local's registry (ATS `ats_mutes`), so
every device sees them and the fleet watcher does not send their alerts; Settings → Alerts lists them with Unmute. A mute made at
warning level does not hide the same issue once it is an error. `tests/browser_issue_controls.py` covers it in Chromium.

## Audit trail

Settings → Devices → Security activity shows which device did what on which server: `service_*`, `package_installed`,
`tunnel_config_edited/restored`, `terminal_opened`, `server_updated`, `server_key_rotated`, `webhook_mapping_*`, `alerts_changed`,
`registry_backup_created`, `issue_muted`, `issue_unmuted`. Only the server and the name acted on are recorded; request bodies, keystrokes, terminal output and secrets
never are. Failed attempts say `failed (HTTP n)`.

## API (all Local-only; changes need the anti-CSRF token)

`GET /api/fleet`, `POST /api/fleet/refresh`, `POST /api/servers/<id>/update|rotate|mappings`, `POST /api/servers/pair-code`,
`DELETE /api/mappings/<owner>/<repo>`, `POST /api/mappings/<owner>/<repo>/test`, `GET|PUT /api/alerts`, `POST /api/alerts/test`,
`GET|POST|DELETE /api/mutes`, `POST /api/mutes/seen`, `GET|POST /api/registry-backup`, `POST /api/registry-backup/offsite`, `GET /api/manage/cloudflare/backups`, `POST /api/manage/cloudflare/restore`.

## Tests

`.github/workflows/tests.yml` runs the unit suite on every pull request against the ATS `main` branch (merge the matching ATS change first).
The Playwright layout test (`tests/browser_servers.py`) and the real-process terminal tests are run by hand; see their headers.
