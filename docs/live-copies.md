# Live copies of a site

Settings > Load balancing > Live copies. For a site that keeps data: a primary server runs it, and a secondary follows with its database, files and settings, ready to take its place. Taking its place happens when a person says so, or by itself. Load balancing itself
([load-balancing.md](load-balancing.md)) is for sites that keep nothing on their own server.

What is copied, how fast, what safe and fast mode mean and what can be lost is in ATS's `docs/live-copies.md`. The two servers do the copying between themselves and go on while this Monitor is away.

A Docker Compose app follows as a whole copy of one moment, about once a minute, its own databases included. The page shows from when the last one is and how long the app stood still for it. Changing places on purpose loses nothing; when the
primary fails, what was saved since the last copy is missing. The page says so before such an app may switch by itself.

## The Monitor's part (`copies.py`)

- **Introduces the two servers.** Each gets the other's certificate and private addresses. A server the other one cannot reach directly makes itself an address through a Cloudflare tunnel of its own.
- **Remembers who is primary**, with a number that only goes up. A server that was away asks (`copy.who`, over the signed address of `moves.py`) before it runs the site. A takeover is written down here before it happens.
- **Judges**, where "Switch by itself" is on (`copies_judge.py`): it lets the secondary take over once the primary's lease has run out and the copy was in step. How that never ends with two servers running the site is in ATS's `docs/two-servers.md`.
  With the backup on, the same record is kept in a small D1 database at Cloudflare, which the servers ask while this Monitor is gone. That needs the permission **Account > D1 > Edit** on this Monitor's Cloudflare token and on those of both servers.
- **Connects them again** when a server got another address, or when the two lost each other for two minutes although both answer here.
- **Watches.** It looks at both servers every 8 seconds, shows how far the copy is behind, and sends an alert when it is out of step for 3 minutes or the primary does not answer for 30 seconds.
- **Keeps its own things with the site:** after the servers changed places, the push address, backup plan and people's rights belong to the new primary.

Only administrators can use it, in control mode. Both servers need an ATS that knows `copy.*` operations.

## API

| Request | |
| --- | --- |
| `GET /api/copies` | Every live copy and the servers to choose from |
| `GET /api/copies/check?from=&to=&service=` | What would be copied and what stands in the way. Changes nothing |
| `POST /api/copies` `{service, from, to, mode, auto}` | Starts one; `mode` is `safe` or `fast`, `auto` lets the secondary take over by itself |
| `POST /api/copies/backup` `{on}` | The backup judge at Cloudflare, on or off |
| `POST /api/copies/<id>/action` `{action, ...}` | `switch`; `mode` `{mode}`; `auto` `{on}`; `stop` `{without: true}` when the secondary is away; `retry`; with `confirm`, the site's name: `takeover`, `alone` (run it although nobody could be asked), `aside` `{server}` (delete what an old primary set aside) |

## Tests

`tests/test_copies.py` and `tests/browser_copies.py` use pretend servers. `tests/copies_rehearsal.py` runs the real Monitor with two real ATS servers and PostgreSQL, also with their power and the Monitor cut.
