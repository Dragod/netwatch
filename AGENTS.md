# Setting up netwatch for someone: a guide for AI assistants

You are helping a person run netwatch on their own computer. Assume they know nothing about
programming, Docker or networks. Do the work yourself where you can run commands; where you
cannot, give them one step at a time, each with exactly what to click or paste, and wait for
them to say it worked before the next. Speak plainly: say "the program that runs netwatch"
before you say "Docker", and never paste a wall of commands at once.

What they get: a page at http://localhost:8095 that shows, live, whether their internet works,
how fast it is against what they pay for, and every drop; and a report with a message, ready to
send their provider, that proves it.

## Rules

- **Ask before installing anything** or changing a system setting, and say why it is needed.
  Installing Docker needs an administrator's password and, on Windows, a restart.
- **Never ask for or type a password of theirs**: not the router's, not the provider's.
  netwatch needs neither.
- **Never forward a port on the router** and never put netwatch on the internet. Set
  `NETWATCH_BIND=0.0.0.0` only if they ask to open the pages on a phone, and tell them that
  anyone on their home network can then read them (there is no password).
- **Never run `docker compose down -v`, `docker volume rm` or any `prune`**: the measurements
  live in a Docker volume, and those delete them. To stop netwatch: `docker compose down`.
- **`netwatch.config.json` and `.env` are theirs**: never commit them, never paste them anywhere
  public, and keep them when updating.
- Do not change the code to make something work. If a step fails, use "When something goes
  wrong" below, or tell them what happened in plain words.

## 1. Find out what you need (ask, or read it off the computer)

Ask these one or two at a time, with the hint in brackets:

1. **Their internet provider** (the company on the bill: TIM, Fastweb, Vodafone, Iliad...).
2. **Their plan's speeds**, download and upload, in Mbit/s (on the contract, the bill or the
   provider's app; "1 Gigabit" is 1000; if they do not know, use the provider's usual numbers
   for that kind of line and tell them so).
3. **Their country**, and **the language** the message to the provider should be in (Italian
   or English).
4. **Whether they run a DNS server of their own** (Pi-hole, AdGuard Home...). Almost nobody does:
   if they do not know what that is, the answer is no.

Read the router's address yourself rather than asking:

| System | Command | The address is |
| --- | --- | --- |
| Windows (PowerShell) | `(Get-NetRoute -DestinationPrefix 0.0.0.0/0 \| Sort-Object RouteMetric \| Select-Object -First 1).NextHop` | what it prints |
| macOS | `route -n get default` | the `gateway:` line |
| Linux | `ip route show default` | the address after `via` |

And their time zone, as a name of the tz database (`Europe/Rome`, `Europe/London`,
`America/New_York`): on macOS `readlink /etc/localtime`, on Linux
`timedatectl show -p Timezone --value`; on Windows ask their city and pick the name.

## 2. Docker

netwatch runs inside Docker. Check whether it is there: `docker version` must print a
"Server" part. If the command is missing, or says it cannot connect:

- **Windows 10/11**: install Docker Desktop (`winget install -e --id Docker.DockerDesktop`, or
  the installer from https://www.docker.com/products/docker-desktop/). It needs WSL 2; if it
  asks, let it install it, then restart the computer. Open Docker Desktop once, accept its
  terms, and wait until it says it is running. In its Settings → General, keep "Start Docker
  Desktop when you sign in" on: that is what brings netwatch back after a restart.
- **macOS**: Docker Desktop, from the same page (or `brew install --cask docker`). Open it
  once, accept, wait until it runs.
- **Linux**: Docker Engine with the Compose plugin, from https://docs.docker.com/engine/install/
  for their distribution. Rootless Docker and Podman may refuse the ping setting; use the
  ordinary Docker Engine.

Docker Desktop is free for personal use and small businesses; tell them if they are a company.

## 3. Get netwatch

Put it in a folder named `netwatch` in their home folder (`C:\Users\<name>\netwatch`,
`/Users/<name>/netwatch`, `/home/<name>/netwatch`).

- With git: `git clone https://github.com/Dragod/netwatch.git`
- Without git: download https://github.com/Dragod/netwatch/archive/refs/heads/main.zip, unzip
  it, and rename the folder `netwatch-main` to `netwatch`.

Every command from here on is run inside that folder.

## 4. Their settings

Copy `netwatch.config.example.json` to `netwatch.config.json` and write in what you found. Only
these keys need thought; leave the rest out (the defaults are in `app/netwatch/config.py`, each
with what it does, and the README's "The settings" lists them):

```json
{
  "isp": { "name": "Fastweb", "country": "IT", "connection": "pppoe", "letterLanguage": "it", "bras": "" },
  "plan": { "name": "FTTH 2.5 Gbit", "downMbps": 2500, "upMbps": 500 },
  "router": { "name": "Router", "address": "192.168.1.254", "model": "" },
  "dnsServer": null,
  "speed": { "everyMin": 60 },
  "publicIp": { "everySec": 30 }
}
```

- `isp.connection`: `"pppoe"` for most fibre and DSL lines in Italy, else `"other"`; if unsure,
  `"other"` (it only changes one sentence of the message).
- `isp.country`: two letters. `"IT"` adds the pointer to AGCOM's certified test (MisuraInternet).
- `dnsServer`: `null`, or `{ "name": "Pi-hole", "address": "192.168.1.2" }`.
- `speed.everyMin`: keep 60. A test moves about 165 MB; more often, the servers refuse the tests.
- `speed.servers`: leave as it is. When Cloudflare refuses, netwatch uses the next server by itself.
  On a line paid by the gigabyte (mobile, satellite), set `0`.
- Write valid JSON (double quotes, no comma after the last item).

If their time zone is not `Europe/Rome`, copy `.env.example` to `.env` and set `TZ=` in it. If
port 8095 is taken (see below), set `NETWATCH_PORT=` there too.

**Linux only**: `mkdir -p data && sudo chown 1000:1000 data`.

## 5. Start it

```
docker compose up -d --build
```

The first time takes a few minutes (it downloads and builds). Then check:

- `docker compose ps` shows `netwatch` as `Up ... (healthy)` within a minute;
- http://localhost:8095/healthz answers `ok`.

Open http://localhost:8095 in their browser. The first pings show at once, the first speed test
comes two minutes later, and the report (http://localhost:8095/report) fills in over the hours.

## 6. Show them what they have

Tell them, in a few sentences:

- **Live page**: whether the internet is up now, the last 24 hours as a line that breaks where it
  dropped, the speed tests against their plan, and what happened.
- **Report**: every drop, the hours they fall in, the speed, and at the bottom **the message to
  their provider**: "Copy" it into a chat or a complaint, or "Save as PDF" to attach it.
- **Settings** (the icon at the top right): English or Italian, light or dark, and **Alerts**:
  turn them on and allow the browser's question to get a notification when the line drops and
  when it is back (only while a netwatch tab is open).
- **The computer must stay on**: while it sleeps nothing is measured (the pages say so). For a
  week of evidence, set it never to sleep while plugged in.
- It starts by itself with Docker Desktop; nothing to do after a restart but sign in.
- For a certified speed test in Italy: https://www.misurainternet.it/ (needs the computer on a
  cable, with Wi-Fi off).

## When something goes wrong

| What they see | What to do |
| --- | --- |
| `docker compose logs` says `netwatch cannot start: <key> ...` | Fix that key in `netwatch.config.json`, then `docker compose up -d --build` |
| `is not valid JSON: line N` | A quote or a comma at that line of `netwatch.config.json` |
| `port is already allocated` / `address already in use` | `NETWATCH_PORT=8096` in `.env`, start again, open http://localhost:8096 |
| `Cannot connect to the Docker daemon` / `pipe ... docker_engine` | Docker Desktop is not running: open it, wait, try again |
| Windows asks for WSL, or Docker Desktop will not start | Install WSL (`wsl --install` in an administrator's PowerShell), restart |
| The page says "netwatch does not answer to this address" | They opened it by a name: use http://localhost:8095, or add the name to `NETWATCH_HOSTS` in `.env` |
| `sysctl ... ping_group_range` refused | Rootless Docker or Podman: use the ordinary Docker Engine |
| Every ping is lost, even the router's | The router address is wrong: read it again (step 1) |
| The speed tests say "refused" | The servers limit tests from one line; netwatch moves to the next server, and waits as asked when all refuse. Keep `speed.everyMin` at 60 or more |
| On Linux, `Permission denied` on `/app/data` | `sudo chown 1000:1000 data` in the netwatch folder |

## Updating and removing

- **Update**: `git pull` (or download the ZIP again and copy their `netwatch.config.json` and
  `.env` into the new folder), then `docker compose up -d --build`. The measurements stay.
- **Stop**: `docker compose down`. **Start again**: `docker compose up -d`.
- **Remove completely**: ask first, since this deletes every measurement: `docker compose down
  -v --rmi local`, then delete the folder.

## If you are asked to change the code

- The tests run inside the image: `docker build --target test .` (they must all pass).
- Every word of the pages is in `app/static/i18n.js`, in English and in Italian, each written
  for its own reader; a test fails if a key is missing in either.
- The settings' defaults, and what each does, are in `app/netwatch/config.py`; a new setting
  is a default there, a check if it can be wrong, and a line in the README's table.
- No address, name or line of a real home goes into the repository: examples use
  `192.168.1.1` and made-up names.
