# Tuning package, 2026-12-03

## What is in here
- `tuning-dataset-2026-12-03.jsonl`: 80 approved training examples in Gemini
  format, one `{"messages": [{"role": "user", ...}, {"role": "model", ...}]}`
  per line. Built from 8 real site audits (packboxes, desertwater, aronov,
  junkreliefsquad, rightonappliance, Belle Femme, Shelby, Angela Morris),
  87 findings total. Validated: every line parses, every example has one
  user turn and one model turn, no empty content. Average 574 characters
  per example. The script caps the inline call at 200 examples, so 80 fits.
- `tune-gemini.ps1`: Windows runner, the same API call as the shipped
  `scripts/fine-tune-gemini.sh` (base model gemini-3.6-flash, 3 epochs,
  learning rate multiplier 1.0). It reads the key from `backend\.env`
  (`AI_API_KEY`), never prints it, and prints the tuned model name.

## Why the tune does not run from here
The tuning API needs your Gemini key, and the shipped script itself says
the key comes from the environment and must never be pasted in chat. So
the tune runs on your machine, where the key already sits in backend\.env.

## Steps (on your machine, in C:\Users\MBS\Downloads\seo-platform\seo-platform)
1. Copy `tuning-dataset-2026-12-03.jsonl` to
   `storage\app\ai\tuning-data.jsonl` inside the platform folder.
   (Create the `storage\app\ai` folders if they do not exist.)
2. Copy `tune-gemini.ps1` into the platform folder.
3. Open PowerShell in that folder and run: `.\tune-gemini.ps1`
   (If PowerShell blocks it, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first.)
4. Wait for the tuned model name to print, like
   `tunedModels/paperform-chat-tuned-abc123`.
5. In `backend\.env`, set `AI_API_MODEL=tunedModels/paperform-chat-tuned-abc123`
   (use the exact name printed), then run:
   `docker compose -f docker-compose.full-platform.yml restart paperform-api`
6. Check the Studio chat badge and ask it a question from an audit to see
   the tuned answers.

## Notes
- The tuning job runs on Google's side and takes a while; the script prints
  the job name and exits. The tuned model appears in AI Studio when ready.
- If the script prints an error, send the error text back instead of
  retrying. Do not paste your key anywhere.
- The tuned model only changes the chatbot's reasoning and explanations.
  It does NOT create new deterministic checks; those stay code.
- To add more examples later, append to
  `~/workspace/paperform/audit-memory/training-examples-2026-12-03.jsonl`
  in the same format and copy the file again.
