#!/usr/bin/env bash
# Builds the package a customer installs: release/rootline-VERSION.zip. Needs Docker, zip and gzip.
#   ./release.sh            the version in the VERSION file
#   ./release.sh 1.2.0      another version
# DOCKER_BUILD_ARGS is passed on to `docker build`.
set -euo pipefail
cd "$(dirname "$0")"
V=${1:-$(cat VERSION)}
[[ $V =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "The version must look like 1.2.0" >&2; exit 1; }
OUT=${RELEASE_DIR:-release}; NAME=rootline-$V; DIR=$OUT/$NAME; PLATFORM=linux/amd64
rm -rf "$DIR" "$DIR.zip"; mkdir -p "$DIR"
# shellcheck disable=SC2086
docker build ${DOCKER_BUILD_ARGS:-} --platform $PLATFORM --target app --build-arg VERSION="$V" -t "rootline-app:$V" .
# The database and web server are packed too, under the same version, so an update or a rollback changes all three together.
for x in db=postgres:16-alpine web=caddy:2-alpine; do
  [ -n "${SKIP_PULL:-}" ] || docker pull -q --platform $PLATFORM "${x#*=}"
  docker tag "${x#*=}" "rootline-${x%%=*}:$V"
done
docker save --platform $PLATFORM "rootline-app:$V" "rootline-db:$V" "rootline-web:$V" | gzip > "$DIR/images.tar.gz"
cp deploy/{install.sh,rootline.sh,backup.sh,Install.cmd,rootline.cmd,rootline.ps1} "$DIR/"
sed "s/@VERSION@/$V/g" deploy/compose.yml > "$DIR/compose.yml"
sed "s/@VERSION@/$V/g" deploy/GUIDE.md > "$DIR/GUIDE.md"
echo "$V" > "$DIR/VERSION"
chmod 755 "$DIR"/*.sh
(cd "$DIR" && sha256sum -- *[!S] > SHA256SUMS)
(cd "$OUT" && zip -qr "$NAME.zip" "$NAME" && sha256sum "$NAME.zip" > "$NAME.zip.sha256")
rm -rf "$DIR"
echo "Ready: $OUT/$NAME.zip ($(du -h "$OUT/$NAME.zip" | cut -f1))"
