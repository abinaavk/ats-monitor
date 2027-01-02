# Where things are

The menus go from what is opened most to what is set up once, in two groups: **Main** and **Manage**. Nobody counts what you open: the order is a judgment about running
some thirty small sites on a few servers at home.

## The pages

| | On a computer | On a phone |
| --- | --- | --- |
| Overview, Services, AI Sessions, Terminal | **Main** | the bar at the bottom |
| Activity | **Main** | **More** |
| Databases, Docker | **Manage** | **More** |
| Settings | **Manage** | **More**, and the wheel at the top |
| The server you are managing | under the name, above the menu | the row at the top |

A phone shows five buttons at most, so that each is wide enough for a thumb. An account that has five pages or fewer has them all there, and
no **More**.

**Find anything** (the box above the menu, **/** or Ctrl+K on a computer, **More** on a phone) finds every page, setting, service and the
things inside Settings that have no line of their own, such as the recovery keys. It also starts the common things: deploy a service, a new AI
session, a new database, an app from the store, add a server. It holds only what the account may open.

## On a page

Each figure stands in one place, and a page starts with what is used most.

| Page | From top to bottom |
| --- | --- |
| Overview | what is wrong (with Internet, DNS and the tunnel), the host's four tiles with every disk, the other servers, the services, visits, all health checks |
| Services | search, filters and **Deploy service** in one row, the filters by status, the list |
| Activity | the logs as tabs, one row to narrow them, the entries |
| Terminal | one row of buttons, the shell |

On a phone, what is used less folds: **Filters** holds the filters and the order (and says how many are set), **More** beside tabs holds the
other tabs, and **⋯** in the terminal holds text size, Clear, Reconnect and the like.

## Settings

| Group | What is in it |
| --- | --- |
| **Your servers** | Servers, This server (with its Linux updates), Alerts, Backups, Git & DNS, Moves and copies |
| **People and devices** | Access, Your account, This device |

Three of them have a bar at the top that switches between parts that belong together:

| Page | Its parts |
| --- | --- |
| Moves and copies | Move a site, Load balancing, Live copies |
| Access | People, AI access, API and MCP |
| Your account | Profile and password, Devices and security |

Every setting and every button stands in one place. What only control mode can do says so once, at the top of its page, with the steps to turn it on.

## A service

| Group | Sections |
| --- | --- |
| **Status** | Overview, Logs, Visits |
| **Set up** | Configuration, Git & Webhook, Sign-in, Jobs |
| **Versions** | Deploys & health, Backups, Test copies |

A computer shows them on the left of the service. A phone shows Overview, Logs and Configuration, and the rest behind **More**. Restart, Stop and
Pull & restart are beside the service's name; **More** there has Change source and Delete.

The **App store** is beside Deploy service on the Services page.

## What moved

| What | Before | Now |
| --- | --- | --- |
| Alerts, muted issues | Settings > Servers | Settings > **Alerts** |
| Outside check | Settings > Servers | Settings > **Alerts** |
| AI session alerts | Settings > App | Settings > **Alerts** |
| Backup schedules, backup tests, uploaded backups, recovery keys | Settings > Git, DNS & backups | Settings > **Backups** |
| Registry backup | Settings > Servers | Settings > **Backups** |
| Pushes, Git hosts, Cloudflare token and DNS records | Settings > Git, DNS & backups | Settings > **Git & DNS** |

| Security | Settings > Security | Settings > Your account > **Devices and security** |
| Theme, install as an app | Settings > Appearance, Settings > App | Settings > **This device** |
| AI access, API and MCP, People | a page each | the parts of Settings > **Access** |
| Live copies | Settings > Load balancing | Settings > Moves and copies > **Live copies** |

Saved links such as `#settings/integrations`, `#settings/security` and `#settings/app` open the page that has it now.

## In the Android app

The app has no bar of its own under the Monitor's: its two screens, **App settings** and **Servers**, are in **More**, under "This app". With a
Monitor that is older than this, or while no page loads, the app shows its own bar as before.

## For whoever adds a feature

A page goes into `.nav-links` and `.tabbar` in the place its use calls for; `static/js/layout.js` moves what does not fit into **More**. A
section of Settings needs a button with `data-settings` and `data-keywords` in `#stNavList`, or in `#stBar` with the page it is `data-of`, and a panel `st-<name>`. A card inside a section gets a line in
`INSIDE` in `layout.js`. A tab of a service goes into `TAB_GROUPS` in `manage.js`. What is
used less goes into a `.fold` with a `data-folds` button; tabs that stay in sight on a phone carry `data-main`. What is for administrators carries `data-admin`, and then
it is in neither the menus nor the list of anyone else. `tests/browser_layout.py` opens everything from the menus and from the list.

**The page is never older than the last change.** `static/js/fresh.js` sees every request that changes something, waits for its job when it
has one, and then sends `ats-changed`: a page that shows data listens for it and reads again (`main.js` does it for the page that is open).
A look that only reads but is a POST goes into `ONLY_LOOKS` there. What is shown only once, such as a new secret, carries `data-keep`, and
nothing is drawn over what somebody is typing. Every answer says which version of the Monitor gave it, so an open page loads the next one
by itself. `tests/browser_fresh.py` checks all of it on every page.

## How things look

`static/css/rules.css` is the last stylesheet of every page and the only one that says how text looks: a page has titles, items, text, notes and so on, and each kind has one size, weight
and face, everywhere. The height of buttons and fields and the line between two rows are there too. Three more things have one place: a time is written by `static/js/when.js`, a box for a
secret is made by `static/js/secret.js` (a browser never fills a saved password into it), and the card about control mode by `static/js/control.js`.

`tests/test_look.py` fails when a stylesheet, a page or a script goes its own way. `tests/browser_look.py` opens every page, tab and part of Settings with 31 services on two servers, at the
size of a big screen, a laptop and a phone, in and out of control mode, and fails when a kind looks different somewhere, rows have no line between them, a name is cut although there is room,
or anything is wider than the screen.
