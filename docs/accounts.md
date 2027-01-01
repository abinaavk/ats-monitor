# People and what they may do

Settings → **People** (administrators only). Everyone signs in with an account of their own:

| | Can use |
| --- | --- |
| **Owner** | Everything. This is the account that was there before; it still signs in with the password alone, and cannot be limited, turned off or deleted. |
| **Administrator** | Everything, also People and the other settings. |
| **Limited** | Only what you choose. A new one starts with nothing. |

After an update the password you had is the owner's. Nothing changes for you until you add someone; then the sign-in page also asks for
a username, which the owner may leave empty.

## Giving access

Each line of a limited account says **where** (one server or every server; services or databases; one name or all of them) and **what**:

| Group | Allows |
| --- | --- |
| read | See it: status, settings, logs and history. Values of environment variables and secrets read `********`. |
| control | Start, stop, restart, back up |
| deploy | Update to new code, change its source, roll back |
| edit | Change settings and environment variables |
| create | Make new ones |
| delete | Delete, restore a backup over it, clear logs |
| secrets | See passwords, tokens and the values of environment variables |
| data | Look at the rows in its database, without changing them. Never for an API key or a connected app |

> **Deploy, edit and create mean running code.** A service is a program on that server, and ATS runs them all under the same Linux
> account. Someone who may deploy or edit one service can therefore write a program that reads the files of the others. Give those
> groups only to someone you would trust with the whole server; read and control are safe to give to anyone.

Always for administrators only, because each reaches everything on a server: the full web terminal (a root shell), Docker, AI sessions and
AI access, Cloudflare tunnels and DNS, host tools and settings, joining and removing servers, load balancing (someone who may control a
site can still take a copy out), picking a repository through the connected GitHub account, People, and turning the API on.

### A terminal

Off for every limited account. An administrator turns it on in the account's editor, one server at a time. It is not the administrators'
terminal: ATS on that server makes an ordinary Linux user for the account (`ats-shell-…`, no sudo, no login) and opens its shells in a
closed room that holds the server's programs, a folder of the account's own and nothing else. It cannot see the services, their
environment files, databases, other people's folders or ATS, and cannot reach the server's own ports or the local network; it can use
the internet. `docs/limited-terminal.md` in ATS says how, and what a server needs for it (systemd 247 or newer with cgroups v2, and an ATS that has it).

- Before each shell opens, the room is checked from the inside. A server that cannot make it says so and gives no terminal. There is no
  fallback to another shell.
- Taking it away, turning the account off or deleting it ends its open shells within a few seconds. The Linux user and its folder stay on the server.
- The log has the start, the end, how long it was open, the account and the server, never what was typed.
- API keys and connected apps never have it.

The first password is shown once and has to be replaced at the first sign-in. Every change to an account counts from its next request.
Turning an account off, deleting it or giving it a new password ends its sessions at once; turning it off or deleting it also ends its
API keys and connected apps.

## Locked out

On the server the Monitor runs on, in its folder, as the user it runs as (or root):

```sh
sudo python3 accounts_cli.py list
sudo python3 accounts_cli.py reset-password            # the owner; or: reset-password maya
sudo python3 accounts_cli.py disable maya              # sign them out everywhere, end their keys
sudo python3 accounts_cli.py api off                   # stop every API key and connected app
```

It uses the database in `ATS_SECURITY_DB`, or `--db PATH`. In Docker: `docker compose exec monitor python accounts_cli.py …`.

## The full log

Activity → **Full log** has two:

- **Through the Monitor**: everything people, API keys and connected apps did or were refused, on any server. Kept 365 days and at most
  100,000 entries unless you change it there.
- **ATS on this server**: everything ATS did there, whoever asked, also from the command line, on a push, on a schedule or by itself, with the
  steps of each operation. It needs an ATS that keeps it (`docs/log.md` in ATS) and a Monitor companion on that server that is as new.

Both say when, what, on what, who, the result, the error and how long it took, and can be searched, filtered, exported and cleaned up.
Request bodies, environment values, secrets, and what is typed in a terminal are never written. Limited accounts see their own actions
in the first and what happened to their services in the second. Cleaning up the Monitor's log needs your password and is itself logged.

## For whoever adds a feature

There is one check, `access.check()`, before every request of the website, the Android app, the API and the MCP server.
**An endpoint nobody declared is for administrators, in a browser or the app, only.** So a new feature is safe before you do anything;
to open it to others, say who may use it next to the endpoint:

```python
import access
access.declare('databases.create', access.database('create', body='name'))     # needs `create` on the database named in the body
access.declare('manage_api.service_logs', access.service('read'))               # … on the service named in the path
access.declare('reports.listing', access.SERVER, keep=only_theirs)              # anyone with something on the server; keep(who, server, data) filters the answer
```

Name the thing from exactly where the endpoint reads it, or the check and the endpoint could mean different ones. For anything less
usual, pass a function that returns `[(group, 'service' or 'database', name, server), …]`; see `access._policy()` for examples.

Every request that is not a read is in the log without doing anything. For a name nicer than the endpoint's, add a line to
`activity.RULES`. In ATS, everything that goes through its operations or its audit is logged by itself.

To offer it in the API and to Claude, add an `Op` to `operations.OPS`. It is sent through the same endpoint, so it can do no
more than the endpoint allows. Buttons follow `can` (the groups someone has on a service or database) and `static/css/accounts.css`
hides what they cannot use; that is only for looks.

`tests/accounts_suite.py` tries every route as an account with nothing. If it finds yours open, the declaration is wrong, not the test.
