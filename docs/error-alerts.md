# Error alerts

ATS notices a site that does not answer. A site can also answer and still be broken: after an update every second page says "500", or the
sign-in works and the checkout does not. Cloudflare counts those answers, and the Monitor sends an alert about them.

## What you get

- **When pages start to fail:** "shop: pages are failing. 28 of 70 requests failed in the last 15 minutes (40%). Most on /checkout (500),
  /api/cart (502). It began 2 minutes after the last update."
- **When they work again:** one message, with how long it lasted.
- **Meanwhile:** a red line on the Overview, and a box in the **Visits** tab of the site.

The messages go where your other alerts go: the Monitor app, ntfy, Telegram or the webhook.

## When it counts as failing

Only answers of 500 and up count. A page that does not exist, or a sign-in that is needed, is no failure.

| | |
| --- | --- |
| A site with visitors | at least 5 errors in the last 15 minutes, in 3 different minutes, and at least 1 in 5 requests |
| A site with few visitors | at least 3 errors in the last hour, in 3 different minutes, and at least half of the requests |

Settings > Servers > Alerts has the switch **A site is up but its pages fail**, and how large the share must be: 1 in 20, 1 in 5 or half.

It stays silent for

- a restart or an update: its errors are over within a minute or two;
- a site or a server that is down: those have alerts of their own;
- a site you muted with ⋯ on the Overview.

Cloudflare's numbers are a minute or two old and the Monitor asks every two minutes, so an alert comes about five minutes after the trouble began.

## What it needs

The same as the visits: Cloudflare connected, and the permission **Zone > Analytics > Read** on the Monitor's token ([visits.md](visits.md)). If
Cloudflare gives no numbers for six hours, the Monitor says so once. A site whose domain is not at Cloudflare is not watched.

## What is asked and kept

Counts by minute and by status, for the last hour. Only while a site fails, the addresses of the three pages that fail most are asked for too. Anything
in them that looks like a key or an e-mail address is replaced by "…". They are in the alert, and the Monitor forgets them when the site works again.

`error_alerts.py`: `judge` (what counts as failing), `look` (a round). `GET` and `PUT /api/error-alerts`. Tests: `tests/test_error_alerts.py`, and
`tests/browser_error_alerts.py` for the pages.
