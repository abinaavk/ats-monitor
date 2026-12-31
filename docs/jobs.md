# Jobs: what you start in the Monitor finishes on the server

Every change asked for in the Monitor (a deploy, a restart, a setting, a backup, a Docker action, an ATS update) is a **job** of the
server it is for. ATS there writes it down, runs it in a process of its own and keeps its steps, log and result. A lost connection,
a closed browser, a restarted Monitor or a restarted ATS does not stop it. Reading is not a job: every GET, and the few POSTs that only look something up (`LOOKS` in `outbox.py`). They can come
every few seconds, and their answers may hold what must not be written to disk.

## One id from the browser to the server

A job has one id of 16 hex characters. Whoever asks first makes it, and it stays the same all the way:

| From | To | Carries it as |
| --- | --- | --- |
| browser, or a program with an API key | Monitor | header `X-ATS-Job` (made by the Monitor when missing) |
| Monitor | ATS | `"job"` and `"until"` in the signed request |
| ATS | the job's folder | its name |

**The same id never runs twice.** A server that has the job already answers with what it knows of it. So whoever got no answer asks
again with the same id, and may send the whole request again.

`until` is when the Monitor stops sending the job (24 hours after it was asked for; one hour for start, stop and restart). ATS
refuses a job after that time and remembers its jobs for longer (3 days), so an old request cannot start one again.

## States

| State | Where it is | Ends as |
| --- | --- | --- |
| `waiting` | in the Monitor: the server is not connected | sent when it is; `expired` after `until`; `cancelled` |
| `confirm` | in the Monitor: it waited more than 10 minutes and would delete or overwrite something. Someone has to say yes again | `waiting` after the yes; `cancelled`; `expired` |
| `queued` | on the server: another job for the same thing runs first | `running`; `cancelled` |
| `running` | on the server | `done`, `failed` |
| `failed` with code `interrupted` | the machine went off, or the process was killed. The error says which steps were finished, or that it had not started | |

A job that runs on a server the Monitor cannot reach is still `running`, with `"connected": false`. It is not failed: nobody knows
yet. The Monitor asks for the result when the server is back.

A change asked for while an earlier one for that server still waits goes behind it, so that an older setting never replaces a newer one.
Jobs for the same thing take turns, in the order they arrived: one service, one container or image, `system:cloudflare`, `system:databases`,
`system:ats`. Asking for the same operation on the same thing while it runs is refused with `busy` and the id of the running one.

## Starting and reading one

**In the Monitor's own code** (control/ workers, balance.py, central_backups.py …), from `outbox.py`:

```python
import outbox
job = outbox.new_id()                                   # write it into your own plan first, then nothing is lost if you stop here
reply = outbox.run(store, server, 'POST', '/api/manage/backups', {'name': 'shop'}, job=job, timeout=60)
```

`run` sends it and gives back `{'status', 'body'}` as `cluster_support.remote` does. When the answer is lost it asks the server for the job until
`timeout`, and sends again only if the server never got it. After `timeout` it raises `outbox.Unfinished` (a `ValueError`): the job may
still be running, so ask later with `outbox.look(server, job)`, which answers `{'state', 'result', 'steps', ...}` or `None` if the server has no such job.
Call `run` again with the same id as often as you like.

**From the page or the API**: send the change as always.

- Finished within the time of a request: the same answer as ever.
- Otherwise `202` with `{"ok": true, "data": {"job_id", "op", "name", "status"}}`. Follow it with `GET /api/manage/jobs/<id>?since=<n>`.
- No answer at all: `GET /api/manage/jobs/<id>`. `404` means that it never arrived.
- `DELETE /api/manage/jobs/<id>` takes back one that has not started. `POST /api/manage/jobs/<id>/confirm` is the yes for `confirm`.

**On a server's side** (the files that ATS carries in `companion/`): a route that starts work calls
`manage_api.start_job(op, name, args, lock=None)` and answers `_job_accepted(...)`, or, when it is normally done in a moment,
`manage_api._sync(op, args)`, which waits for it. Both take the id by themselves. A new operation needs nothing else, as long as **every change
goes through one of them**. An operation of ATS itself (`ats_api.run`) should be safe to be killed at any point, and name its steps with `runtime.step`.

## Who may, when it finally runs

A waiting job is not trusted because it was allowed once. When its server is back, the Monitor makes the same request again as the
same account, key or app, through the same check (`access.check`): the account's permissions and what no AI may do count as they are
**now**. An approval that was given for it stays valid. If it is not allowed any more, the job fails and says so.

What a job may contain (environment values, tokens) is kept in the Monitor's registry, which also holds the servers' keys, only until the
server has it. A server never keeps a job's arguments on disk. A secret that ATS shows once (a new database) is not kept in the result: if that
answer is lost, make a new secret.

## Older servers

A server whose ATS does not know jobs yet (its agent does not say `"jobs": true`) gets requests as before: a job for it can wait in the Monitor, but once
sent it is not sent again. The same holds while the server uses a separate, older copy of the Monitor's files (`ATS_MONITOR_ADAPTER`).
