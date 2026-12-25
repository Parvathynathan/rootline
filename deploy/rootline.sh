#!/usr/bin/env bash
# Installs, updates and looks after Rootline on a Linux server.
set -euo pipefail

usage() { cat <<'T'
rootline install          Install, or update when a newer package is unpacked (run it from the package)
rootline status           Is everything running, which version, when was the last backup
rootline link             Show the address, and the setup link if setup is not finished
rootline address          Change the name or address people use
rootline backup           Make a backup now
rootline backups          List the backups
rootline restore NAME     Go back to a backup
rootline password EMAIL   Set a new password for someone who is locked out
rootline restart | stop | start
rootline support          Collect logs in one file to send to your supplier
rootline uninstall        Stop and remove the program. Data and backups stay.
T
}
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
HOME_DIR=${ROOTLINE_HOME:-/opt/rootline}
say() { printf '%s\n' "$@"; }
die() { printf '\n%s\n' "$*" >&2; exit 1; }
current() { cat "$HOME_DIR/current" 2>/dev/null || true; }
setting() { sed -n "s/^$1=//p" "$HOME_DIR/config/rootline.env" | tail -1; }
compose() { compose_for "$(current)" "$@"; }
compose_for() { local v=$1; shift; docker compose --project-directory "$HOME_DIR" --env-file "$HOME_DIR/config/rootline.env" -f "$HOME_DIR/releases/$v/compose.yml" "$@"; }
backup_tool() { local v=$1; shift; compose_for "$v" --progress quiet run --rm -T backup "$@"; }
up() { compose_for "$1" up -d --remove-orphans --wait --wait-timeout "${ROOTLINE_WAIT:-600}"; }
busy() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

need_docker() {
  command -v docker >/dev/null || die "Docker is not installed. Follow https://docs.docker.com/engine/install/ and run this again."
  docker info >/dev/null 2>&1 || die "Docker is not running. Start it with: systemctl enable --now docker"
  [[ $(docker compose up --help 2>/dev/null) == *wait-timeout* ]] || die "The Docker Compose plugin is missing or too old. Install the docker-compose-plugin package."
}

save_certificate() {
  rm -f "$HOME_DIR/rootline-certificate.crt"
  [ "$(setting ROOTLINE_ACCESS)" != network ] || compose cp web:/data/caddy/pki/authorities/local/root.crt "$HOME_DIR/rootline-certificate.crt" >/dev/null 2>&1
}

link() {
  local url; url=$(setting ROOTLINE_URL)
  if [ "$(compose exec -T app python -m app.workspace status)" = setup-needed ]; then
    say "" "Last step. Open this link in a browser and create the administrator account:" "" "  $url/setup#$(setting ROOTLINE_SETUP_CODE)" "" "Do not share the link. It stops working once the account exists."
  else
    say "" "Open Rootline at:  $url"
  fi
  [ "$(setting ROOTLINE_ACCESS)" != network ] || say "" "Browsers warn about the connection until a computer trusts this server's certificate." "Install this file on each computer that will use Rootline (the guide shows how):" "  $HOME_DIR/rootline-certificate.crt"
}

configure() { # leftover arguments, such as --mode and --address, go to the questions
  local v=$1 tty=() http=80 https=443 ip; shift
  if [ -f "$HOME_DIR/config/rootline.env" ]; then
    http=$(setting HTTP_PORT); https=$(setting HTTPS_PORT)
  elif busy 80 || busy 443; then
    http=8080; https=8443
    if busy 8080 || busy 8443; then die "Ports 80 or 443, and 8080 or 8443, are used by other programs on this server. Free one pair and try again."; fi
    say "Another program on this server uses port 80 or 443, so Rootline will use $https."
  fi
  [ ! -t 0 ] || tty=(-t)
  ip=$(ip -4 route get 192.0.2.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p') || true
  [ -n "$ip" ] || ip=$(hostname -I 2>/dev/null | awk '{ print $1 }') || true
  docker run --rm -i "${tty[@]}" --network none --user 0 -v "$HOME_DIR/config:/config:z" "rootline-app:$v" \
    python -m app.configure /config --suggest "$(hostname),${ip:-}" --http-port "$http" --https-port "$https" "$@"
}

restart_old() { say "Starting version $1 again."; up "$1" >/dev/null 2>&1 || die "Version $1 did not start either. Run 'rootline support' and contact your supplier. Your backups are in $HOME_DIR/backups."; }

install() {
  local new old name
  [ -f "$HERE/images.tar.gz" ] || die "Run this from the unpacked Rootline package:  sudo ./install.sh"
  new=$(cat "$HERE/VERSION"); old=$(current)
  if [ -n "$old" ] && [ "$old" != "$new" ] && [ "$(printf '%s\n' "$old" "$new" | sort -V | tail -1)" = "$old" ]; then
    die "Version $old is installed, and this package is the older version $new. Nothing was changed."
  fi
  say "Checking the package..."
  (cd "$HERE" && sha256sum --quiet -c SHA256SUMS) || die "The package is damaged. Download or copy it again. Nothing was changed."
  say "Loading version $new. This takes a few minutes..."
  docker load -q -i "$HERE/images.tar.gz" >/dev/null || die "Docker could not load the program. Check that the disk has at least 5 GB free. Nothing was changed."
  mkdir -p "$HOME_DIR"/{config,backups,releases}
  chmod 700 "$HOME_DIR/config" "$HOME_DIR/backups"
  rm -rf "$HOME_DIR/releases/$new"; mkdir "$HOME_DIR/releases/$new"
  cp "$HERE/compose.yml" "$HERE/backup.sh" "$HOME_DIR/releases/$new/"

  if [ -z "$old" ]; then
    [ -f "$HOME_DIR/config/rootline.env" ] || configure "$new" "$@"
    say "Starting. The first start can take a minute..."
    if ! up "$new" >"$HOME_DIR/install.log" 2>&1; then
      tail -5 "$HOME_DIR/install.log" >&2
      die "Rootline did not start. The full messages are in $HOME_DIR/install.log. After fixing the cause, run the installer again."
    fi
  elif [ "$old" = "$new" ]; then
    say "Version $new is already installed. Starting it again..."
    up "$new" >/dev/null
  else
    say "Updating from $old to $new. Rootline is unavailable for a few minutes, and its data is backed up first."
    compose_for "$old" stop app web >/dev/null 2>&1
    if ! name=$(backup_tool "$old" now "before-$new" 2>"$HOME_DIR/update.log" | tail -1) || [ -z "$name" ]; then
      restart_old "$old"; die "The backup failed, so the update was not started. See $HOME_DIR/update.log."
    fi
    if ! up "$new" >>"$HOME_DIR/update.log" 2>&1; then
      say "Version $new did not start. Going back to $old."
      compose_for "$new" logs --no-color --tail 500 >>"$HOME_DIR/update.log" 2>&1 || true
      compose_for "$new" stop app web backup >/dev/null 2>&1 || true
      backup_tool "$old" restore "$name" >>"$HOME_DIR/update.log" 2>&1 || die "The data could not be put back automatically. The backup $name is safe. Run 'rootline support' and contact your supplier."
      restart_old "$old"
      rm -rf "$HOME_DIR/releases/$new"
      die "The update to $new failed. Rootline is running version $old again, with all its data. Send $HOME_DIR/update.log to your supplier."
    fi
  fi
  printf '%s\n' "$new" > "$HOME_DIR/current"
  cp "$HERE/rootline.sh" "$HOME_DIR/rootline.new" && chmod 755 "$HOME_DIR/rootline.new" && mv "$HOME_DIR/rootline.new" "$HOME_DIR/rootline"
  [ -n "${ROOTLINE_HOME:-}" ] || ln -sf "$HOME_DIR/rootline" /usr/local/bin/rootline
  if [ -n "$old" ] && [ "$old" != "$new" ]; then clean "$new" "$old"; fi
  save_certificate
  say "" "Rootline $new is running."
  link
}

clean() { # keep the running version and the one before it
  local d v
  for d in "$HOME_DIR"/releases/*/; do
    v=$(basename "$d"); [ "$v" != "$1" ] && [ "$v" != "$2" ] || continue
    docker rmi "rootline-app:$v" "rootline-db:$v" "rootline-web:$v" >/dev/null 2>&1 || true
    rm -rf "$d"
  done
}

restore() {
  local name=${1:-} yes
  [ -n "$name" ] || die "Which backup? Run 'rootline backups' to see their names."
  if [ "${2:-}" != --yes ]; then
    say "This replaces everything in Rootline with the backup $name. What is there now is backed up first."
    read -rp "Type yes to continue: " yes; [ "$yes" = yes ] || die "Nothing was changed."
  fi
  compose stop app web >/dev/null 2>&1
  if ! backup_tool "$(current)" now before-restore >/dev/null; then up "$(current)" >/dev/null 2>&1; die "The present data could not be backed up, so nothing was changed."; fi
  if ! backup_tool "$(current)" restore "$name"; then up "$(current)" >/dev/null 2>&1; die "Rootline is running again with the data it had."; fi
  up "$(current)" >/dev/null 2>&1 || die "The backup is loaded, but Rootline did not start. Run 'rootline support'."
  save_certificate
  say "Rootline is running again."
}

status() {
  say "Version $(current) at $(setting ROOTLINE_URL)" ""
  compose ps --format 'table {{.Service}}\t{{.Status}}'
  say "" "Latest backups:"
  backup_tool "$(current)" list | sed -n '1,3s/^/  /p'
  say "" "Disk: $(df -h "$HOME_DIR" | awk 'NR == 2 { print $4 " free of " $2 }')"
}

support() {
  local out; out="$HOME_DIR/support-$(date +%Y%m%d-%H%M).txt"
  { date; uname -a; docker version; status; compose logs --no-color --tail 3000; cat "$HOME_DIR/update.log" 2>/dev/null || true; } >"$out" 2>&1 || true
  say "Saved $out" "It holds program logs, not passwords. Device names and addresses can appear in it."
}

cmd=${1:-help}; [ $# -eq 0 ] || shift
case "$cmd" in help|-h|--help) usage; exit ;; esac
[ "$(id -u)" = 0 ] || die "Run this with sudo."
need_docker
exec 9>"/tmp/.rootline-$(printf '%s' "$HOME_DIR" | cksum | cut -d' ' -f1).lock"; flock -n 9 || die "Another rootline command is still running."
[ "$cmd" = install ] || [ -n "$(current)" ] || die "Rootline is not installed yet."
case "$cmd" in
  install) install "$@" ;;
  status) status ;;
  link) link ;;
  address) configure "$(current)" "$@"; compose up -d --force-recreate --wait web >/dev/null 2>&1 || die "The web server did not start. Run 'rootline support'."; save_certificate; link ;;
  backup) name=$(backup_tool "$(current)" now) || die "The backup failed. Check that the disk is not full."
    folder=$(setting BACKUP_FOLDER); say "Saved $name in ${folder:-$HOME_DIR/backups}" ;;
  backups) backup_tool "$(current)" list ;;
  restore) restore "$@" ;;
  password) [ -n "${1:-}" ] || die "Whose password? Give their email address."; compose exec app python -m app.workspace password "$1" ;;
  restart) compose up -d --force-recreate --wait app web >/dev/null 2>&1 || die "Rootline did not start. Check your last change in $HOME_DIR/config, or run 'rootline support'."; say "Rootline is running." ;;
  stop) compose stop >/dev/null 2>&1; say "Stopped. Machines are not being watched until you run 'rootline start'." ;;
  start) up "$(current)" >/dev/null 2>&1 || die "Rootline did not start. Run 'rootline support'."; say "Rootline is running." ;;
  support) support ;;
  uninstall) compose down >/dev/null 2>&1; rm -f /usr/local/bin/rootline; say "Removed. Your data is still here. To install again, run the installer from a package." ;;
  *) usage; exit 1 ;;
esac
