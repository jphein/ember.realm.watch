#!/usr/bin/env bash
# test_token_not_in_argv.sh [deploy-ha.sh] — the HA token never reaches curl's argv (Flow 7c094198).
# A process's argv is world-readable (/proc/<pid>/cmdline, ps), so the bearer header goes to curl as a
# config line on stdin (-K -). Offline: api() runs against a fake curl on PATH; nothing reaches HA.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
S="${1:-$here/deploy-ha.sh}"
fail=0
ok() { echo "PASS $1"; }; bad() { echo "FAIL $1"; fail=1; }
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT

# 1. Static: no code line expands a variable into a Bearer header (comments are not argv).
pat='Bearer \$|Bearer "\$'
[ "$(printf 'curl -H "Authorization: Bearer $TOKEN" x\n' | grep -cE "$pat")" = 1 ] \
  && ok "static: the pattern sees a planted argv header (control)" || bad "static: control not seen"
hits=$(grep -nE "$pat" "$S" | grep -vE '^[0-9]+:[[:space:]]*#' || true)
[ -z "$hits" ] && ok "static: no token expansion in argv" || bad "static: token in argv at line(s) $(cut -d: -f1 <<<"$hits" | tr '\n' ' ')"

# 2. Behaviour: the real api() against a fake curl that records argv and stdin.
mkdir "$work/bin"
cat > "$work/bin/curl" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$CURL_LOG.argv"
cat > "$CURL_LOG.stdin"
EOF
chmod +x "$work/bin/curl"
funcs=$(sed -n '/^api() {/,/^}/p' "$S")
[ -n "$funcs" ] || bad "api() not found in $S"
sentinel="tok-7c094198-SENTINEL"
(
  eval "$funcs"
  TOKEN="$sentinel" HA_API="http://127.0.0.1:9" PATH="$work/bin:$PATH" CURL_LOG="$work/c" \
    api POST /api/config/core/check_config '{"a":1}' </dev/null
) || true
if [ ! -s "$work/c.argv" ]; then
  bad "behaviour: the fake curl never ran"
else
  grep -qx '/api/config/core/check_config' <(sed 's#^http://127.0.0.1:9##' "$work/c.argv") \
    && ok "behaviour: curl ran with the path (control)" || bad "behaviour: path missing from argv"
  grep -qF "$sentinel" "$work/c.argv" && bad "behaviour: the token is in curl's argv" || ok "behaviour: token absent from argv"
  grep -qxF "header = \"Authorization: Bearer $sentinel\"" "$work/c.stdin" 2>/dev/null \
    && ok "behaviour: the bearer header arrives on stdin" || bad "behaviour: no bearer header on stdin"
  grep -qx -- '-K' "$work/c.argv" && ok "behaviour: curl reads its config from -K -" || bad "behaviour: no -K in argv"
  grep -qx -- '{"a":1}' "$work/c.argv" && ok "behaviour: the JSON body still goes with -d" || bad "behaviour: body lost"
fi

# 3. Real curl: the header from the stdin config reaches a loopback listener (nothing leaves the host).
cat > "$work/srv.py" <<'EOF'
import http.server, sys
out = sys.argv[1]
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode()
        with open(out, "w") as f:
            f.write(f"{self.headers.get('Authorization')}\n{body}\n")
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(b'{"result":"valid"}')
    def log_message(self, *a): pass
s = http.server.HTTPServer(("127.0.0.1", 0), H)
s.timeout = 8
print(s.server_address[1], flush=True)
s.handle_request()
EOF
if command -v curl >/dev/null && command -v python3 >/dev/null; then
  coproc SRV { python3 -B "$work/srv.py" "$work/seen"; }
  read -r -t 5 port <&"${SRV[0]}"
  # Loopback only: no proxy, whatever the environment says (no_live_hosts.sh sets a dead one).
  real=$( eval "$funcs"; unset http_proxy HTTP_PROXY https_proxy HTTPS_PROXY all_proxy ALL_PROXY
          NO_PROXY='*' no_proxy='*' TOKEN="$sentinel" HA_API="http://127.0.0.1:$port" api POST /api/x '{"a":1}' 2>&1 ) || true
  wait "$SRV_PID" 2>/dev/null
  [ "$(sed -n 1p "$work/seen" 2>/dev/null)" = "Bearer $sentinel" ] && [ "$(sed -n 2p "$work/seen")" = '{"a":1}' ] \
    && grep -q valid <<<"$real" \
    && ok "real curl: the header and body arrive, the reply comes back" || bad "real curl: header/body/reply wrong"
else
  bad "real curl: curl or python3 missing"
fi
exit $fail
