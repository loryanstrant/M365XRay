#!/bin/sh
# Says whether a version tag is the newest, so an older tag that is rebuilt
# never takes the floating image tags or GitHub's "Latest" from a newer one.
#
#   git ls-remote --tags --refs origin 'v*' | sed 's#.*refs/tags/##' \
#     | release/tag-rank.sh v0.6.1
#
# Reads every version tag on stdin (one per line) and prints two lines in the
# GITHUB_OUTPUT format:
#   latest=true|false   this tag is the newest vX.Y.Z of all
#   series=true|false   this tag is the newest vX.Y.Z of its X.Y series
# Tags that are not plain vX.Y.Z are ignored. The tag itself always counts,
# even if it is missing from the list.
set -eu

tag="$1"
tags="$( { cat; printf '%s\n' "$tag"; } | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sort -V -u)"
series_prefix="${tag%.*}."

newest="$(printf '%s\n' "$tags" | tail -n 1)"
newest_in_series="$(printf '%s\n' "$tags" | awk -v p="$series_prefix" 'index($0, p) == 1' | tail -n 1)"

if [ "$tag" = "$newest" ]; then echo "latest=true"; else echo "latest=false"; fi
if [ "$tag" = "$newest_in_series" ]; then echo "series=true"; else echo "series=false"; fi
