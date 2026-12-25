#!/bin/sh
# Backups of the database, the settings (with their keys) and the HTTPS certificate authority. Runs inside a container.
#   backup.sh schedule | now [LABEL] | list | restore NAME
set -eu
umask 077
AUTHORITY=caddy/pki/authorities/local
fail() { echo "$1" >&2; exit 1; }
setting() { sed -n "s/^$1=//p" "$2" | tail -1; }

now() { # everything is written under a temporary name first, so a listed backup is always a complete one
  name=$(date -u +%Y-%m-%d_%H%M%S)${1:+_$1}
  tmp="/backups/.unfinished-$name"
  find /backups -maxdepth 1 -name '.unfinished-*' -mmin +1440 -exec rm -rf {} +
  mkdir "$tmp"
  pg_dump -Fc -f "$tmp/database.dump" rootline
  pg_restore --list "$tmp/database.dump" >/dev/null
  cp /config/rootline.env "$tmp/rootline.env"
  if [ -d "/web/$AUTHORITY" ]; then mkdir "$tmp/authority" && cp "/web/$AUTHORITY"/* "$tmp/authority/"; fi
  echo "$RELEASE" > "$tmp/VERSION"
  (cd "$tmp" && find . -type f ! -name SHA256SUMS -exec sha256sum {} + > SHA256SUMS)
  sync
  mv "$tmp" "/backups/$name"
  echo "$name"
}

prune() { # $1 pattern, $2 how many to keep
  find /backups -maxdepth 1 -type d -name "$1" | sort -r | tail -n +"$(($2 + 1))" | while read -r d; do rm -rf "$d"; done
}

newer() { # is version $1 later than $2?
  awk -v a="$1" -v b="$2" 'BEGIN { split(a, x, "."); split(b, y, "."); for (i = 1; i <= 3; i++) if (x[i] + 0 != y[i] + 0) exit !(x[i] + 0 > y[i] + 0); exit 1 }'
}

restore() {
  from="/backups/$1"
  case "$1" in */*|.*|"") fail "Give the name of a backup, as shown by 'rootline backups'." ;; esac
  [ -f "$from/database.dump" ] || fail "There is no backup called $1."
  (cd "$from" && sha256sum -c SHA256SUMS >/dev/null 2>&1) || fail "This backup is damaged: its files do not match their checksums. Nothing was changed."
  if newer "$(cat "$from/VERSION")" "$RELEASE"; then fail "This backup is from version $(cat "$from/VERSION"), which is newer than the installed $RELEASE. Install that version first."; fi
  # Load beside the live database and swap at the end, so a failure leaves the live one as it was.
  psql -q -d postgres -c 'DROP DATABASE IF EXISTS rootline_restoring' 2>/dev/null
  createdb rootline_restoring
  if ! pg_restore --exit-on-error --no-owner -d rootline_restoring "$from/database.dump"; then
    dropdb rootline_restoring
    fail "The backup could not be loaded. Nothing was changed."
  fi
  psql -q -v ON_ERROR_STOP=1 -d postgres -c 'DROP DATABASE rootline WITH (FORCE)' -c 'ALTER DATABASE rootline_restoring RENAME TO rootline'
  # Stored passwords are encrypted. Add the backup's keys after this installation's own, so both can be read.
  keys=$(setting ROOTLINE_SECRET_KEYS /config/rootline.env)
  for k in $(setting ROOTLINE_SECRET_KEYS "$from/rootline.env" | tr ',' ' '); do
    case ",$keys," in *",$k,"*) ;; *) keys="$keys,$k" ;; esac
  done
  awk -v k="$keys" '/^ROOTLINE_SECRET_KEYS=/ { print "ROOTLINE_SECRET_KEYS=" k; next } { print }' /config/rootline.env > /tmp/env
  cat /tmp/env > /config/rootline.env
  # The same certificate authority means computers that trusted it before still do.
  if [ -d "$from/authority" ] && ! cmp -s "$from/authority/root.crt" "/web/$AUTHORITY/root.crt"; then
    rm -rf "/web/$AUTHORITY" /web/caddy/certificates/local
    mkdir -p "/web/$AUTHORITY"
    cp "$from/authority"/* "/web/$AUTHORITY/"
  fi
  echo "Restored $1."
}

case "${1:-}" in
  now) now "${2:-manual}" ;;
  list) find /backups -maxdepth 1 -type d -name '20*' | sort -r | while read -r d; do echo "$(basename "$d")  $(du -sh "$d" | cut -f1)  version $(cat "$d/VERSION")"; done ;;
  restore) restore "${2:-}" ;;
  schedule) # one a day, counted from the last one, so a server that is off at night still gets them
    while true; do
      if [ -z "$(find /backups -maxdepth 1 -type d -name '20*_daily' -mmin -1435)" ]; then
        if name=$(sh "$0" now daily); then  # its own process, so any failing step stops it
          echo "Daily backup: $name"
          prune '20*_daily' "$BACKUP_KEEP"
          prune '20*_before-*' 3
        else
          echo "The daily backup FAILED. It will be tried again in 10 minutes." >&2
        fi
      fi
      sleep 600 & wait $!
    done ;;
  *) fail "usage: backup.sh schedule | now [LABEL] | list | restore NAME" ;;
esac
