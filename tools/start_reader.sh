#!/usr/bin/env bash
# Starts the AI text reader on this computer (leave this terminal open).
#
#   bash tools/start_reader.sh
#
# The first start downloads the model (about 3.6 GB). After that the scans are
# read on this computer; nothing about them is sent anywhere.
# Another model:  READER_MODEL=user/repo-GGUF:Q4_K_M bash tools/start_reader.sh
set -euo pipefail

if ! command -v llama-server >/dev/null; then
  echo "llama-server is not installed. On CachyOS / Arch:  sudo pacman -S llama-cpp" >&2
  exit 1
fi

# Nuqta Arabic OCR 4B, Apache-2.0: https://huggingface.co/SalahALHaismawi/Nuqta-Arabic-OCR-4B-GGUF
MODEL="${READER_MODEL:-SalahALHaismawi/Nuqta-Arabic-OCR-4B-GGUF:Q4_K_M}"

exec llama-server -hf "$MODEL" --host 127.0.0.1 --port "${READER_PORT:-8080}" \
  -c 8192 --image-max-tokens 4096 --temp 0 --reasoning off
