#!/usr/bin/env bash
# The Lean proof files read scenarios/<name>/certificate.json; the repository stores it gzipped.
set -euo pipefail
cd "$(dirname "$0")/.."
for gz in scenarios/*/certificate.json.gz; do
  raw=${gz%.gz}
  [ -f "$raw" ] && [ "$raw" -nt "$gz" ] && continue
  gzip -dc "$gz" > "$raw.tmp" && mv "$raw.tmp" "$raw"
  echo "unpacked $raw ($(du -h "$raw" | cut -f1))"
done
