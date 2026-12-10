#!/usr/bin/env bash
# Fine-tune Gemini on the exported approved examples.
#
#   GEMINI_API_KEY=your_key_here bash scripts/fine-tune-gemini.sh storage/app/ai/tuning-data.jsonl
#
# The key comes from the environment, never from the command line history
# of a shared machine — do not paste it in chat. The script creates a
# tuned model from gemini-3.6-flash and prints the tuned model name;
# put that name in backend/.env as AI_API_MODEL and restart the API.
# See backend/resources/docs/fine-tuning.md for the full guide.
set -euo pipefail

if [ -z "${GEMINI_API_KEY:-}" ]; then
  echo "GEMINI_API_KEY is not set. Get a free key at https://aistudio.google.com/ (Get API key)." >&2
  exit 1
fi
FILE="${1:-storage/app/ai/tuning-data.jsonl}"
if [ ! -f "$FILE" ]; then
  echo "File not found: $FILE. Export first: php artisan ai:export-tuning-data" >&2
  exit 1
fi
COUNT=$(wc -l < "$FILE" | tr -d ' ')
echo "Tuning on $COUNT approved examples from $FILE ..."

# The Gemini tuning API takes examples inline. For large files, tune via
# AI Studio instead (upload the JSONL). Cap the inline call at 200.
EXAMPLES=$(head -n 200 "$FILE" | python3 -c "import sys,json; print(json.dumps([json.loads(l) for l in sys.stdin if l.strip()]))")
PAYLOAD=$(python3 -c "import json,sys; print(json.dumps({'displayName':'paperform-chat-tuned','baseModel':'models/gemini-3.6-flash','tuningTask':{'hyperparameters':{'epochCount':3,'learningRateMultiplier':1.0},'trainingData':{'examples': json.loads(sys.argv[1])}}}))" "$EXAMPLES")

RESP=$(curl -s -X POST "https://generativelanguage.googleapis.com/v1beta/tunedModels?key=${GEMINI_API_KEY}" \
  -H 'Content-Type: application/json' -d "$PAYLOAD")
echo "$RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('name') or d)" || echo "$RESP"
echo
echo "If a tunedModels/... name printed above, set it in backend/.env:"
echo "  AI_API_MODEL=<that name>"
echo "then: docker compose restart api"
