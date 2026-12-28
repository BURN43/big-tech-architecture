#!/bin/bash
# Static check for unencrypted service-to-service traffic in Kubernetes/mesh files (read only, no network).
# Usage: mesh-plaintext.sh DIRECTORY   |   without argument: selftest against fixtures/mesh_bad and mesh_good
D="$(cd "$(dirname "$0")" && pwd)"
scan(){ local dir=$1 F=0 f
  f=$(grep -rlE "kind: *(Deployment|StatefulSet|DaemonSet|PeerAuthentication|Service|ConfigMap)" --include=*.y*ml "$dir" 2>/dev/null)
  [ -z "$f" ] && { echo "  unclear: no Kubernetes files in $dir"; return 2; }
  mesh=$(grep -rlE "PeerAuthentication|linkerd.io/inject|istio-injection|istio.io/dataplane-mode|sidecar.istio.io/inject" --include=*.y*ml "$dir")
  if [ -z "$mesh" ]; then echo "  unclear: no mesh reference found (no mesh, or setting outside this directory); checking plaintext URLs only"; fi
  hit(){ local o; o=$(grep -rnE "$1" ${3:---include=*.y*ml} "$dir"); [ -n "$o" ] && { echo "$o" | sed "s|^|  $2: |"; F=1; }; }
  hit "mode: *(PERMISSIVE|DISABLE)" "GAP mTLS not enforced"
  hit "sidecar.istio.io/inject: *\"?false|linkerd.io/inject: *\"?disabled|config.linkerd.io/skip-(in|out)bound-ports" "GAP service taken out of the mesh"
  hit "sslmode=(disable|allow|prefer)|ssl: *false|rejectUnauthorized: *false" "GAP database TLS off or not verified" "-I"
  if [ -n "$mesh" ] && ! grep -rqE "mode: *STRICT" --include=*.y*ml "$dir"; then echo "  GAP: mesh present, but no PeerAuthentication with mode: STRICT"; F=1; fi
  o=$(grep -rnE "http://[a-z0-9.-]+\.(svc|svc\.cluster\.local)" --include=*.y*ml "$dir"); [ -n "$o" ] && echo "$o" | sed "s|^|  Note (gap only without STRICT mesh): |"
  return $F
}
if [ -n "$1" ]; then scan "$1"; r=$?; [ $r = 0 ] && echo "RESULT: ok" || { [ $r = 2 ] && echo "RESULT: unclear" || echo "RESULT: gap"; }; exit $r; fi
echo "bad:";  scan $D/fixtures/mesh_bad;  b=$?
echo "good:"; scan $D/fixtures/mesh_good; g=$?
[ $b = 1 ] && [ $g = 0 ] && echo "RESULT: ok (selftest: bad detected, good passes)" || { echo "RESULT: gap (selftest failed)"; exit 1; }
