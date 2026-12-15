#!/usr/bin/env bash
# End-to-end check of the web container's proxy handling, with real nginx and real Docker networking.
# Simulates `tailscale serve` on the host: requests come in through the published 127.0.0.1 port, so nginx sees
# the Docker network's gateway as the peer, exactly as in production.
#
#   deploy/tests/proxy-e2e.sh          (needs Docker; pulls nginx-unprivileged and python images once)
set -euo pipefail
cd "$(dirname "$0")/../.."
NET=copm-proxytest SUBNET=172.30.239.0/24 GW=172.30.239.1 PORT=18080
IMG_NGINX=nginxinc/nginx-unprivileged:1.27-alpine IMG_PY=python:3.13-slim
fail() { echo "FAIL: $*" >&2; exit 1; }
cleanup() { docker rm -f copm-pt-api copm-pt-web >/dev/null 2>&1 || true; docker network rm $NET >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup
docker network create --subnet $SUBNET $NET >/dev/null

# Stand-in for the api: echoes what nginx forwarded.
docker run -d --name copm-pt-api --network $NET --network-alias api $IMG_PY python -c '
import http.server, json
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        b = json.dumps({"xff": self.headers.get("X-Forwarded-For"), "proto": self.headers.get("X-Forwarded-Proto"),
                        "peer": self.client_address[0]}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass
http.server.HTTPServer(("0.0.0.0", 8000), H).serve_forever()' >/dev/null

web() {   # $1 = PM_TRUSTED_PROXIES, $2 = PM_BIND_ADDR
  docker rm -f copm-pt-web >/dev/null 2>&1 || true
  docker run -d --name copm-pt-web --network $NET -p 127.0.0.1:$PORT:8080 \
    -e API_UPSTREAM=api:8000 -e PM_MAX_UPLOAD_MB=10 -e PM_TRUSTED_PROXIES="$1" -e PM_BIND_ADDR="$2" \
    -v "$PWD/deploy/nginx/default.conf.template:/etc/nginx/templates/default.conf.template:ro" \
    -v "$PWD/deploy/nginx/15-copm-proxy.sh:/docker-entrypoint.d/15-copm-proxy.sh:ro" \
    $IMG_NGINX >/dev/null
  for _ in $(seq 50); do
    curl -fs -o /dev/null http://127.0.0.1:$PORT/api/x 2>/dev/null && return 0
    [ "$(docker inspect -f '{{.State.Running}}' copm-pt-web)" = true ] || return 1
    sleep 0.2
  done
  return 1
}
get() { curl -s -D /tmp/copm-pt-headers "$@" http://127.0.0.1:$PORT/api/echo; }
field() { python3 -c "import json,sys; print(json.load(sys.stdin)[sys.argv[1]])" "$1"; }

echo "1. tailscale serve in front (trusted gateway $GW)"
web "$GW" 127.0.0.1 || { docker logs copm-pt-web; fail "web did not start"; }
docker exec copm-pt-web nginx -t 2>&1 | grep -q "successful" || fail "nginx -t"
r=$(get -H "X-Forwarded-For: 6.6.6.6, 100.101.102.103" -H "X-Forwarded-Proto: https")
[ "$(echo "$r" | field xff)" = 100.101.102.103 ] || fail "real client not forwarded: $r"
[ "$(echo "$r" | field proto)" = https ] || fail "https not forwarded: $r"
grep -qi '^strict-transport-security: max-age' /tmp/copm-pt-headers || fail "no HSTS over https"
r=$(get -H "X-Forwarded-For: 100.101.102.103")
[ "$(echo "$r" | field proto)" = http ] || fail "proto should be http without the header: $r"
grep -qi '^strict-transport-security' /tmp/copm-pt-headers && fail "HSTS over plain http"
docker logs copm-pt-web 2>&1 | grep -q "100.101.102.103 via $GW" || fail "access log should show '<client> via <proxy>'"
echo "   ok: client 100.101.102.103, https, forged left entry dropped, HSTS only over https"

echo "2. nothing trusted (direct access / SSH tunnel)"
web "" 127.0.0.1 || fail "web did not start"
r=$(get -H "X-Forwarded-For: 100.101.102.103" -H "X-Forwarded-Proto: https")
[ "$(echo "$r" | field xff)" = "$GW" ] || fail "untrusted header was believed: $r"
[ "$(echo "$r" | field proto)" = http ] || fail "untrusted proto was believed: $r"
echo "   ok: forged address and scheme ignored"

echo "3. trusted proxies with a non-localhost port is refused"
if web "$GW" 0.0.0.0; then fail "web started with trusted proxies on 0.0.0.0"; fi
docker logs copm-pt-web 2>&1 | grep -q "refusing to start" || fail "no explanation in the log"
echo "   ok: refused with an explanation"
echo "PASS"
