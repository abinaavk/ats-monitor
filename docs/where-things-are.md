# Where things are

The menus go from what is opened every day to what is set up once. Nobody counts what you open: the order is a judgment about running
some thirty small sites on a few servers at home.

## The pages

| | On a computer | On a phone |
| --- | --- | --- |
| Overview, Services, AI Sessions, Terminal | **Every day** | the bar at the bottom |
| Activity | **Every day** | **More** |
| Databases, Docker | **Now and then** | **More** |
| Settings | **Now and then** | **More**, and the wheel at the top |

A phone shows five buttons at most, so that each is wide enough for a thumb. An account that has five pages or fewer has them all there, and
no **More**.

**Find anything** (the box above the menu, **/** or Ctrl+K on a computer, **More** on a phone) finds every page, setting, service and the
things inside Settings that have no line of their own, such as the recovery keys. It also starts the common things: deploy a service, install an
app from the store, a new AI session, a new database, add a server. It holds only what the account may open.

## Settings

| Group | What is in it |
| --- | --- |
| **Your servers** | Servers, This server, Alerts, Backups, Git & DNS |
| **Several servers** | Move a site, Load balancing (and live copies) |
| **People and AI** | AI access, API and MCP, People |
| **You and this device** | Account, Devices, Security, Appearance, App |

## A service

Overview, Logs, Visits, Configuration, Deploys & health, Backups, Git & Webhook, Sign-in, Jobs, Test copies.

## Newer features

The App store is beside Deploy on Services. Linux updates are at the top of Settings > This server. Error alerts are a switch in Settings > Alerts.
Who may open a site is the Sign-in tab of its service.

## What moved

| What | Before | Now |
| --- | --- | --- |
| Alerts, muted issues | Settings > Servers | Settings > **Alerts** |
| Outside check | Settings > Servers | Settings > **Alerts** |
| AI session alerts | Settings > App | Settings > **Alerts** |
| Backup schedules, backup tests, uploaded backups, recovery keys | Settings > Git, DNS & backups | Settings > **Backups** |
| Registry backup | Settings > Servers | Settings > **Backups** |
| Pushes, Git hosts, Cloudflare token and DNS records | Settings > Git, DNS & backups | Settings > **Git & DNS** |

Servers and Git & DNS say where their former parts went. Saved links such as `#settings/integrations` open the same page as before.

## For whoever adds a feature

A page goes into `.nav-links` and `.tabbar` in the place its use calls for; `static/js/layout.js` moves what does not fit into **More**. A
section of Settings needs a button in `#stNavList` with `data-keywords` and a panel `st-<name>`. A card inside a section gets a line in
`INSIDE` in `layout.js`. A tab of a service goes into `TAB_ORDER` in `manage.js`. What is for administrators carries `data-admin`, and then
it is in neither the menus nor the list of anyone else. `tests/browser_layout.py` opens everything from the menus and from the list.
