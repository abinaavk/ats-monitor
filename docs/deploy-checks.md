# A push waits for its checks

A push goes live when its checks at GitHub have passed (`deploy_checks.py`). The server then gets exactly the commit that was checked, also
when newer ones were pushed in the meantime: those wait for their own checks.

| At GitHub | What happens |
|---|---|
| The checks pass | It goes live. The Monitor looks every 15 seconds |
| The repository has no checks for pushes, or the message says `[skip ci]` | It goes live after 20 seconds |
| A check fails | It is **held**: the site keeps the version before, and you get an alert |
| GitHub does not run them (no minutes left, a payment that failed, Actions turned off) or never starts them (10 minutes) or does not finish (an hour) | Held as well, with the reason |
| A failed check is run again and passes | It goes live by itself. Held pushes are looked at every five minutes for a day |
| A newer push goes live | The held one before it is done |

A held push is on the Overview, on the service's page and in **Settings → Git, DNS & backups → Pushes**, with a link to the check and
**Deploy anyway**. So nothing waits unseen, and a repository GitHub runs nothing for can still go live with one press.

**When a push arrives**, on the same card, is the rule for every repository, and each one can differ:

- **Wait until the checks pass** (from the start).
- **Wait, but go live when GitHub cannot run them:** a failed check still holds it. For private repositories whose free minutes run out.
- **Go live at once:** as before.

**Pull & restart** on a service never waits: you pressed it.

## What it needs

- **Private repositories:** GitHub connected in Settings → Git, DNS & backups, with an account that can see them. A push of a repository the
  Monitor cannot see goes live without waiting, as before, and its entry says so.
- **Public repositories** work without a sign-in, but GitHub then allows 60 questions an hour, so the Monitor looks every two minutes.
- **ATS on the server** that knows `exact`. An older one gets the newest commit of the branch instead of the checked one.
- Forgejo and Gitea are not asked: their pushes go live as before.

Whether checks are to be expected is read from the workflow files of that commit: which of them run on a push to this branch. One that
runs only when certain files changed is waited for two minutes, then the push goes live.

Tests: `tests/test_deploy_checks.py`, `tests/browser_checks.py`, and `tests/checks_rehearsal.py` (the real Monitor, a real ATS and real git).
