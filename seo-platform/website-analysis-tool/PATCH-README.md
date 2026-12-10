# WAT Tamper-Proofing Patch

Goal (Johna): agar attacker container ke andar aa bhi jaye, to woh koi file change na kar sake aur koi file add na kar sake. Ye patch teen layers lagata hai. Koi detection threshold, scoring rule ya check behavior change nahi hua. Koi API key ya real password kisi file mein nahi hai. Auth token code (`api/auth.py`, `require_api_token`) aur `api/main.py` ka md5 `inspect_url` filter (lines 1320-1321) chhua hi nahi gaya.

## Files in this patch (sirf changed/new files)

| File | Kya hai |
|---|---|
| `docker-compose.yml` | WAT standalone compose: read-only + cap_drop + no-new-privileges + tmpfs |
| `platform-root-files/docker-compose.full-platform.yml` | Full-platform compose, wahi hardening wat-* services par (canonical copy `~/workspace/paperform/docker-compose.full-platform.yml` bhi update kar di gayi hai) |
| `scripts/integrity_check.py` | SHA256 manifest verify/generate tool (stdlib only) |
| `scripts/SHA256SUMS` | Is waqt ke tree ki manifest (232 hashes, isi patch ke files samet) |
| `scripts/lock_files.sh` | Host par `chattr +i` lock (Linux) |
| `scripts/unlock_files.sh` | Host unlock, upgrade se pehle |
| `tests/test_integrity_check.py` | Integrity verify ke unit tests (mocked filesystem) |
| `tests/test_tamper_proof_compose.py` | Compose hardening ke YAML assertions |
| `README.md` | WAT README, "Tamper-proofing" section add hua |

## Measure 1: read-only root filesystem + dropped capabilities + tmpfs (compose)

Har app service par `read_only: true`, `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]`. Koi service `privileged` nahi hai, aur koi `cap_add` nahi hai, kahin bhi nahi. CAP_SYS_ADMIN ki zaroorat nahi kyunke Chromium pehle se `--no-sandbox` par chalta hai (crawler/engine.py:378, reports/pdf.py:131). `PYTHONDONTWRITEBYTECODE=1` aur `HOME=/tmp` sirf compose environment mein set hain (koi naya `.env` variable nahi): Python `__pycache__` read-only image mein likhne ki koshish na kare, aur Chromium/fontconfig cache /tmp tmpfs mein jaye.

## Per-service audit table (verify-first audit se, andaza nahi)

Audit ne code padh kar har runtime write path nikala. Nateeja: WAT code disk par kuch nahi likhta. PDF/CSV sirf memory mein bante hain (api/main.py:1357 tasks.csv `Response`, api/main.py:1369,1409 PDF `Response`; reports/tasks.py:7 `StringIO`; reports/pdf.py:149 bytes return karta hai; reports/pdf.py:131-132 Chromium `page.pdf()` memory mein). checks/ aur scoring/ mein koi file write nahi hai (poora grep kiya gaya: `open(`, `write(`, `tempfile`, `mkdir`, `csv`, `shutil` — sirf read ya memory paths mile). db/ prod mein Postgres hai (SQLite sirf tests mein). integrations/gsc.py:26 service-account file ko sirf READ karta hai. worker/tasks.py mein koi file write nahi; state Postgres/Redis rows mein hai. Dashboard Next.js standalone hai (`node server.js`, dashboard/Dockerfile) aur saare fetches `cache: 'no-store'` hain (dashboard/lib/api.js:34). Koi file logging handler nahi hai (stdout only). Koi upload endpoint nahi hai.

### WAT standalone compose (docker-compose.yml)

| Service | Read-only | tmpfs / volume mounts aur KYUN (code path) | Writable kya reh gaya, kyun |
|---|---|---|---|
| api | yes | /tmp 512m, noexec/nosuid/nodev: Playwright Chromium temp profile + shared memory, `--disable-dev-shm-usage` ki wajah se (crawler/engine.py:378, reports/pdf.py:131) | kuch nahi; state Postgres/Redis mein |
| worker | yes | /tmp 512m: wahi Chromium temp profile (crawler/engine.py:378) | kuch nahi |
| wat-beat | yes | /tmp 512m: worker jaisa, beat sirf Postgres/Redis se baat karta hai | kuch nahi |
| dashboard | yes | /tmp 64m; /app/.next/cache 128m: Next.js cache (dashboard/Dockerfile `node server.js`); `cache: 'no-store'` ki wajah se sirf safety net hai (dashboard/lib/api.js:34) | kuch nahi |
| postgres | yes | /tmp 64m; /var/run/postgresql 10m: socket/pid files. Data pgdata named volume par hai | cap_drop aur security_opt NAHI: official postgres entrypoint pehle root bankar data dir chown karta hai aur postgres user par drop karta hai (CAP_CHOWN / CAP_SETUID / CAP_SETGID chahiye); ALL drop karne se startup toot jata |
| redis | yes | /tmp 64m; /data 64m: RDB/AOF persistence kabhi on ho to us ke liye (abhi koi volume nahi, data pehle se ephemeral hai) | kuch nahi; port 6379 unprivileged, koi setuid helper nahi |

### Full-platform compose (platform-root-files/docker-compose.full-platform.yml)

| Service | Read-only | tmpfs / volume mounts aur KYUN | Writable kya reh gaya, kyun |
|---|---|---|---|
| wat-api | yes | /tmp 512m: Chromium temp profile (crawler/engine.py:378, reports/pdf.py:131) | kuch nahi |
| wat-worker | yes | /tmp 512m: wahi | kuch nahi |
| wat-dashboard | yes | /tmp 64m; /app/.next/cache 128m: Next.js cache (dashboard/lib/api.js:34) | kuch nahi |
| wat-postgres | yes | /tmp 64m; /var/run/postgresql 10m: socket/pid; data wat_pgdata volume par | cap_drop / security_opt nahi, wahi entrypoint wajah (upar dekhein) |
| wat-redis | yes | /tmp 64m; /data 64m: persistence ke liye safety net | kuch nahi |
| paperform-api | NO | storage volume `api_storage:/var/www/html/storage` jaisa tha waisa hai | POORA service writable chhoda gaya: Laravel `CACHE_STORE=file` + `SESSION_DRIVER=file` + `bootstrap/cache` writes; us ke Dockerfiles is workspace mein nahi hain, is liye read-only force karna verify kiye baghair Studio tod sakta hai |
| paperform-frontend | NO | koi change nahi | Writable chhoda gaya: port 80 par serve karta hai (CAP_NET_BIND_SERVICE chahiye) aur nginx cache/run dirs verify nahi hue; Dockerfile is workspace mein nahi hai |

## Measure 2: integrity check (scripts/integrity_check.py + scripts/SHA256SUMS)

Standalone stdlib-only tool. `verify` command manifest ke khilaf har file ka SHA256 check karta hai; koi bhi mismatch ya missing file par exit code 1 aur tampered files ki list deta hai. `generate` manifest dobara banata hai. Manifest mein 232 hashes hain (shipped code: api/, crawler/, checks/, scoring/, db/, integrations/, reports/, worker/, tests/, scripts/, dashboard/app, dashboard/lib + pipeline.py, config.py, Dockerfile, docker-compose.yml, alembic.ini, requirements.txt, dashboard config). Exclude hain: `__pycache__`, `.env`, logs, data dirs, `node_modules`, `.next`.

JAAN BOOJH KAR container startup par hard fail nahi hai: manifest na ho to API phir bhi start hoti hai (verify exit 2 deta hai). Ye explicit operator-run check hai.

```bash
python scripts/integrity_check.py generate   # har deploy / patch ke baad lazmi
python scripts/integrity_check.py verify     # har deploy ke baad + rozana cron par
```

## Measure 3: host-side file lock (scripts/lock_files.sh, scripts/unlock_files.sh)

Linux host par deployed code ko `chattr +i` (immutable) se lock karta hai. `.env`, logs aur manifest lock nahi hote (keys rotate honi chahiye, manifest har deploy par regenerate hota hai). Upgrade se PEHLE unlock lazmi hai, warna patch extract / rebuild fail hoga.

Sachai, plain: `chattr +i` container-root tampering ko sirf is liye rokta hai ke compose `CAP_LINUX_IMMUTABLE` drop karta hai (`cap_drop: [ALL]`). Host-root compromise is patch ke scope se bahar hai: host ka root khud `chattr -i` chala sakta hai. Windows par chattr nahi hota: wahan read-only file attributes / ACLs istemal karein (`attrib +R /S`), ya lock step Linux VM side par chalaiye jahan containers chalte hain.

## Test evidence (is VM par run kiya gaya, mocked tests only, koi live API/crawl/network nahi)

| Suite | Nateeja |
|---|---|
| WAT pytest, `SKIP_DB_TESTS=1 ~/workspace/paperform/wat-iter-loop/.venv/bin/python -m pytest tests/ -q` | 1426 passed, 4 skipped (baseline 1403 passed, 4 skipped; +23 naye tests, 0 fail) |
| Naye tests: test_integrity_check.py (7) + test_tamper_proof_compose.py (16) | sab pass; tampered file, missing file, missing manifest (exit 2), pycache/.env exclusion, aur har service ki read_only/cap_drop/no-new-privileges/tmpfs assertions cover hain |
| Dashboard `node --test test/*.test.js` | 29 pass, 0 fail |
| Dono compose files YAML parse | pass; har service ki read_only/tmpfs/cap_drop values README ke daawon se match karti hain (parse karke check kiya gaya) |
| Integrity check, real tree par | `generate` ne 232 hashes likhe; `verify` ne OK diya |
| md5 inspect_url filter (api/main.py:1320-1321) aur auth code | untouched, verify kiya gaya |

## Naye env vars

Koi naya `.env` variable nahi. `PYTHONDONTWRITEBYTECODE=1` aur `HOME=/tmp` sirf compose `environment:` mein set hain (wat-api/wat-worker/wat-beat).

## Install steps (Johna)

Standalone WAT (website-analysis-tool tree mein):

1. `wat-tamper-proof-patch` ko extract karein, `website-analysis-tool/` tree par replace ke saath. (Agar host par `lock_files.sh` se lock laga hua hai, to PEHLE `sudo bash scripts/unlock_files.sh` chalaiye.)
2. Rebuild karein (koi naya env var nahi, `.env` waisa ka waisa):
   `docker compose -f docker-compose.yml up --build -d`
   WAT ke liye `wat-beat` alag se `up -d` na karein (full-platform note neeche dekhein).
3. Deploy ke baad manifest regenerate + verify karein (host ya container mein, wat tree root se):
   `python scripts/integrity_check.py generate`
   `python scripts/integrity_check.py verify` (OK ana chahiye)
4. Host lock lagayein (Linux host/VM par, stack roki hui ho to behtar):
   `sudo bash scripts/lock_files.sh`
5. Rozana integrity check ke liye cron lagayein, masalan rozana subah:
   `0 6 * * * cd /path/to/website-analysis-tool && python scripts/integrity_check.py verify`

Full platform (project root mein):

1. Upar wale steps ke saath, `wat-tamper-proof-patch/platform-root-files/docker-compose.full-platform.yml` ko project root mein copy karein (ye canonical `docker-compose.full-platform.yml` ki jagah lega).
2. Rebuild karein:
   `docker compose -f docker-compose.full-platform.yml up --build -d`
   (Full-platform stack par `up -d wat-beat` NA karein: wahan koi beat service nahi hai, woh sirf standalone compose mein hai.)
3. Steps 3-5 upar wale waisa hi (manifest + verify + lock + cron).

Har agle patch ke baad: unlock, patch lagayein, rebuild, `integrity_check.py generate` dobara, verify, phir lock dobara.

## Kya test NAHI hua (imandari se)

- Is VM par Docker nahi hai, is liye read-only rootfs aur tmpfs mounts kabhi live `docker compose up` se run nahi hue: verify sirf code audit + YAML parsing se hua hai. Pehle live run par dhyan dein: agar koi service start na ho to pehle `docker compose logs <service>` dekhein, aam tor par kisi tmpfs path ki kami hogi.
- `lock_files.sh` / `unlock_files.sh` kabhi execute nahi kiye gaye (is VM par koi deployed host nahi hai); sirf ship kiye gaye hain.
- Integrity check sirf unit/mock tests se verify hua hai, aur real tree par generate + verify se; koi live tamper attack simulate nahi kiya gaya.
- postgres/redis par `read_only` bhi live test nahi hua (upar wali wajah); agar postgres start na ho to pehle `/var/run/postgresql` tmpfs check karein.
- paperform-api / paperform-frontend ko jaan boojh kar is patch se bahar rakha gaya hai (upar audit table dekhein); un ka hardening alag kaam hai jab un ke Dockerfiles haath mein hon.
