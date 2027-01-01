# Outside check

The Monitor watches the servers. When the power or the internet goes where they all stand, the Monitor goes with them and no alert leaves
the house. The outside check is a small program (`outside_worker.js`) in **your own Cloudflare account**, on the free plan, that Cloudflare
starts every minute.

| | |
|---|---|
| Every minute | The Monitor writes "I am here" into a small D1 database in your account |
| After 5, 15 or 30 minutes of silence | The program tries up to three sites of every server, then sends one alert |
| None of them answers | "Everything is offline: the Monitor, home and pi" |
| Some do | "The Monitor is offline", with which servers still answer. Once the rest goes too, that is said as well |
| The Monitor is heard again | "The Monitor is back", with how long it was away |

Alerts go over the channels set under **Settings → Servers → Alerts** (ntfy, Telegram, webhook). A change there reaches the program within a
minute. A restart or update of the Monitor is shorter than five minutes and raises nothing.

## Turning it on

It needs an alert channel and the Cloudflare token the Monitor already has, with two more permissions:

1. At Cloudflare: **My Profile → API Tokens → the token of this Monitor → Edit**.
2. Add **Account > Workers Scripts > Edit** and **Account > D1 > Edit** (the second one is there already if the backup judge of live copies is on). Save. The token itself stays the same.
3. In the Monitor: **Settings → Servers → Outside check → Turn on**, then **Send a test**. Cloudflare takes up to 15 minutes before it
   starts a new program.

An account that never used Workers has to open **Workers & Pages** in the Cloudflare dashboard once.

## Good to know

- Nothing on the internet can call the program: it has no address. It holds your alert channels as a secret at Cloudflare. Its database
  holds the names of your servers and the site addresses it tries.
- A site behind a sign-in of Cloudflare Access does not show whether its server is there, so it is not used. A server with no other site is named
  as one that cannot be checked from outside.
- If the check itself stops working (the token was changed, Cloudflare did not start it), the Monitor sends an alert and the page says why.
- It uses one request a minute, one of the five timed programs the free plan allows, and a few rows of D1.
- **Turn off** deletes the program and its database from your account.
- Turned off on purpose, for example while moving house, the Monitor is silent too: turn the check off first, or expect one message.

`outside_check.py`, `/api/outside-check`. Tests: `tests/test_outside_check.py` runs the real program in Node against a pretend Cloudflare, and
`tests/browser_outside.py` the page.
