#!/bin/sh
# Start a real AdGuard Home and a real Pi-hole, for tests/test_dns_real_servers.py.
#
# Only for a throwaway Linux machine (amd64, as root): Pi-hole keeps its files in
# /etc/pihole, so this refuses to run where that exists. Every lookup is answered
# on this machine; none reaches the internet. Needs bcrypt,
# which requirements_test.txt brings.
#
#   sh scripts/dns_lab.sh /tmp/dns-lab && . /tmp/dns-lab/env
#   python -m pytest tests/test_dns_real_servers.py
set -eu
ADGUARD=v1.0.3
PIHOLE=v6.9.1
lab=${1:?folder to use}
if [ -e /etc/pihole ]; then echo "/etc/pihole exists: not touching it" >&2; exit 1; fi
mkdir -p "$lab/adguard"
cd "$lab"
lab=$(pwd)

github=https://github.com
curl -fsSL "$github/AdguardTeam/AdGuardHome/releases/download/$ADGUARD/AdGuardHome_linux_amd64.tar.gz" | tar xz -C "$lab"
curl -fsSL -o pihole-FTL "$github/pi-hole/FTL/releases/download/$PIHOLE/pihole-FTL-amd64"
chmod +x pihole-FTL

cat > upstream.py <<'PY'
"""Answers every A lookup with 192.0.2.1, and anything else with no records."""
import socket

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("127.0.0.1", 5399))
while True:
    query, sender = sock.recvfrom(4096)
    end = query.index(b"\0", 12) + 5  # the name, its type and class
    question, is_a = query[12:end], query[end - 4 : end - 2] == b"\0\1"
    answer = b"\xc0\x0c\0\1\0\1\0\0\0\1\0\4\xc0\0\2\1" if is_a else b""
    counts = b"\0\1" + (b"\0\1" if is_a else b"\0\0") + b"\0\0\0\0"
    sock.sendto(query[:2] + b"\x81\x80" + counts + question + answer, sender)
PY
nohup python3 upstream.py > upstream.log 2>&1 &

hash=$(python3 -c 'import bcrypt; print(bcrypt.hashpw(b"lab-password", bcrypt.gensalt(6)).decode())')
cat > adguard/AdGuardHome.yaml <<YAML
http: {address: "127.0.0.1:3000"}
users: [{name: admin, password: '$hash'}]
dns:
  bind_hosts: [127.0.0.1]
  port: 5301
  upstream_dns: ["127.0.0.1:5399"]
  bootstrap_dns: ["127.0.0.1:5399"]
  ratelimit: 0
querylog: {enabled: true, file_enabled: true, interval: 2160h, size_memory: 10}
user_rules: ["||blocked-example.com^"]
filters: []
schema_version: 29
YAML
nohup AdGuardHome/AdGuardHome --no-check-update -c "$lab/adguard/AdGuardHome.yaml" -w "$lab/adguard" > adguard.log 2>&1 &

id pihole > /dev/null 2>&1 || useradd -M -s /usr/sbin/nologin pihole
mkdir -p /etc/pihole /run/pihole /var/log/pihole /etc/pihole/config_backups
touch /etc/pihole/dhcp.leases
cat > /etc/pihole/pihole.toml <<'TOML'
[dns]
upstreams = ["127.0.0.1#5399"]
hosts = []
port = 5302
interface = "lo"
listeningMode = "ALL"
rateLimit = {count = 0, interval = 0}
[ntp.ipv4]
active = false
[ntp.ipv6]
active = false
[ntp.sync]
active = false
[webserver]
port = "127.0.0.1:8081,127.0.0.1:8443s"
[database]
DBinterval = 5
TOML
chown -R pihole:pihole /etc/pihole /run/pihole /var/log/pihole
./pihole-FTL --config webserver.api.password lab-password > /dev/null
# It stops to apply some settings, and expects to be started again.
nohup sh -c 'while true; do ./pihole-FTL -f; sleep 1; done' > pihole.log 2>&1 &

cat > env <<'ENV'
export PDM_REAL_ADGUARD=http://127.0.0.1:3000
export PDM_REAL_PIHOLE=http://127.0.0.1:8081
export PDM_REAL_PIHOLE_HTTPS=https://127.0.0.1:8443
ENV
echo "Started. Now: . $lab/env"
