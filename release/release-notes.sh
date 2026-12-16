#!/bin/sh
# Prints the GitHub release notes for one version:
#
#   release/release-notes.sh 0.6.1 ghcr.io/owner [CHANGELOG.md]
#
# The notes are that version's section of the changelog (everything between
# "## <version>" and the next "## " heading), followed by the two image
# references. A version with no changelog section still gets notes: a short
# line pointing at the changelog, so a release is never blocked on its notes.
set -eu

version="$1"
registry="$2"
changelog="${3:-CHANGELOG.md}"

section="$(awk -v v="$version" '
  /^## / {
    if (found) exit
    if ($0 == "## " v || index($0, "## " v " ") == 1) { found = 1; next }
  }
  found { print }
' "$changelog" | sed -e '/./,$!d')"

if [ -n "$(printf '%s' "$section" | tr -d '[:space:]')" ]; then
  # $(...) has already dropped the trailing blank lines.
  printf '%s\n' "$section"
else
  printf 'See CHANGELOG.md for what changed in %s.\n' "$version"
fi

cat <<EOF

## Container images

- \`${registry}/m365-xray-api:${version}\`
- \`${registry}/m365-xray-worker:${version}\`
EOF
