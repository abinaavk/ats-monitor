# API and MCP

Settings → **API and MCP**. It is off until an administrator turns it on; until then `/api/v1` and `/mcp` answer 404.

Both reach the same operations through the same check as the website ([People](accounts.md)). A key or connected app acts for the person
it belongs to, on what that person may use, and within its own narrower choice: which groups (**yes**, **ask me each time**, **no**),
which services or databases, and until when. If their access shrinks, so does the key's, at once.

Never available to a key or app, whoever owns it: the terminal, Docker, AI sessions, tunnels, servers, People, settings and the API's own
switches.

## Connect Claude or Codex

1. In Claude, open **Customize**, then **Connectors**, and press **Add custom connector**.
2. Paste `https://<your monitor>/mcp` and press **Add**.
3. Press **Connect**. The Monitor opens: sign in, choose what Claude may do, enter your password, and press **Connect**.

Claude Code: `claude mcp add --transport http ats-monitor https://<your monitor>/mcp`, then `/mcp` in it.

Codex: `codex mcp add ats-monitor --url https://<your monitor>/mcp`, then `codex mcp login ats-monitor`. It has the same rules and is told the same
about its account as Claude.

The Monitor has to be reachable from the internet over HTTPS: Claude's servers call it, not your browser. If Cloudflare Access, a
country rule or bot protection stands before it, let `/mcp`, `/oauth` and `/.well-known` through. If the Monitor's public address is not
the one it sees, set `MONITOR_PUBLIC_URL=https://monitor.example.com`.

What Claude reads from logs, repositories and databases may have been written by others. Tool answers say so, and tools that delete or
restore are separate and marked as destructive; keep those on **ask me each time**.

The server speaks MCP 2026-07-28 and the versions back to 2025-03-26, over Streamable HTTP with OAuth 2.1 (PKCE, client ID metadata
documents and dynamic registration). A program that takes a fixed token can use an API key as the bearer token instead.

## What AI never does

Settings → API and MCP → **What AI never does** is one list for every key, every connected app and the AI sessions on every server. It
starts with:

- opening a database, or changing, restoring, linking or deleting one (its name and state can still be read, and a backup made);
- seeing passwords, tokens or the values of environment variables;
- setting or changing them.

You can add putting new code on a service, making one and deleting one, or take anything off. It stands above everything else: the key's
own choices, an administrator's account and an approval do not open it. Those operations are not offered to an app, and are answered
with `403` and `"code": "never"` when asked for anyway. The Monitor cannot tell a program of yours from an AI by its key, so the list
holds for your own scripts too.

Saving sends the list to ATS on every connected server, which applies it to the AI sessions there. The page names a server that was not
reached or whose ATS is too old; save again once it is back.

An app is told when it connects, and by the operation `whoami` at any time, that it works through ATS, for which account and with which
role, which servers it reaches, what it may do, what needs approval, what is off and what is never done, and to say so instead of trying.

**That note guides; the check is what stops it.** Two things no list here can stop:

- An AI session started on a server has a shell there, as the AI sessions account. A command typed in that shell does not come through ATS.
  What that account can read on the server, the AI can read. `docs/ai-access.md` in ATS says how to narrow that account.
- Whoever may put code on a service can write code that reads that service's own settings. Keep *deploy* on **ask me each time**, or put it on the list.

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
| 403 | Not within what the key or its account may do, or (`never`) on the owner's list of what no AI does |
| 404 | No such operation for this key, or the API is off |
| 429 | Too many requests: 120 a minute for each key, 20 of them changes. `Retry-After` says how long. |

Every use is in Activity → Full log under the key's name. **Revoke** works at once and needs no password; `accounts_cli.py api off`
stops all of them from the command line.
