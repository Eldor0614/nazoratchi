#!/usr/bin/env bash
# Protects the Nazoratchi server. Safe to run again at any time.
#
#   bash deploy/harden.sh              1. adds your PC's SSH key, if you uploaded it as /root/pc_key.pub
#                                      2. firewall: only SSH is open (the bot needs no open ports)
#                                      3. security updates install by themselves every day
#                                      4. daily database backup into /root/backups (14 days kept)
#
#   bash deploy/harden.sh --keys-only  only after SSH logs in with your key without a password:
#                                      turns password login over SSH off.
#
# Undo, from the hosting provider's web console (noVNC) if ever needed:
#   ufw disable                                        firewall off
#   rm /etc/ssh/sshd_config.d/00-nazoratchi.conf && systemctl restart ssh   password login back
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SSH_DIR="${SSH_DIR:-/root/.ssh}"
NEW_KEY="${NEW_KEY:-/root/pc_key.pub}"
SSHD_DROPIN="${SSHD_DROPIN:-/etc/ssh/sshd_config.d/00-nazoratchi.conf}"

say() { printf '\n== %s\n' "$*"; }

add_key() {
  install -d -m 700 "$SSH_DIR"
  touch "$SSH_DIR/authorized_keys"
  chmod 600 "$SSH_DIR/authorized_keys"
  if [ ! -f "$NEW_KEY" ]; then
    echo "No $NEW_KEY uploaded; keys on the server: $(grep -c . "$SSH_DIR/authorized_keys" || true)"
    return 0
  fi
  if grep -q "PRIVATE KEY" "$NEW_KEY"; then
    rm -f "$NEW_KEY"
    echo "That was your PRIVATE key. It has been deleted from the server. Upload the file ending in .pub."
    return 0
  fi
  local key
  key=$(tr -d '\r' < "$NEW_KEY" | grep -m 1 -E '^(ssh-ed25519|ssh-rsa|ecdsa-sha2-[a-z0-9-]+) ' || true)
  rm -f "$NEW_KEY"
  if [ -z "$key" ]; then
    echo "The uploaded file is not an SSH public key; nothing added."
    return 0
  fi
  if grep -qxF "$key" "$SSH_DIR/authorized_keys"; then
    echo "Your PC's key was already there."
  else
    printf '%s\n' "$key" >> "$SSH_DIR/authorized_keys"
    echo "Your PC's key is added."
  fi
}

bot_network_ok() {
  # Can the bot reach its database and Telegram?
  local out
  out=$(cd "$APP_DIR" && docker compose exec -T bot python - 2>/dev/null <<'PY'
import socket, urllib.error, urllib.request
socket.create_connection(("db", 5432), 5).close()
try:
    urllib.request.urlopen("https://api.telegram.org", timeout=15)
except urllib.error.HTTPError:
    pass  # any HTTP answer means the network works
print("network-ok")
PY
) || return 1
  [[ "$out" == *network-ok* ]]
}

firewall() {
  local port before=yes
  port=$(sshd -T 2>/dev/null | awk '$1 == "port" {print $2; exit}')
  port=${port:-22}
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ufw >/dev/null
  bot_network_ok || before=no
  ufw default deny incoming >/dev/null
  ufw default allow outgoing >/dev/null
  ufw limit "$port/tcp" comment 'SSH' >/dev/null   # also slows down password guessing
  ufw --force enable >/dev/null
  if [ "$before" = yes ] && ! bot_network_ok; then
    ufw --force disable >/dev/null
    echo "WARNING: with the firewall on, the bot lost its network, so the firewall is OFF again."
    return 1
  fi
  echo "Firewall on. Open from the internet: only SSH (port $port)."
}

updates() {
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq unattended-upgrades >/dev/null
  cat > /etc/apt/apt.conf.d/20auto-upgrades <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
CONF
  systemctl enable --now unattended-upgrades >/dev/null 2>&1 || true
  echo "Security updates now install by themselves every day."
}

backups() {
  cat > /etc/cron.d/nazoratchi-backup <<CRON
# Daily database backup of Nazoratchi, see $APP_DIR/deploy/backup.sh
30 3 * * * root /bin/bash $APP_DIR/deploy/backup.sh >> /var/log/nazoratchi-backup.log 2>&1
CRON
  chmod 644 /etc/cron.d/nazoratchi-backup
  /bin/bash "$APP_DIR/deploy/backup.sh"
}

keys_only() {
  if ! grep -qE '^(ssh-ed25519|ssh-rsa|ecdsa-sha2-[a-z0-9-]+) ' "$SSH_DIR/authorized_keys" 2>/dev/null; then
    echo "There is no SSH key on the server yet, so password login stays ON. Add your key first."
    return 1
  fi
  cat > "$SSHD_DROPIN" <<'CONF'
# Nazoratchi: SSH accepts keys only. The hosting provider's web console (noVNC) still accepts the password.
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
CONF
  if ! sshd -t; then
    rm -f "$SSHD_DROPIN"
    echo "The SSH settings check failed, so nothing was changed."
    return 1
  fi
  systemctl reload ssh 2>/dev/null || systemctl restart ssh
  echo "Done: SSH now accepts only your key. Keep this window open and test from a new one."
}

main() {
  [ "$(id -u)" -eq 0 ] || { echo "Run this as root."; exit 1; }
  if [ "${1:-}" = "--keys-only" ]; then
    keys_only
    return
  fi
  chmod 600 "$APP_DIR/.env" 2>/dev/null || true
  apt-get update -qq
  local failed=""
  say "1/4 SSH key";                add_key
  say "2/4 Firewall";               firewall || failed="$failed firewall"
  say "3/4 Automatic updates";      updates || failed="$failed updates"
  say "4/4 Daily database backup";  backups || failed="$failed backup"
  if [ -n "$failed" ]; then
    say "Finished with problems in:$failed. Send this output to the developer."
    return 1
  fi
  say "All done."
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  main "$@"
fi
