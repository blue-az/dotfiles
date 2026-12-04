#!/usr/bin/env bash
set -euo pipefail

extension="$(dirname -- "$(realpath -- "$0")")/testbench-model-router.ts"
exec pi \
  --no-session \
  --no-extensions \
  --extension "$extension" \
  --models 'openai-codex/gpt-6-luna,openai-codex/gpt-6-sol,openai-codex/gpt-5.6-terra,openai-codex/gpt-6-astra,google/gemini-3.8-flash,testbench-route/*' \
  "$@"
