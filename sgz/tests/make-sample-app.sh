#!/usr/bin/bash
# Build a minimal, store-ready Flatpak bundle without flatpak-builder.
# usage: make-sample-app.sh OUTDIR APP_ID VERSION [flatpak build-finish args...]
# Needs org.freedesktop.Sdk and org.freedesktop.Platform 25.08 installed.
set -euo pipefail
out=$1 id=$2 version=$3; shift 3
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
d=$work/build
flatpak build-init "$d" "$id" org.freedesktop.Sdk org.freedesktop.Platform 25.08 >/dev/null
f=$d/files
mkdir -p "$f/bin" "$f/share/metainfo" "$f/share/applications" "$f/share/icons/hicolor/scalable/apps"
printf '#!/bin/sh\necho "hello from %s %s"\n' "$id" "$version" > "$f/bin/hello"; chmod +x "$f/bin/hello"
printf '[Desktop Entry]\nType=Application\nName=Hello Godz\nExec=hello\nIcon=%s\nCategories=Utility;\n' "$id" > "$f/share/applications/$id.desktop"
printf '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><circle cx="32" cy="32" r="30" fill="#f5c542"/></svg>\n' > "$f/share/icons/hicolor/scalable/apps/$id.svg"
cat > "$f/share/metainfo/$id.metainfo.xml" <<XML
<?xml version="1.0" encoding="UTF-8"?>
<component type="desktop-application">
  <id>$id</id>
  <name>Hello Godz</name>
  <summary>A sample ServerGodz app</summary>
  <metadata_license>CC0-1.0</metadata_license>
  <project_license>MIT</project_license>
  <description><p>Used by the ServerGodz marketplace tests.</p></description>
  <launchable type="desktop-id">$id.desktop</launchable>
  <releases><release version="$version" date="2026-12-01"/></releases>
</component>
XML
appstreamcli compose --origin="$id" --image-format=png --prefix=/ --result-root="$f" --data-dir="$f/share/app-info/xmls" --icons-dir="$f/share/app-info/icons/flatpak" "$f" >/dev/null 2>&1
flatpak build-finish "$d" --command=hello "$@" >/dev/null
flatpak build-export "$work/repo" "$d" stable >/dev/null
mkdir -p "$out"
flatpak build-bundle "$work/repo" "$out/$id-$version.flatpak" "$id" stable >/dev/null
echo "$out/$id-$version.flatpak"
