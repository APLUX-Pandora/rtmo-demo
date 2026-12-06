#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
gcc -O2 -Wall -Wextra "${SCRIPT_DIR}/read_results.c" \
  -o "${SCRIPT_DIR}/read_results" \
  $(pkg-config --cflags --libs gstreamer-1.0)
echo "Built ${SCRIPT_DIR}/read_results"
