# Home-PC Residential Proxy for YouTube URL Transcription

YouTube 403s media downloads from the EC2 (AWS) datacenter IP. To transcribe
videos that have **no manual captions**, `yt-dlp` on EC2 routes its download
through a **residential proxy** = your home PC, reached via a reverse SSH tunnel
your PC dials out to EC2 (no home-router port-forwarding needed).

Videos **with manual captions** never touch this — they're transcribed straight
from the caption text. So this proxy only matters for the download+Whisper path.

> Swapping to a paid residential proxy later = change `YTDLP_PROXY` on EC2 to the
> paid URL. No code change, no tunnel. This home-PC setup is the $0 option.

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
