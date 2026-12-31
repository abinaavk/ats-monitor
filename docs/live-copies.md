# Live copies of a site

Settings > Load balancing > Live copies. For a site that keeps data: a primary server runs it, and a secondary follows with its database, files and settings, ready to take its place. Load balancing itself
([load-balancing.md](load-balancing.md)) is for sites that keep nothing on their own server.

What is copied, how fast, what safe and fast mode mean and what can be lost is in ATS's `docs/live-copies.md`. The two servers do the copying between themselves and go on while this Monitor is away.

## The Monitor's part (`copies.py`)

- **Introduces the two servers.** Each gets the other's certificate and private addresses. A server the other one cannot reach directly makes itself an address through a Cloudflare tunnel of its own.
- **Remembers who is primary**, with a number that only goes up. A server that was away asks (`copy.who`, over the signed address of `moves.py`) before it runs the site. A takeover is written down here before it happens.
- **Watches.** It looks at both servers every 8 seconds, shows how far the copy is behind, and sends an alert when it is out of step for 3 minutes or the primary does not answer for 30 seconds.
- **Keeps its own things with the site:** after the servers changed places, the push address, backup plan and people's rights belong to the new primary.

Only administrators can use it, in control mode. Both servers need an ATS that knows `copy.*` operations.

## API

| Request | |
| --- | --- |
| `GET /api/copies` | Every live copy and the servers to choose from |
| `GET /api/copies/check?from=&to=&service=` | What would be copied and what stands in the way. Changes nothing |
| `POST /api/copies` `{service, from, to, mode}` | Starts one; `mode` is `safe` or `fast` |
| `POST /api/copies/<id>/action` `{action, ...}` | `switch`; `mode` `{mode}`; `stop` `{without: true}` when the secondary is away; `retry`; with `confirm`, the site's name: `takeover`, `alone` (run it although nobody could be asked), `aside` `{server}` (delete what an old primary set aside) |

## Tests

`tests/test_copies.py` and `tests/browser_copies.py` use pretend servers. `tests/copies_rehearsal.py` runs the real Monitor with two real ATS servers and PostgreSQL.
