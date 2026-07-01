# Home-Server Residential Proxy for YouTube URL Transcription

YouTube 403s media downloads from the EC2 (AWS) datacenter IP. To transcribe
videos that have **no manual captions**, `yt-dlp` on EC2 routes its download
through a **residential proxy** = the home server (`PlayGrounds`, IP 2.51.52.106),
reached via a reverse SSH tunnel the home server dials out to EC2 (no home-router
port-forwarding needed).

Videos **with manual captions** never touch this — they're transcribed straight
from the caption text. So this proxy only matters for the download+Whisper path.

> Swapping to a paid residential proxy later = change `YTDLP_PROXY` on EC2 to the
> paid URL, stop the two home services. No code change.

---
## ✅ LIVE CONFIG (deployed 2026-07-02) — this is what's actually running

- **Home server (`PlayGrounds`):** `tinyproxy` on `127.0.0.1:8888` (systemd, enabled).
  Reverse tunnel as a **user systemd unit** `~/.config/systemd/user/yt-proxy-tunnel.service`
  (autossh, `Restart=always`, `enable-linger` for boot). It runs:
  `autossh -M 0 -N -R 172.17.0.1:8890:127.0.0.1:8888 -i <Soundink.pem> ubuntu@15.134.108.140`
- **EC2 sshd:** `GatewayPorts clientspecified` (backup: `/etc/ssh/sshd_config.bak.*`) —
  REQUIRED so the tunnel can bind on the docker0 bridge `172.17.0.1` (containers can't
  reach the host's `127.0.0.1`, only `172.17.0.1`). Applied via backup → `sshd -t` → `reload`.
- **EC2 `.env`:** `YTDLP_PROXY=http://172.17.0.1:8890`, `URL_TRANSCRIPTION_ENABLED=true`
  (backup: `.env.bak.*`). Cookies also required: `YTDLP_COOKIES_FILE=/app/uploads/cookies.txt`
  (⚠️ cookies EXPIRE — re-export when downloads start bot-challenging again).
- **Verify:** `docker exec transcriber_worker_1 bash -c 'yt-dlp --proxy $YTDLP_PROXY --cookies $YTDLP_COOKIES_FILE --js-runtimes deno:/usr/local/bin/deno --remote-components ejs:github --skip-download --get-title <yt-url>'`
  → prints the title (not a 403 / not a bot-check).
- **Health checks:** `systemctl --user status yt-proxy-tunnel` + `sudo systemctl status tinyproxy`
  on home; `sudo ss -tlnp | grep 8890` on EC2 (should show sshd listening on 172.17.0.1:8890).

The generic step-by-step below matches this; ports/addresses above are the live values.

---

## 1. On your HOME PC — run a small HTTP proxy (localhost only)

Install a lightweight forward proxy. Example with `tinyproxy` (Ubuntu/Debian):

```bash
sudo apt update && sudo apt install -y tinyproxy autossh
```

Edit `/etc/tinyproxy/tinyproxy.conf`:
```
Port 8888
Listen 127.0.0.1        # localhost only — the tunnel exposes it, not the LAN
Allow 127.0.0.1
```
Restart: `sudo systemctl restart tinyproxy`

Test locally: `curl -x http://127.0.0.1:8888 https://api.ipify.org` → should print your **home** IP.

## 2. On your HOME PC — open a reverse tunnel to EC2

This makes EC2's `127.0.0.1:8890` forward to your PC's `127.0.0.1:8888`:

```bash
autossh -M 0 -N \
  -o "ServerAliveInterval 30" -o "ServerAliveCountMax 3" \
  -o "ExitOnForwardFailure yes" \
  -R 127.0.0.1:8890:127.0.0.1:8888 \
  -i /home/reymarkfallorina/Downloads/EC2/Soundink.pem \
  ubuntu@15.134.108.140
```

Make it survive reboots — create `~/.config/systemd/user/yt-proxy-tunnel.service`:
```ini
[Unit]
Description=Reverse SSH tunnel to EC2 for yt-dlp residential proxy
After=network-online.target

[Service]
Environment=AUTOSSH_GATETIME=0
ExecStart=/usr/bin/autossh -M 0 -N \
  -o "ServerAliveInterval 30" -o "ServerAliveCountMax 3" -o "ExitOnForwardFailure yes" \
  -R 127.0.0.1:8890:127.0.0.1:8888 \
  -i /home/reymarkfallorina/Downloads/EC2/Soundink.pem ubuntu@15.134.108.140
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
```
Then: `systemctl --user daemon-reload && systemctl --user enable --now yt-proxy-tunnel`
(Enable lingering so it runs without you logged in: `sudo loginctl enable-linger reymarkfallorina`.)

> EC2's `sshd` must allow the forward to bind. Default `GatewayPorts no` is fine
> here because we bind to `127.0.0.1` on EC2 (only local processes, i.e. the
> Docker host, reach it) — that's what we want.

## 3. On EC2 — point the containers at the tunnel

The API + worker containers need `YTDLP_PROXY` set to reach the tunnel. The tunnel
binds on the EC2 **host's** loopback, so containers reach it via the host gateway
(`host.docker.internal` or the docker0 IP), NOT `127.0.0.1` (that's the container).

In the EC2 `.env` (or compose env for `api` + `worker-*`):
```
YTDLP_PROXY=http://host.docker.internal:8890
URL_TRANSCRIPTION_ENABLED=true
```
Ensure `docker-compose.yml` gives the containers host access (add if missing):
```yaml
extra_hosts:
  - "host.docker.internal:host-gateway"
```
Apply: `docker compose up -d` (NOT `restart` — env changes need recreate).

Verify from inside a worker container:
```bash
docker exec transcriber_worker_1 sh -c \
  'curl -s -x "$YTDLP_PROXY" https://api.ipify.org'
```
→ should print your **home** IP. If it hangs/errors, the tunnel is down.

## 4. Behavior when the tunnel is DOWN

- Videos **with manual captions** → still work (captions don't use the proxy).
- Videos **without** → `yt-dlp` can't reach media → the worker raises
  `DownloaderError` → user sees *"We couldn't fetch this video right now (system
  issue). Please try again later, or upload the file directly."*
- No credit is permanently consumed (reservation released on failure).

## 5. Rollback / disable

- Set `URL_TRANSCRIPTION_ENABLED=false` on EC2 + `docker compose up -d` → all URL
  jobs 503 immediately (captions included), file uploads unaffected.
- Or unset `YTDLP_PROXY` → captions still work; downloads will 403 again.
