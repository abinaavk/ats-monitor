# Moving a site to another server

Settings > Move a site. Choose the server a site runs on, the site, and the server it should go to. The page asks both servers first and says what has to be fixed, what goes
along (sites that share a database move together) and what does not. Needs control mode, two servers that have joined this Monitor, and an ATS on both that knows `move.*` operations.

What happens on the servers, and what happens when one of them fails half way, is in ATS's `docs/moving.md`. In short: everything is copied while the site runs, then it is away for a short
time while the last changes are copied and the new copy is checked. The old copy stays switched off as a way back until you delete it.

## The Monitor's part (`moves.py`)

- **Starts and follows it.** The new server does the work as one job, which goes on without the Monitor. The control service looks how it goes every few seconds, and starts it again with the same id when it was cut
  off by a restart or a lost connection, up to five times. A real problem (the site does not work on the new server) waits for you: Try again or Cancel.
- **Passes questions on.** `POST /agent/v1/move`, signed like every request of a server: only from the new server of a move the Monitor started, only to its old server, only the questions a move has. Answers hold
  settings and data, so they are not stored or logged, and `/api/manage/move/*` is refused to browsers and API keys.
- **Takes along what it keeps for the site** once it runs on the new server: where pushes go, its backup plan, and what people may do with it and its databases.
- **Deletes the old copy** when you type the site's name, then has the new server change the tunnel's key.

Only administrators can move sites. Every step is in the Monitor's log and in the log of each server.

## API

| Request | |
| --- | --- |
| `GET /api/moves` | Moves that are going on or can still be undone, and the servers to choose from |
| `GET /api/moves/check?from=&to=&service=` | What would move and what stands in the way. Changes nothing |
| `POST /api/moves` `{service, from, to}` | Starts one |
| `POST /api/moves/<id>/action` `{action, confirm}` | `retry`, `cancel`, `back`, `delete` (confirm: the site's name), `force` (the old server is gone for good; confirm too) |

## Tests

`tests/test_moves.py` and `tests/browser_moves.py` use pretend servers. `tests/move_rehearsal.py` runs the real Monitor with two real ATS servers, PostgreSQL and a visitor who writes all the time.
