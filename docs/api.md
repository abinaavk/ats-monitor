# API and MCP

Settings → **API and MCP**. It is off until an administrator turns it on; until then `/api/v1` and `/mcp` answer 404.

Both reach the same operations through the same check as the website ([People](accounts.md)). A key or connected app acts for the person
it belongs to, on what that person may use, and within its own narrower choice: which groups (**yes**, **ask me each time**, **no**),
which services or databases, and until when. If their access shrinks, so does the key's, at once.

Never available to a key or app, whoever owns it: the terminal, Docker, AI sessions, tunnels, servers, People, settings and the API's own
switches.

## Connect Claude

1. In Claude, open **Customize**, then **Connectors**, and press **Add custom connector**.
2. Paste `https://<your monitor>/mcp` and press **Add**.
3. Press **Connect**. The Monitor opens: sign in, choose what Claude may do, enter your password, and press **Connect**.

Claude Code: `claude mcp add --transport http ats-monitor https://<your monitor>/mcp`, then `/mcp` in it.

The Monitor has to be reachable from the internet over HTTPS: Claude's servers call it, not your browser. If Cloudflare Access, a
country rule or bot protection stands before it, let `/mcp`, `/oauth` and `/.well-known` through. If the Monitor's public address is not
the one it sees, set `MONITOR_PUBLIC_URL=https://monitor.example.com`.

What Claude reads from logs, repositories and databases may have been written by others. Tool answers say so, and tools that delete or
restore are separate and marked as destructive; keep those on **ask me each time**.

The server speaks MCP 2026-07-28 and the versions back to 2025-03-26, over Streamable HTTP with OAuth 2.1 (PKCE, client ID metadata
documents and dynamic registration). A program that takes a fixed token can use an API key as the bearer token instead.

## Use a key

**New key** shows it once; only a hash is kept. Send it in a header, never in the address:

```sh
curl -H "Authorization: Bearer $KEY" https://monitor.example.com/api/v1                     # what this key may do, with the fields of each
curl -H "Authorization: Bearer $KEY" --json '{"name": "shop"}' https://monitor.example.com/api/v1/services.restart
```

Add `"server": "name or id"` when the account has more than one. An answer is `{"ok": true, "data": …}` or
`{"ok": false, "error": "…", "code": "…"}`. Longer work answers with a `job_id`; follow it with `jobs.get`.

| Status | Means |
| --- | --- |
| 202 | Waiting for approval in the Monitor. Send exactly the same request again once it is approved (within 15 minutes, works once). |
| 401 | The key is unknown, expired, revoked, or its account is turned off |
| 403 | Not within what the key or its account may do |
| 404 | No such operation for this key, or the API is off |
| 429 | Too many requests: 120 a minute for each key, 20 of them changes. `Retry-After` says how long. |

Every use is in Activity → Full log under the key's name. **Revoke** works at once and needs no password; `accounts_cli.py api off`
stops all of them from the command line.
