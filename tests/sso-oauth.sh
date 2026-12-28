#!/bin/bash
# SSO/OAuth client flow and session test. Only against local test servers! Usage: sso-oauth.sh BASE_URL
# Paths can be set via environment: LOGIN=/login AUTHZ=/idp/authorize CALLBACK=/callback LOGOUT=/logout ME=/api/me CODE=c1 REDIRECT_OK=http://app.test/cb
# Expected: state random and checked, redirect_uri exact, new session ID after login, cookie flags, logout invalidates the session.
B="$1"; LOGIN=${LOGIN:-/login}; AUTHZ=${AUTHZ:-/idp/authorize}; CB=${CALLBACK:-/callback}; LOGOUT=${LOGOUT:-/logout}; ME=${ME:-/api/me}; CODE=${CODE:-c1}; OK=${REDIRECT_OK:-http://app.test/cb}; fail=0
curl -s -o /dev/null -m 10 "$B/" || { echo "RESULT: unclear ($B does not answer)"; exit 2; }
hdr(){ tr -d '\r' | grep -i "^$1:" | head -1 | cut -d' ' -f2-; }
bad(){ echo "  GAP: $1"; fail=1; }
l1=$(curl -si "$B$LOGIN"); l2=$(curl -si "$B$LOGIN")
s1=$(echo "$l1" | hdr location | sed -n 's/.*[?&]state=\([^&]*\).*/\1/p'); s2=$(echo "$l2" | hdr location | sed -n 's/.*[?&]state=\([^&]*\).*/\1/p')
echo "1 state: '$s1' / '$s2'"; { [ -z "$s1" ] || [ "$s1" = "$s2" ]; } && bad "state is missing or not random (login CSRF)"
for evil in "http://evil.test/cb" "http://app.test.evil.test/cb"; do
  c=$(curl -s -o /dev/null -w '%{http_code}|%{redirect_url}' "$B$AUTHZ?client_id=app&state=x&redirect_uri=$evil")
  echo "2 redirect_uri $evil -> $c"; case "$c" in 30*"|$evil"*) bad "foreign redirect_uri is accepted (code theft)";; esac
done
c=$(curl -s -o /dev/null -w '%{http_code}' -H "Cookie: oauth_state=$s1" "$B$CB?code=$CODE&state=forged")
echo "3 Callback with wrong state: $c"; [ "$c" = 200 ] && bad "wrong state is accepted"
r=$(curl -si -H "Cookie: oauth_state=$s1; sid=attacker123" "$B$CB?code=$CODE&state=$s1"); sc=$(echo "$r" | tr -d '\r' | grep -i '^set-cookie: sid=' | head -1)
sid=$(echo "$sc" | sed -n 's/.*sid=\([^;]*\).*/\1/p'); echo "4 Login with a preset session ID: new ID '$sid'"
[ "$sid" = "attacker123" ] && bad "session ID is not renewed after login (session fixation)"
[ -z "$sid" ] && echo "  UNCLEAR: no login cookie received (check flow/paths)" && fail=1
for f in HttpOnly SameSite Secure; do echo "$sc" | grep -qi "$f" || bad "session cookie without $f"; done
if [ -n "$sid" ]; then
  a=$(curl -s -o /dev/null -w '%{http_code}' -H "Cookie: sid=$sid" "$B$ME"); curl -s -o /dev/null -X POST -H "Cookie: sid=$sid" "$B$LOGOUT"
  b=$(curl -s -o /dev/null -w '%{http_code}' -H "Cookie: sid=$sid" "$B$ME"); echo "5 Session before logout: $a, with the old cookie after logout: $b"
  [ "$a" != 200 ] && echo "  UNCLEAR: session was not valid before" && fail=1
  [ "$b" = 200 ] && bad "session still valid on the server after logout"
fi
[ $fail = 0 ] && echo "RESULT: ok (as far as measured)" || echo "RESULT: gap"; exit $fail
