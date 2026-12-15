#!/bin/sh
# helm test: is the identity provider safe to use with openCG? (add-helm-chart, design D9)
# Needs ISSUER and MCP_URL. Prints names and status codes only, never a token.
set -u
fail=0
bad() { echo "FAIL $1"; fail=1; }
body="$(mktemp)"

code="$(curl -sS -o "$body" -w '%{http_code}' "$ISSUER/.well-known/openid-configuration")" || code=000
if [ "$code" != 200 ]; then
  bad "discovery: $code"
else
  seen="$(sed -n 's/.*"issuer" *: *"\([^"]*\)".*/\1/p' "$body" | head -n1)"
  [ "$seen" = "$ISSUER" ] && echo "ok discovery issuer matches" || bad "discovery: issuer differs from oidc.issuer"
  reg="$(sed -n 's/.*"registration_endpoint" *: *"\([^"]*\)".*/\1/p' "$body" | head -n1)"
  if [ -z "$reg" ]; then
    echo "ok no registration endpoint"
  else
    rcode="$(curl -sS -o "$body" -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
      -d '{"client_name":"opencg-helm-test","redirect_uris":["https://invalid.example/cb"]}' "$reg")" || rcode=000
    if [ "$rcode" = 201 ]; then
      uri="$(sed -n 's/.*"registration_client_uri" *: *"\([^"]*\)".*/\1/p' "$body" | head -n1)"
      tok="$(sed -n 's/.*"registration_access_token" *: *"\([^"]*\)".*/\1/p' "$body" | head -n1)"
      [ -n "$uri" ] && curl -sS -o /dev/null -X DELETE -H "Authorization: Bearer $tok" "$uri"
      bad "anonymous registration accepted at $reg (status 201); the test client was deleted"
    else
      echo "ok anonymous registration refused (status $rcode)"
    fi
  fi
fi

code="$(curl -sS -o /dev/null -w '%{http_code}' "$MCP_URL/healthz")" || code=000
[ "$code" = 200 ] && echo "ok mcp healthz" || bad "mcp healthz: $code"
code="$(curl -sS -o "$body" -w '%{http_code}' "$MCP_URL/.well-known/oauth-protected-resource")" || code=000
if [ "$code" != 200 ]; then
  bad "protected-resource metadata: $code"
else
  list="$(tr -d ' \n' < "$body" | sed -n 's/.*"authorization_servers":\[\([^]]*\)\].*/\1/p')"
  [ "$list" = "\"$ISSUER\"" ] && echo "ok metadata lists only the issuer" || bad "metadata authorization_servers is not exactly oidc.issuer"
fi
exit "$fail"
