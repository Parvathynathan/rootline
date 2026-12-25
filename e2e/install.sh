#!/usr/bin/env bash
# The whole life of a customer installation, against real packages. Needs root, Docker, zip, unzip, curl and jq. About five minutes.
#   sudo e2e/install.sh release/rootline-1.0.0.zip            the Linux commands
#   sudo PWSH=pwsh e2e/install.sh release/rootline-1.0.0.zip  the Windows commands, in PowerShell
# It uses its own folder, ports and Docker project, and removes them at the end.
set -euo pipefail
ZIP=$(readlink -f "$1"); P=${PORT_BASE:-18}; TAG=${PWSH:+ps}; TAG=${TAG:-sh}
W=$(mktemp -d); export ROOTLINE_HOME=$W/home ROOTLINE_PROJECT=rootline-test-$TAG ROOTLINE_WAIT=60
START=$SECONDS; ok() { printf 'ok %4ds  %s\n' $((SECONDS - START)) "$*"; }
bad() { echo "FAIL $*"; tail -30 "$W/out" 2>/dev/null; exit 1; }
finish() {
  docker ps -aq --filter "label=com.docker.compose.project=$ROOTLINE_PROJECT" | xargs -r docker rm -f >/dev/null
  docker volume rm "${ROOTLINE_PROJECT}_db" "${ROOTLINE_PROJECT}_web" >/dev/null 2>&1 || true
  docker network rm "${ROOTLINE_PROJECT}_private" "${ROOTLINE_PROJECT}_outside" >/dev/null 2>&1 || true
  rm -rf "$W"
}
trap finish EXIT
script() { if [ -n "${PWSH:-}" ]; then "$PWSH" -NoProfile -File "$1/rootline.ps1" "${@:2}"; else bash "$1/rootline.sh" "${@:2}"; fi; }
root() { if [ -n "${PWSH:-}" ]; then "$PWSH" -NoProfile -File "$ROOTLINE_HOME/rootline.ps1" "$@"; else "$ROOTLINE_HOME/rootline" "$@"; fi; }
passes() { "$@" >"$W/out" 2>&1 </dev/null || bad "$*"; }
fails() { local want=$1; shift; if "$@" >"$W/out" 2>&1 </dev/null; then bad "should have failed: $*"; fi; grep -qF -- "$want" "$W/out" || bad "no '$want' from: $*"; }
shows() { local want=$1; shift; passes "$@"; grep -qF -- "$want" "$W/out" || bad "no '$want' from: $*"; }
web() { curl -sS --noproxy '*' --cacert "$ROOTLINE_HOME/rootline-certificate.crt" --resolve "$NAME:$HTTPS:127.0.0.1" -b "$W/jar" -c "$W/jar" "$@"; }
sites() { web "https://$NAME:$HTTPS/api/sites" -H "X-Org-Id: $ORG" | jq -r '.[].name' | sort | paste -sd,; }
repack() { # NEW_VERSION EXTRA_DOCKERFILE: a later version made from the first one
  printf 'FROM rootline-app:%s\nUSER root\n%s\nENV ROOTLINE_VERSION=%s\nUSER platform\n' "$V" "$2" "$1" | docker build -q -t "rootline-app:$1" - >/dev/null
  docker tag "rootline-db:$V" "rootline-db:$1"; docker tag "rootline-web:$V" "rootline-web:$1"
  cp -R "$W/$V" "$W/$1"; sed -i "s/$V/$1/g" "$W/$1/compose.yml"; echo "$1" > "$W/$1/VERSION"
  docker save "rootline-app:$1" "rootline-db:$1" "rootline-web:$1" | gzip -1 > "$W/$1/images.tar.gz"
  (cd "$W/$1" && rm SHA256SUMS && sha256sum -- * > "$W/sums" && mv "$W/sums" SHA256SUMS)
}

unzip -q "$ZIP" -d "$W"; V=$(basename "$W"/rootline-* | cut -d- -f2); mv "$W/rootline-$V" "$W/$V"; NAME=plant-server.local
BASE=${V%.*}; NEXT=$BASE.$((${V##*.} + 1)); BROKEN=$BASE.$((${V##*.} + 2)); FIXED=$BASE.$((${V##*.} + 3))
echo "Testing $V with the $TAG commands"

# The customer image holds no trace of the demonstration
docker load -q -i "$W/$V/images.tar.gz" >/dev/null
docker run --rm "rootline-app:$V" sh -c 'ls simulator app/seed.py app/demo_manuals.py tests 2>/dev/null; [ "$(id -u)" != 0 ]' | grep . && bad "demonstration files are in the customer image"
docker run --rm -e ROOTLINE_DEMO_MODE=true -e ROOTLINE_SECRET_KEYS=x "rootline-app:$V" python -c 'import app.main' >"$W/out" 2>&1 && bad "demo mode is accepted in production"
docker run --rm "rootline-app:$V" python -m edge.gateway >"$W/out" 2>&1 || grep -q usage "$W/out" || bad "the edge gateway cannot start"
ok "customer image has no simulator, demo accounts or tests, and refuses demo mode"

cp -R "$W/$V" "$W/damaged"; echo x >> "$W/damaged/compose.yml"
fails "The package is damaged" script "$W/damaged" install --mode network --address "$NAME"
fails "not installed" script "$W/$V" status
fails "not a valid name" script "$W/$V" install --mode network --address "under_score"
ok "a damaged package and a bad address are refused"

# Other tests may use the usual ports, so take fixed ones
mkdir -p "$ROOTLINE_HOME/config"; HTTP=${P}080; HTTPS=${P}443
docker run --rm --user 0 -v "$ROOTLINE_HOME/config:/config" "rootline-app:$V" python -m app.configure /config --mode network --address "$NAME" --http-port "$HTTP" --https-port "$HTTPS" >/dev/null
shows "/setup#" script "$W/$V" install; LINK=$(grep -o 'https://.*/setup#.*' "$W/out")
ok "installed: ${LINK%%#*}#…"
[ "$(stat -c %a "$ROOTLINE_HOME/config/rootline.env")" = 600 ] || bad "the settings file is readable by others"
docker ps --filter "label=com.docker.compose.project=$ROOTLINE_PROJECT" --format '{{.Ports}}' | grep -E '(^|, )[^ ]*:[0-9]+->(5432|8000)' && bad "the database or application is reachable without HTTPS"
[ "$(curl -s --noproxy '*' -o /dev/null -w '%{redirect_url}' "http://127.0.0.1:$HTTP/app" -H "Host: $NAME:$HTTP")" = "https://$NAME:$HTTPS/app" ] || bad "http does not lead to https"
curl -s --noproxy '*' --resolve "$NAME:$HTTPS:127.0.0.1" "https://$NAME:$HTTPS/" >/dev/null && bad "the certificate should not be trusted without installing it"
web "https://$NAME:$HTTPS/api/meta" | jq -e '.needs_setup and (.demo_mode | not)' >/dev/null || bad "meta"
[[ $(curl -sk --noproxy '*' "https://127.0.0.1:$HTTPS/") == *"Open https://$NAME:$HTTPS instead"* ]] || bad "an unknown address gets no explanation"
ok "only HTTPS is open, plain HTTP leads to it, and the saved certificate is trusted"

setup() { web -o "$W/reply" -w '%{http_code}' "https://$NAME:$HTTPS/api/setup" -H 'Content-Type: application/json' -d "$(jq -n --arg c "$1" '{code: $c, organization: "Test Mills", name: "First Admin", email: "admin@mills.example.com", password: "correct horse battery"}')"; }
[ "$(setup wrong)" = 403 ] || bad "a wrong setup code works"
[ "$(setup "${LINK#*#}")" = 201 ] || bad "setup: $(cat "$W/reply")"
[ "$(setup "${LINK#*#}")" = 409 ] || bad "the setup link works twice"
grep -q "#HttpOnly.*TRUE" "$W/jar" || bad "the session cookie is not secure"
ORG=$(web "https://$NAME:$HTTPS/api/auth/me" | jq -r '.organizations[0].id'); [ "$(sites)" = "Main site" ] || bad "sites"
grep -q . <(web "https://$NAME:$HTTPS/api/live" -H "X-Org-Id: $ORG" -N -m 4 2>/dev/null) || bad "live updates do not arrive through the web server"
shows "Open Rootline at" root link; ok "setup page works once; signed in over HTTPS; live updates arrive"

add_site() { web -f -o /dev/null "https://$NAME:$HTTPS/api/sites" -H "X-Org-Id: $ORG" -H 'Content-Type: application/json' -d "{\"name\": \"$1\", \"timezone\": \"UTC\"}" || bad "add site"; }
# A stored secret proves that keys survive every move below
web -f -o /dev/null -X PUT "https://$NAME:$HTTPS/api/settings/ai" -H "X-Org-Id: $ORG" -H 'Content-Type: application/json' -d '{"provider": "openai_compatible", "model": "m", "base_url": "http://ai.example.com", "api_key": "sk-kept", "timeout_s": 60, "max_attempts": 1}' || bad "store a key"
secret() { docker exec "$(docker ps -qf "label=com.docker.compose.project=$ROOTLINE_PROJECT" -f label=com.docker.compose.service=app)" python -c "
from sqlalchemy import select
from app.db import session_scope; from app.models import Organization; from app.security import decrypt_json
with session_scope() as s: print(decrypt_json(s.scalar(select(Organization)).ai_secret))"; }
[[ $(secret) == *sk-kept* ]] || bad "secret: $(secret)"
add_site "Before update"
repack "$NEXT" ""
shows "$NEXT is running" script "$W/$NEXT" install
[ "$(sites)" = "Before update,Main site" ] || bad "data after update: $(sites)"
shows "Version $NEXT" root status; grep -q "before-$NEXT" "$W/out" || bad "no backup before the update"
fails "older version" script "$W/$V" install
ok "updated to $NEXT with a backup first; people stay signed in; an older package is refused"

add_site "Before broken update"
# This version changes the database, destroys data, and then cannot start
repack "$BROKEN" "RUN printf 'from alembic import op\nrevision = \"9999\"\ndown_revision = \"0002\"\ndef upgrade():\n    op.execute(\"DELETE FROM users\")\n    op.execute(\"DROP TABLE manual_pages\")\n' > migrations/versions/9999_bad.py && echo 'raise SystemExit(1)' > app/main.py"
fails "running version $NEXT again" script "$W/$BROKEN" install
[ "$(sites)" = "Before broken update,Before update,Main site" ] || bad "data after the broken update: $(sites)"
shows "Version $NEXT" root status; ok "a broken update went back to $NEXT by itself, with every record"

shows "Saved" root backup; NAME_B=$(grep -o '20[0-9-]*_[0-9]*_manual' "$W/out"); add_site "After backup"
fails "no backup called" root restore nonsense --yes; [ "$(sites | tr , '\n' | wc -l)" = 4 ] || bad "a failed restore changed data"
cp -R "$ROOTLINE_HOME/backups/$NAME_B" "$ROOTLINE_HOME/backups/20200101_damaged"; printf x >> "$ROOTLINE_HOME/backups/20200101_damaged/database.dump"
fails "damaged" root restore 20200101_damaged --yes; [ "$(sites | tr , '\n' | wc -l)" = 4 ] || bad "a damaged backup changed data"
passes root restore "$NAME_B" --yes
[ "$(sites)" = "Before broken update,Before update,Main site" ] || bad "data after restore: $(sites)"
ok "backup and restore; a damaged backup is refused and changes nothing"

# Another name for the server, and a new version straight after
shows "https://line-2.local:$HTTPS" root address --mode network --address line-2.local; OLD=$NAME; NAME=line-2.local
web "https://$NAME:$HTTPS/api/meta" >/dev/null || bad "new address"; NAME=$OLD
passes root address --mode network --address "$NAME"
repack "$FIXED" ""; passes script "$W/$FIXED" install; [ ! -d "$ROOTLINE_HOME/releases/$V" ] || bad "old versions pile up"
[ "$(sites)" = "Before broken update,Before update,Main site" ] || bad "data after the second update"
ok "address changed and changed back; updated to $FIXED; old versions cleaned up"

# The server is lost: a new one, its own passwords and keys, only the backup folder saved
passes root backup; LAST=$(grep -o '20[0-9-]*_[0-9]*_manual' "$W/out"); cp -R "$ROOTLINE_HOME/backups/$LAST" "$W/saved"; cp "$ROOTLINE_HOME/rootline-certificate.crt" "$W/old.crt"
passes root uninstall; docker volume rm "${ROOTLINE_PROJECT}_db" "${ROOTLINE_PROJECT}_web" >/dev/null; rm -rf "$ROOTLINE_HOME"; mkdir -p "$ROOTLINE_HOME"/{config,backups}
docker run --rm --user 0 -v "$ROOTLINE_HOME/config:/config" "rootline-app:$FIXED" python -m app.configure /config --mode network --address "$NAME" --http-port "$HTTP" --https-port "$HTTPS" >/dev/null
shows "/setup#" script "$W/$FIXED" install; cp -R "$W/saved" "$ROOTLINE_HOME/backups/$LAST"
passes root restore "$LAST" --yes; cmp -s "$W/old.crt" "$ROOTLINE_HOME/rootline-certificate.crt" || bad "computers would have to trust a new certificate"
[ "$(sites)" = "Before broken update,Before update,Main site" ] && [[ $(secret) == *sk-kept* ]] || bad "moving to a new server: $(sites) $(secret)"
ok "moved to a new server from the backup alone: data, stored keys, sign-ins and certificate"

passes root support; grep -lE "$(sed -n 's/^\(DB_PASSWORD\|ROOTLINE_SECRET_KEYS\)=//p' "$ROOTLINE_HOME/config/rootline.env" | tr ',' '\n' | paste -sd'|')" "$ROOTLINE_HOME"/support-*.txt && bad "the support file holds secrets"
passes root stop; passes root start; passes root restart; [[ $(web "https://$NAME:$HTTPS/api/health") == *ok* ]] || bad "restart"
ok "stop, start, restart, and a support file without secrets"
docker rmi "rootline-app:$NEXT" "rootline-app:$FIXED" "rootline-db:$NEXT" "rootline-db:$FIXED" "rootline-web:$NEXT" "rootline-web:$FIXED" >/dev/null 2>&1 || true
echo PASS
