#!/bin/bash
# Builds dist/reel-<version>.tar.gz, the release asset mise's github backend installs:
# bin/reel at the top, with the package, templates and skill next to it.
set -euo pipefail
cd "$(dirname "$0")/.."
version=$(python3 -c 'import reel; print(reel.__version__)')
staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT
mkdir -p "$staging/reel-$version"
cp -R bin reel skills LICENSE README.md "$staging/reel-$version/"
find "$staging" -name '__pycache__' -prune -exec rm -rf {} +
mkdir -p dist
tar -czf "dist/reel-$version.tar.gz" -C "$staging" "reel-$version"
shasum -a 256 "dist/reel-$version.tar.gz"
