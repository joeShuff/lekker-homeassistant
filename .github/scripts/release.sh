#!/usr/bin/env bash
# Releases the checked out commit of main. Run by .github/workflows/release.yml.
set -euo pipefail

manifest=custom_components/lekker/manifest.json
version=$(jq -er .version "$manifest")

if gh release view "v$version" > /dev/null 2>&1; then
  IFS=. read -r major minor patch <<< "$version"
  case "$BUMP" in
    major) version=$((major + 1)).0.0 ;;
    minor) version=$major.$((minor + 1)).0 ;;
    patch) version=$major.$minor.$((patch + 1)) ;;
    *) echo "Unknown bump: $BUMP" >&2; exit 1 ;;
  esac
  sed -i "s/\"version\": \".*\"/\"version\": \"$version\"/" "$manifest"
  git config user.name "github-actions[bot]"
  git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
  git commit -m "Version $version" "$manifest"
  # Refused if main has moved on since the tests ran, so nothing untested is released.
  git push origin HEAD:main
fi

gh release create "v$version" --target "$(git rev-parse HEAD)" --title "v$version" --latest \
  --notes "${SUMMARY:-}" --generate-notes
echo "Released v$version" >> "$GITHUB_STEP_SUMMARY"
