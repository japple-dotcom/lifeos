#!/usr/bin/env bash
# Life OS on an always-on server (v0.24): Google Cloud's free e2-micro, Oracle's free Ampere, or any Ubuntu/Debian machine.
#
# Pasted into Oracle's "Initialization script" box when the server is made (it runs as root on first boot), or run
# by hand with sudo. It needs nothing from you afterwards:
#
#   curl -fsSL https://raw.githubusercontent.com/japple-dotcom/lifeos/main/scripts/install-server.sh | \
#     sudo bash -s -- --tunnel-token <token> --source https://lifeos.<you>.workers.dev
#
# What it does:
#   1. Clock to UK time, Python and a "lifeos" user that owns only /var/lib/lifeos.
#   2. The latest Life OS release in /opt/lifeos (its packages in /opt/lifeos/venv). Later versions arrive through
#      Life OS's own updates (Settings > Updates), as on the Mac; they install any new packages into the venv.
#   3. A service, lifeos, that starts on boot. While the server is empty it runs scripts/movein.py, which waits for
#      Settings > Move Life OS to a server on the old computer; after that it runs Life OS itself.
#   4. cloudflared with the tunnel token, so the Cloudflare address reaches Life OS here. Nothing is opened to the
#      internet: Life OS listens on 127.0.0.1 only and the tunnel connects outwards.
#   5. /var/lib/lifeos/backups for the server's own nightly backups (Settings > Backups: that folder + a passphrase).
# Safe to run again: it keeps /var/lib/lifeos (all of Life OS's data) and only refreshes the code and services.
set -euo pipefail

REPO="japple-dotcom/lifeos"
TOKEN=""
SOURCE=""
VERSION=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --tunnel-token) TOKEN="$2"; shift 2 ;;
    --source) SOURCE="${2%/}"; shift 2 ;;
    --version) VERSION="$2"; shift 2 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done

say() { printf '\n== %s\n' "$*"; }
fail() { printf '\nLife OS set-up stopped: %s\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || fail "run this as root (sudo bash ...)."
command -v apt-get >/dev/null || fail "this is for Ubuntu or Debian."
[[ -n "$TOKEN" ]] || fail "--tunnel-token is missing (Claude gives you the whole line)."
[[ "$SOURCE" == https://* ]] || fail "--source must be the Life OS address, starting https://"

exec > >(tee -a /var/log/lifeos-install.log) 2>&1
say "Life OS server set-up, $(date)"

say "1/4  Clock, Python and the lifeos user"
# Small servers (Google's free e2-micro has 1 GB): a 1 GB swap file so installing packages never runs out of memory
if [[ ! -f /swapfile ]] && (( $(awk '/MemTotal/ {print $2}' /proc/meminfo) < 2000000 )); then
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile \
    && echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
timedatectl set-timezone Europe/London 2>/dev/null || ln -sf /usr/share/zoneinfo/Europe/London /etc/localtime
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip curl ca-certificates tar >/dev/null
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || fail "Python 3.10 or newer is needed."
id lifeos >/dev/null 2>&1 || useradd --system --home-dir /var/lib/lifeos --create-home --shell /usr/sbin/nologin lifeos
install -d -o lifeos -g lifeos -m 700 /var/lib/lifeos /var/lib/lifeos/home /var/lib/lifeos/backups

say "2/4  Life OS (a few minutes the first time)"
if [[ -z "$VERSION" ]]; then
  VERSION="$(curl -fsSL "https://api.github.com/repos/$REPO/releases/latest" | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])')"
fi
[[ "$VERSION" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "couldn't find the latest Life OS release ($VERSION)."
install -d -m 755 /opt/lifeos
rm -rf "/opt/lifeos/$VERSION.new"
mkdir -p "/opt/lifeos/$VERSION.new"
curl -fsSL "https://github.com/$REPO/archive/refs/tags/$VERSION.tar.gz" | tar -xz -C "/opt/lifeos/$VERSION.new" --strip-components=1
rm -rf "/opt/lifeos/$VERSION" && mv "/opt/lifeos/$VERSION.new" "/opt/lifeos/$VERSION"
ln -sfn "/opt/lifeos/$VERSION" /opt/lifeos/current
[[ -d /opt/lifeos/venv ]] || python3 -m venv /opt/lifeos/venv
/opt/lifeos/venv/bin/pip install -q --upgrade pip
/opt/lifeos/venv/bin/pip install -q --prefer-binary -r /opt/lifeos/current/requirements.txt
chown -R lifeos:lifeos /opt/lifeos/venv   # Life OS's own updates add any new packages they need here

cat > /opt/lifeos/start.sh <<'START'
#!/usr/bin/env bash
# Started by the lifeos service. Empty server: wait for the move first (scripts/movein.py). Then Life OS itself.
set -euo pipefail
cd /opt/lifeos/current
if [[ ! -f "$LIFEOS_HOME/.env" ]]; then
  /opt/lifeos/venv/bin/python scripts/movein.py
fi
exec /opt/lifeos/venv/bin/python lifeos_boot.py --headless --home "$LIFEOS_HOME"
START
chmod 755 /opt/lifeos/start.sh

say "3/4  The lifeos service"
cat > /etc/systemd/system/lifeos.service <<UNIT
[Unit]
Description=Life OS
After=network-online.target
Wants=network-online.target

[Service]
User=lifeos
Group=lifeos
Environment=LIFEOS_HOME=/var/lib/lifeos/home
Environment=LIFEOS_HOST=127.0.0.1
Environment=LIFEOS_MOVE_SOURCE=$SOURCE
Environment=TZ=Europe/London
ExecStart=/opt/lifeos/start.sh
Restart=always
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/lifeos /opt/lifeos/venv
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable lifeos >/dev/null
systemctl restart lifeos

say "4/4  Cloudflare tunnel"
ARCH="$(dpkg --print-architecture)"   # arm64 on Oracle's free Ampere server, amd64 on most others
curl -fsSL -o /tmp/cloudflared.deb "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$ARCH.deb"
dpkg -i /tmp/cloudflared.deb >/dev/null
rm -f /tmp/cloudflared.deb
if systemctl list-unit-files | grep -q '^cloudflared.service'; then
  cloudflared service uninstall >/dev/null 2>&1 || true
fi
cloudflared service install "$TOKEN"
systemctl enable --now cloudflared >/dev/null 2>&1 || true

sleep 5
if curl -fsS http://127.0.0.1:8800/health >/dev/null 2>&1; then
  say "Done. Life OS is $(curl -fsS http://127.0.0.1:8800/health | python3 -c 'import json,sys; d=json.load(sys.stdin); print("waiting to move in" if d.get("waiting") else "running")')."
else
  say "Done, but Life OS isn't answering yet: see journalctl -u lifeos"
fi
