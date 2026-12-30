# The Monitor in Docker

The Monitor runs in containers of its own and controls every ATS from there. It is always in control mode
([global-only.md](global-only.md)): each ATS, the one on the same machine too, joins it with a one-time code.

```
browser / app ──► tunnel ──► monitor container ◄── outbound HTTPS ── ATS on each server
GitHub        ──► tunnel ──► webhook container ──► monitor
```

| Container | What it does |
| --- | --- |
| `monitor` | the pages, sign-in, the API and the connections of your servers |
| `control` | the background work: watching servers, alerts, handing pushes to servers, scheduled backups, load balancing |
| `webhook` | optional: receives pushes from GitHub, Forgejo and Gitea ([ats-webhook](https://github.com/abinaavk/ats-webhook)) |

They run without root, with a read-only file system and no capabilities. They get no Docker socket, no folder of the host and
no systemd. Their ports are open on this machine only (127.0.0.1); your tunnel is the way in. Everything they keep is in
`/data`, a Docker volume called `ats-monitor_data`.

You need Docker with Compose v2.

## A new Monitor

```sh
git clone https://github.com/abinaavk/ats-monitor /opt/ats-monitor
cd /opt/ats-monitor
cp .env.example .env                              # then set MONITOR_PUBLIC_URL in it
docker compose build
docker compose run --rm monitor password          # choose the sign-in password
docker compose up -d
```

Send the Monitor's address to `http://localhost:9998` in your tunnel. Then add servers in Settings → Servers.

## Updating

```sh
cd /opt/ats-monitor && git pull && docker compose up -d --build
```

The data stays. To go back to an earlier version: `git checkout COMMIT` and the same `docker compose` command. If the push
receiver is in use, add `--profile webhook` after `docker compose`, and `git pull` in its folder too.

## Moving from a Monitor that runs as a service

This keeps your password, trusted devices, people and what they may use, API keys and connected apps, the Monitor's log, tokens,
servers and push mappings. The old Monitor is stopped at the switch, never
changed or removed. Do it over SSH, not in the Monitor's own terminal. Nothing here stops your sites.

**1. Update ATS first**, on every server: Settings → Servers → Update, or `git pull` in its folder and restart it. From this
version on ATS brings its own copy of what the Monitor needs on a server, so removing the Monitor there later does no harm.

**2. Look, and try it beside the old one.** Clone into a new folder, not the one the running Monitor is in:

```sh
sudo git clone https://github.com/abinaavk/ats-monitor /opt/ats-monitor-docker
cd /opt/ats-monitor-docker
sudo python3 docker/move.py look --url https://monitor.example.com        # changes nothing
sudo python3 docker/move.py try  --url https://monitor.example.com        # a copy on port 9990; the old one keeps running
```

**3. Switch.** The old Monitor stops, its data is copied once more, and the new one takes over its port, so the tunnel needs no
change. If the new one does not work, the script starts the old one again by itself.

```sh
sudo python3 docker/move.py switch
```

Going back at this point is one command: `sudo python3 docker/move.py back`.

Now the ATS on this machine is out of the Monitor's reach until step 5. Your other servers work as before. Pushes still arrive
at that ATS and deploy on all servers, exactly as they did. Take your time here.

**4. Get the push receiver ready.** It takes over from that ATS in the next step. Skip this, and the receiver's line in step 5,
if you have no push mappings. `hook.example.com` is the host your Git webhooks already use:

```sh
sudo git clone https://github.com/abinaavk/ats-webhook /opt/ats-webhook
sudo python3 docker/move.py pushes --public-host hook.example.com
```

**5. The ATS on this machine joins.** Make a code in the Monitor (Settings → Servers → Add a server). Then, in one go:

```sh
sudo systemctl stop ats
sudo cp -a /etc/ats /root/etc-ats-before-joining                                # the way back
cd ATS_FOLDER && sudo python3 app.py server convert-to-global
cd /opt/ats-monitor-docker && sudo docker compose --profile webhook up -d       # takes over port 9999
cd ATS_FOLDER && sudo python3 app.py server join --monitor https://monitor.example.com --code CODE
sudo systemctl start ats
```

The receiver listens on the port that ATS used, so the tunnel, the webhook addresses and their secrets stay as they are.
A push that arrives while the ATS is joining is kept and delivered when it is back, for up to an hour. Only a push in the
seconds between the first and the fourth command finds nobody: GitHub lists it as failed, and **Redeliver** there sends it again.

If `join` says that flask is missing, install it as it says and restart ATS: without it the server shows up but cannot be managed.

**6. Check.** Settings → Servers shows the server as connected. Open its services, and push a small change to one site.

**7. Remove the old Monitor**, when you no longer want the way back: delete it in Manage like any other service. ATS sees that the
new Monitor answers on that port and keeps the address and its DNS record. Do this only while the new Monitor is running. Until
then, turn off auto update for it, so a push to ats-monitor does not start it again.

Your other servers keep working over the address they were paired with. Moving one to the outbound connection is optional and
needs no code: `sudo python3 app.py server join --monitor https://monitor.example.com` there, then restart its ATS.

### Going back after the ATS here has joined

```sh
sudo systemctl stop ats
cd /opt/ats-monitor-docker && sudo docker compose --profile webhook stop webhook
sudo mv /etc/ats /root/etc-ats-joined && sudo cp -a /root/etc-ats-before-joining /etc/ats
sudo systemctl start ats
sudo python3 docker/move.py back
```

The ATS is the primary Local again and receives pushes. Servers that joined the new Monitor with a code are not in the old one.

## What is different from a Monitor on the host

- **Terminal, Docker, services, databases, logs, AI sessions, backups:** all of a joined server, over its signed connection. The
  Monitor opens no shell on its own machine.
- **AI access:** each server keeps its own Allow, Ask and Off rules. The page shows the selected server's; requests that wait for
  you appear from every connected server.
- **Figures for the Monitor's own machine:** shown when the ATS on it has joined, as for any server.
- **Updating the Monitor:** with the command above. The Update buttons update ATS on your servers, not the Monitor.
- **rclone** for backups that go through the Monitor: `docker compose run --rm monitor rclone config`.

## Commands and backups

```sh
docker compose ps                                        # both should say healthy
docker compose logs -f
docker compose exec monitor python docker/start.py servers
docker compose exec monitor python docker/start.py join-code
```

The Monitor saves its server registry every day in the volume (`/data/registry-backups`). For a full private copy of
everything, sign-in and tokens included:

```sh
docker compose stop
docker run --rm --user 0 --entrypoint tar -v ats-monitor_data:/data:ro ats-monitor -C /data -cz . > monitor-data.tgz && chmod 600 monitor-data.tgz
docker compose start
```

`docker compose down` keeps the data. `docker compose down -v` deletes it.

To keep the data in a folder instead of a volume, set `MONITOR_DATA=/srv/ats-monitor` in `.env` and give the folder to the
container's user: `sudo install -d -o 10001 -g 10001 -m 0700 /srv/ats-monitor`.

## On an Umbrel

An Umbrel does not need a Monitor of its own: it joins this one like any server. umbrelOS puts its own system back at every
restart, which removes an ATS installed on it, so run ATS in a virtual machine there (Machines → Debian).

The Monitor itself can run on umbrelOS 1.7 or later, because Docker's data and `/home/umbrel` are kept: clone into
`/home/umbrel`, and give it a tunnel. Two warnings, both from reading umbrelOS and not from running it there: when its own apps
fail to start, umbrelOS removes every container on the machine (the volume stays; run `docker compose up -d` again), and a
Monitor on the Umbrel is gone whenever the Umbrel is off. A virtual machine avoids the first.
