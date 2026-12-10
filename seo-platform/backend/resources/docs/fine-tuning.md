# Fine-tuning (when you're ready)

**Honest status: no model is trained here, and none is claimed.** This app
ships with a *pipeline* for fine-tuning, not a fine-tuned model. There is
no GPU in this environment and no approved-examples dataset yet — and
fine-tuning on a handful of examples is worse than useless. RAG +
the feedback loop come first: they already make the chatbot better
without any training.

## How it works (the pipeline)

1. **Use the chatbot and Apply its results.** Every Apply is recorded
   locally (SQLite, `storage/app/rag/vectors.sqlite`, `feedback` table):
   your message + the retrieved designs + the final applied patch.
   Nothing leaves the machine.
2. **Export the approved examples** (only interactions you approved —
   never raw chat logs):
   ```bash
   php artisan ai:export-tuning-data
   # → storage/app/ai/tuning-data.jsonl (Gemini format)
   php artisan ai:export-tuning-data --format=openai
   ```
   The exporter refuses below 10 approved examples (use `--force` to
   override). Aim for 50–200 good examples before tuning.
3. **Tune.** Two options:
   - **Gemini (recommended, same free key):** run the script —
     ```bash
     GEMINI_API_KEY=your_key_here bash scripts/fine-tune-gemini.sh storage/app/ai/tuning-data.jsonl
     ```
     It creates a tuned model from `gemini-3.6-flash` and prints the
     tuned model name. Or do it in AI Studio: *Tune a model → upload
     the JSONL → Create*.
   - **OpenAI:** upload the `--format=openai` JSONL at
     platform.openai.com → Fine-tuning → Create, or
     `openai api fine_tuning.jobs.create -t <file> -m gpt-4o-mini`.
4. **Point the app at the tuned model** — no code change:
   ```bash
   # backend/.env
   AI_API_MODEL=tunedModels/your-tuned-model-name   # Gemini
   # or: AI_API_MODEL=ft:gpt-4o-mini:...            # OpenAI
   docker compose restart api
   ```
   The chatbot, RAG and the pipeline stages all read `AI_API_MODEL`,
   so the tuned model is used everywhere at once. To go back, set
   `AI_API_MODEL=gemini-3.6-flash` and restart.

## What the JSONL contains

One line per approved interaction:

```json
{"messages": [{"role": "user", "content": "Make an invoice for Acme, bill to Sara, items: Design 2 x $500"}, {"role": "model", "content": "{\"category\":\"invoice\",\"company_name\":\"Acme\", ...}"}]}
```

(OpenAI format adds a `system` message with the chat system prompt and
uses `assistant` instead of `model`.)

## Limits

- Fine-tuning teaches *style/format* (how the app likes its patches);
  it does not add knowledge. New designs, companies and facts still
  come from RAG + company research, not from the tuned weights.
- Keep RAG on after tuning — retrieval grounds the model in real
  designs; tuning alone cannot do that.
- The tuned model is yours: the key, the data and the model name all
  live in your own Google/OpenAI account, never in this repo.
