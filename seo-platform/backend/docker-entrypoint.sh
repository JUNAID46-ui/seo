#!/bin/sh
set -eu
cd /var/www/html
# backend/.env stays out of the image (.dockerignore); compose passes its
# values in as environment variables. Laravel still wants a .env file,
# so start from .env.example, or from an empty file if that was removed.
if [ ! -f .env ]; then
  if [ -f .env.example ]; then cp .env.example .env; else : > .env; fi
fi
if [ -z "${APP_KEY:-}" ]; then
  GENERATED_KEY="base64:$(php -r 'echo base64_encode(random_bytes(32));')"
  if grep -q '^APP_KEY=' .env; then
    sed -i "s|^APP_KEY=.*|APP_KEY=${GENERATED_KEY}|" .env
  else
    printf '\nAPP_KEY=%s\n' "$GENERATED_KEY" >> .env
  fi
  export APP_KEY="$GENERATED_KEY"
fi
exec "$@"
