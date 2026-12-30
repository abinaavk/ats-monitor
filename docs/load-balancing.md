# Load balancing: one site on several servers

Settings > Load balancing runs a site on two or more of the servers that have joined this Monitor. When the site stops working on
one of them, visitors go to the others within about ten seconds; that server takes visitors again once its copy is healthy.

It uses one Cloudflare tunnel per site, shared by its servers, which costs nothing. **It is a takeover, not an even split**: Cloudflare
sends each visitor to the nearest running copy. How a server checks its own copy and steps in and out is in the ATS repository,
`docs/load-balancing.md`; it goes on working while this Monitor is down.

## Before you start

- The Monitor runs in control mode ([global-only.md](global-only.md)) and its `control` service is running.
- Both servers have joined it, and run an ATS and adapter that know load balancing (Settings > Servers > Update).
- The server the site runs on now (the **main server**) has a Cloudflare account in its ATS that may change the site's DNS records.
- The site keeps nothing on its server. Files, SQLite databases and live connections in memory are not shared between copies.

## Set it up

1. Choose the server the site runs on now, then the site. The Monitor asks that server to read the site's code for anything it
   keeps there, and shows what it found and where. A site that stores data locally gets a red warning, and starts only after you
   confirm that each copy will have different data.
2. Choose the servers that get a copy, and start.

The control service then moves the site to its own tunnel, deploys each copy with the same settings, brings it to the main server's
exact commit, and lets visitors in once it is healthy. Start with one site that stores nothing.

## Afterwards

Each copy shows its health, version and whether it takes visitors, with the reason when it does not. You can take a server out and put
it back, add or remove servers, bring the copies up to date at once, try a failed step again, or stop.

- **Pushes** update the main server first. Once it is healthy on the new commit, the copies follow one at a time. A copy that fails
  keeps its old version, and the others are not tried until you press Try again or push again. A rollback on the main server is followed too.
- **Environment variables** are copied at set-up. A later difference is shown, and Update copies now brings it over.
- **Alerts** go where the Monitor's other alerts go: a copy that stops taking visitors, one that is back, and a server that does not answer.
- **Removing a server** deletes its copy (with a backup on that server when its database folder holds files) and gives the tunnel a new secret, so
  a file kept on the old server no longer works. A server that is gone for good can be forgotten; it is locked out the same way.
- **Stopping** leaves the site up on its main server alone.

The last server that serves a site cannot be taken out.

## The tunnel's secret

It goes from the main server to a joining server over the same signed channel as every other operation, held in memory by the control
service. It is never written to the registry, an alert, a log or the audit trail, and never sent to a browser:
`/api/manage/balance/*` answers only on a server's private adapter, to the Monitor. A copy gets that one tunnel's credentials and no Cloudflare
account, so it cannot change DNS or any other tunnel. A server that joins through its outbound connection receives it in its answer queue, which
is emptied as soon as it is delivered.

## Code

`balance.py` holds the plan (table `balance_groups` in the registry), the worker that carries it out and both APIs; `static/js/balance.js` is the
screen. `tests/test_balance.py` runs them against pretend servers, `tests/browser_balance.py` in a real browser.
