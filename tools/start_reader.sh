#!/usr/bin/env bash
# Starts the AI text reader on this computer (leave this terminal open).
#
#   bash tools/start_reader.sh          main reader, port 8080 (Nuqta 4B, about 3.6 GB)
#   bash tools/start_reader.sh small    second reader, port 8081 (Nuqta 0.8B, about 0.8 GB)
#   bash tools/start_reader.sh q8       main reader at higher precision (about 5.5 GB)
#
# The first start downloads the model. After that the scans are read on this
# computer; nothing about them is sent anywhere.
#
# With the small reader running too, start the app with
#   OCR_VLM_URL2=http://127.0.0.1:8081 python3 app.py
# and fields where the two readers disagree are marked "check carefully".
#
# Settings you can change (environment variables):
#   READER_MODEL      another model, e.g. user/repo-GGUF:Q4_K_M
#   READER_PORT       port
#   READER_NGL        layers on the graphics card; 0 = processor only (the safe start
#                     on laptops with integrated graphics)
#   READER_IMAGE_MIN  minimum image tokens for small crops (try 256 if short fields
#                     come out wrong; slower)
#   READER_EXTRA      any other llama-server options
set -euo pipefail

if ! command -v llama-server >/dev/null; then
  echo "llama-server is not installed. On CachyOS / Arch:  sudo pacman -S llama-cpp" >&2
  exit 1
fi

# Nuqta Arabic OCR, Apache-2.0: https://huggingface.co/SalahALHaismawi/Nuqta-Arabic-OCR-4B-GGUF
case "${1:-main}" in
  main)  MODEL="${READER_MODEL:-SalahALHaismawi/Nuqta-Arabic-OCR-4B-GGUF:Q4_K_M}"; PORT="${READER_PORT:-8080}" ;;
  q8)    MODEL="${READER_MODEL:-SalahALHaismawi/Nuqta-Arabic-OCR-4B-GGUF:Q8_0}";   PORT="${READER_PORT:-8080}" ;;
  small) MODEL="${READER_MODEL:-GhaythMahadin/Nuqta-Arabic-OCR-0.8B-GGUF:Q4_K_M}"; PORT="${READER_PORT:-8081}" ;;
  *) echo "Usage: bash tools/start_reader.sh [main|q8|small]" >&2; exit 1 ;;
esac

ARGS=(-hf "$MODEL" --host 127.0.0.1 --port "$PORT" -c 8192 --image-max-tokens 4096 --temp 0 --reasoning off)
[ -n "${READER_NGL:-}" ] && ARGS+=(-ngl "$READER_NGL")
[ -n "${READER_IMAGE_MIN:-}" ] && ARGS+=(--image-min-tokens "$READER_IMAGE_MIN")
# shellcheck disable=SC2206
[ -n "${READER_EXTRA:-}" ] && ARGS+=($READER_EXTRA)

exec llama-server "${ARGS[@]}"
