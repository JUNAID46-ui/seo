# Website Analysis Tool (Option B)

Agency ke liye multi-client SEO audit system: Python crawler, background jobs, PostgreSQL database aur Next.js dashboard. Ye blueprint ka **Phase 1 + 2** hai.

| Hissa | Technology |
|---|---|
| Crawler | Python, httpx (raw HTML), Playwright (JS rendered sample) |
| Background jobs | Celery + Redis |
| Database | PostgreSQL + Alembic migrations |
| API | FastAPI |
| Dashboard | Next.js 15 |
| Google data | PageSpeed Insights API (CrUX + Lighthouse), Search Console API (service account) |

## Kya karta hai

**Crawler (Module 1)**
* Homepage se BFS crawl, robots.txt ka khayal, speed control
* Saare sitemaps (sitemap index samet), sitemap vs crawl diff
* Har URL: status, redirect, response time, title, meta, H1 se H6, canonical, robots, X-Robots-Tag, links + anchor, images, JSON-LD, word count, SimHash
* JS rendered sample (Playwright) aur mobile user agent sample, raw HTML se comparison
* Crawl depth, inlinks, outlinks, external links ka sample check, soft 404 probe, http/www variants

**Checks**
* `checks/indexability`: 4xx, 5xx, redirect chains aur loops, host variants, soft 404, canonical masle, noindex sitemap mein, robots.txt blocks, orphan pages, dirty sitemap, hreflang return links, parameter URLs
* `checks/onpage`: titles, descriptions, H1, heading order, alt text, image dimensions, thin content, exact aur near duplicates (SimHash), crawl depth, weak inlinks, generic anchors, internal nofollow
* `checks/schema`: invalid JSON-LD, page type ke hisaab se missing schema, breadcrumbs
* `checks/rendering`: content, title ya links jo sirf JavaScript ke baad aate hain, mobile vs desktop farq
* `checks/performance`: crawler TTFB, CrUX field data (Confirmed), sirf lab data (Likely)
* `checks/search_console`: cannibalization, page 2 queries, clicks wale pages jo ab non-indexable hain, URL Inspection index status, Google ka chosen canonical

**Accuracy aur priority (Phase 2)**
* `scoring/verification.py`: 5xx/timeouts 2 dafa, 4xx aik dafa dobara check
* Har issue par confidence (Confirmed, Likely, Needs manual check) aur data source
* `scoring/templates.py`: URL pattern + HTML structure se template grouping. Kisi template ke 60%+ pages par issue ho to "template fix"
* `scoring/priority.py`: Priority = (Impact x pages weight x page importance) / Effort. Page importance mein GSC clicks shamil. Categories: Critical, Quick win, Strategic, Nice to have
* Pichle crawl se diff: kya fix hua, kya naya toota
* Developer task list CSV export

**Root cause analysis**

Har issue sirf ek symptom hai. `scoring/root_cause.py` in symptoms ko unki asal wajah ke neeche group karta hai, aur saboot aur fix ke steps saath deta hai. Is ke liye yeh signals use hote hain:
* link page ke kis hisse mein hai (menu, header, footer, sidebar ya content), aur kitne pages par repeat hota hai
* page kis template ka hai
* crawler ko page kis page se mila (poora click path)
* redirect aur asal URL mein kya farq hai (slash, http/https, www, case, ya page move hua)
* raw HTML aur JavaScript ke baad ke content ka farq, aur framework ke signals
* template ke hisaab se server response time

Misaal ke taur par yeh wajahein pakri jaati hain:

| Wajah | Kaise pata chalta hai |
|---|---|
| Footer/menu mein aik toota link jo har page par hai | Link zone + kitne pages par hai |
| Link purane ya ghalat URL par, asal page abhi maujood hai | Case, trailing slash, double folder ya same slug ka live page milna |
| Poora section bina redirect ke hata diya gaya | Saare broken URLs aik hi folder mein, aur wahan koi live page nahi |
| Menu purane URL par jata hai jo redirect chain hai | Redirect + menu zone + chain |
| Trailing slash, http:// ya www ki ghalti | Redirect type ki classification |
| Site ke `<head>` mein SEO tags ki koi logic hi nahi | 90%+ pages par canonical nahi |
| Aik template kuch output nahi karta | Template ke 60%+ pages par wahi kami |
| Logo jaisi shared image mein alt ya size nahi | Aik hi image aadhe se zyada pages par |
| Sirf shehar ka naam badal kar bane pages | SimHash + title/URL ke farq wale alfaz |
| Pages sirf pagination ya chain se milte hain | Discovery click path |
| Poori site noindex (staging setting) | 80%+ pages noindex |
| Client side rendering | Khaali `#root`/`#app` div + framework signal |
| Aik template baqi se bohat slow | Template ke hisaab se median response |

**PDF report**

`GET /api/crawls/{id}/report.pdf` A4 PDF banata hai. Dashboard mein "Download PDF report" button bhi yahi deta hai. Is mein yeh hissay hain:
* cover page, jis par health score, URLs, problems aur root causes ki ginti hai
* summary aasan zubaan mein, aur pehle theek karne wali 5 cheezen
* har root cause: wajah, saboot ki table aur fix ke steps
* action plan, priority ke hisaab se
* page speed aur Search Console (agar connected hon)
* aakhir mein affected URLs ki list

Template `reports/templates/report.html` (Jinja2) mein hai aur headless Chromium usay print karta hai. IBM Plex fonts `reports/fonts` mein shamil hain (SIL Open Font License).

**Dashboard (crawl workbench)**

Yeh professionals ke liye bana hai: ghana data, aur mouse se zyada keyboard se kaam.
* **URLs grid:** filter language ke saath. Misaal: `status:200 indexable:no depth:>3 template:/blog/* -source:sitemap`. Fields ki poori list `?` dabane par milti hai. Column sets (Indexability, Content, Links, Performance) aur CSV export bhi hain.
* **URL inspector (DevTools jaisa, neeche panel):** Details, Inlinks (anchor aur link ki position: menu, footer ya content), Outlinks (target status ke saath), Problems, Redirect chain, Click path, aur Raw vs rendered (HTML, JavaScript aur mobile ka muqabla).
* **Problems:** module ya priority ke hisaab se tree, affected URLs ka grid, har URL ka saboot, aur root cause ka link.
* **Root causes:** mechanism, remediation, evidence grid aur symptoms.
* **Overview:** KPI cells, response code aur crawl depth ke charts, indexability ki wajahein, aur pichle crawl se diff. Har number par click karne se URLs grid usi filter ke saath khulta hai.
* **Keyboard:**
  * `Ctrl K` command palette
  * `g o / g c / g i / g u / g t / g p / g s / g l` views badalne ke liye
  * `j / k` row move karne ke liye, `Enter` inspector kholne ke liye, `Esc` band karne ke liye
  * `/` filter par jaane ke liye, `e` export ke liye, `?` madad ke liye
* **Font aur rang:** IBM Plex Sans Condensed aur IBM Plex Mono. Status class ke rang (2xx, 3xx, 4xx, 5xx) colorblind-safe check kiye gaye hain, light aur dark dono modes mein.
* **API:** `GET /api/crawls/{id}/url?u=<url>` inspector ka saara data deta hai.

**Qanooni hifazat:** API har crawl par `confirm_permission: true` maangti hai. Dashboard mein ye checkbox lazmi hai.

## Ask AI (analysis chatbot)

Workbench mein **Ask AI** view (`g a`) crawl ke baare mein sawal ka jawab deta hai, English ya Roman Urdu mein. Jawab sirf usi crawl ke data se banta hai, aur har number ke neeche wo URLs hote hain jin se wo aaya. Kisi path par click karne se URL inspector khulta hai.

* **AI mode:** `.env` mein `AI_API_KEY` ho to Gemini (ya koi bhi OpenAI-compatible model, `AI_API_URL` aur `AI_API_MODEL` se) jawab deta hai. Model ko crawl ka digest milta hai (health, status codes, indexability, root causes, top 30 problems, PageSpeed) aur URL wale sawal par us page ki poori details. Use hidayat hai ke data se bahar kuch na banaye.
* **Bina key ke:** rule engine seedha database se jawab deta hai: kya pehle fix karun, root causes, 404, redirects, missing ya duplicate title aur meta, H1, indexability, sabse slow pages, schema, alt text, sitemap orphans, kisi ek URL ki details, kisi naam wale masle ki tafseel. Jawab ke upar likha hota hai ke ye AI nahi, crawl data hai.
* AI call fail ho to rule engine jawab deta hai aur note likhta hai.
* "PDF" ya "report" poochne par jawab ke neeche PDF aur Designed PDF ke buttons aate hain.
* Conversation browser mein har crawl ke liye save hoti hai.
* API: `POST /api/crawls/{id}/chat` (`{"messages":[{"role":"user","content":"..."}]}`), `GET /api/ai/status`.

## SEO Spider (alag feature)

Dashboard mein `/spider` par ek alag SEO Spider hai jo desktop crawlers ki tarah raw data dikhata hai. Audit workbench root causes aur fixes batata hai, Spider har URL ka kacha data tabs aur filters mein deta hai.

* **Spider mode:** start URL se internal links follow karta hai.
* **List mode:** URLs ki list paste karein, sirf wahi fetch hote hain aur links follow nahi hote. API mein `list_urls` field.
* **Tabs:** Internal, Response Codes, URL, Page Titles, Meta Description, H1, H2, Content, Images, Canonicals, Directives, Hreflang, JavaScript, Links, Structured Data, Open Graph, Local, Development, Security, External, Sitemaps. Har tab ke apne filters hain (missing, duplicate, too long, multiple, non-indexable waghera).
* **Overview panel:** daayein taraf har tab aur filter ki ginti aur percentage.
* **Lower pane:** URL Details, Inlinks, Outlinks, Images, Resources, HTTP Headers, SERP Snippet, Rendered vs Raw, Problems.
* **Custom Search:** contains, does not contain ya regex, HTML ya visible text mein.
* **Custom Extraction:** CSS selector, XPath ya regex, optional attribute ke saath (maslan `meta[property="og:site_name"]` aur `content`).
* Custom search crawl ke dauran save ki gayi compressed HTML par chalti hai, koi page dobara fetch nahi hota.
* **Export:** har tab aur filter CSV mein (`e` key ya Export tab button).
* **Keyboard:** `[` aur `]` tabs badalte hain, `j / k` rows, `/` search, `Esc` lower pane band.

## Site quality checks (manual audit ke gaps)

Ye checks `checks/site_quality` mein hain aur har crawl ke saath chalte hain:

* **Sitemaps:** do sitemap generators ek saath (maslan WordPress core aur Rank Math), robots.txt mein tooti ya ghalat sitemap line, purani URLs wali sitemap files.
* **Content:** page par chhapa hua shortcode ya template placeholder (`[elementor-template ...]`, `{{ }}`, lorem ipsum).
* **Headings:** H1 se pehle heading, header ya footer mein headings, har page par dohraye gaye H2.
* **Open Graph aur brand:** og tags missing, service pages par `og:type article`, brand name ke mukhtalif roop aur og:site_name ki spelling ghalti.
* **Images aur URLs:** file name ya stock ID wala alt text, kisi aur state ka naam alt mein, URL mein saal, URL format ka farq.
* **Local NAP:** pages par mukhtalif phone numbers, hours, address, ZIP code ki lambi lists, adhoora LocalBusiness schema.
* **Development:** plugin version ka farq, har page par reCAPTCHA, Google Maps embed, zyada third party scripts.
* **Security:** HSTS, X-Content-Type-Options, Referrer-Policy, CSP headers, aur server version ka khulna.
* **GEO:** AI bots robots.txt mein block, `llms.txt`, schema mein `sameAs`.

AI wale checks (FAQ aur content ka mismatch, vague answers, cannibalization, E-E-A-T) agle round mein hain aur un ke liye AI provider ki key chahiye.

## PDF Studio (designed PDF)

`pdf-studio/` mein bundled PDF Studio (Laravel 12 + Dompdf) hai. Workbench mein "Designed PDF" button template, cover, accent rang, typography, chart palette, watermark aur agency ka naam choose karne deta hai.

* Simple PDF (`report.pdf`) pehle ki tarah API khud banati hai.
* Designed PDF (`report-designed.pdf`) crawl ka data PDF Studio ko bhejti hai: summary aur KPIs, response code aur depth ke charts, top root causes, action plan, PSI, GSC aur appendix.
* Dompdf bari tables par slow ho jata hai, is liye tables 10 se 20 rows tak rakhi gayi hain. Poori list ke liye CSV export istemal karein.
* PDF Studio ka apna editor http://localhost:8080 par hai.

## Performance (is container mein naapa gaya)

| Kaam | Waqt |
|---|---|
| 1,000 pages, HTML mode, concurrency 8, delay 0, saare naye checks ke saath | 46 s |
| 1,000 pages, JavaScript mode (pehle naapa) | takreeban 193 s |
| Spider `/pages` endpoint, 1,000 URLs | 0.26 s |
| Custom search, 1,001 pages (contains / regex / CSS / XPath) | 0.02 se 0.17 s |
| Spider UI pehli load, 1,000 URLs | takreeban 1 s |
| Designed PDF, 26 pages | takreeban 1 s |

Ye numbers local test site par hain. Asli site par server ka response time, robots.txt ka crawl-delay aur hosting ki limit waqt badal dete hain. Save ki gayi HTML zlib se compress hoti hai, 1,000 test pages ne 590 KB liye. Asli pages bare hote hain, is liye 1,000 pages ke liye kuch MB se 30 MB tak ka andaza rakhein.

## Docker ke saath chalana (recommended)

```bash
cp .env.example .env
```

`.env` mein `PSI_API_KEY`, `GOOGLE_API_KEY` aur `GSC_SERVICE_ACCOUNT` bharein (optional), phir:

```bash
docker compose up --build
```

## Security setup (pehli dafa lazmi)

`.env` mein ye teen values bharna lazmi hai, warna stack nahi chalega:

```bash
openssl rand -hex 32   # aik dafa chalayein, output ko POSTGRES_PASSWORD mein paste karein
openssl rand -hex 32   # dobara chalayein, output ko WAT_API_TOKEN mein paste karein
```

* `POSTGRES_PASSWORD`: database ka password. Compose is ke baghair fail ho jata hai (koi default nahi). `DATABASE_URL` isi value ko use karta hai.
* `WAT_API_TOKEN`: API ka shared token. `/api/health` ke ilawa har `/api` route `Authorization: Bearer <WAT_API_TOKEN>` maangta hai; token set na ho to API 503 deta hai, ghalat token par 401. Token kabhi browser JavaScript mein nahi jata: dashboard API ko apne server-side proxy (`/api/wat/...`) se call karta hai, jo header server par lagata hai.
* `DATABASE_URL` (sirf Docker ke baghair local run ke liye): `.env.example` wali line mein `CHANGE_ME` ki jagah wohi password likhein jo `POSTGRES_PASSWORD` mein hai. Bina `DATABASE_URL` ke API foran error de kar band ho jata hai (koi default password nahi).

Crawl safety: crawl target jo loopback, private (RFC 1918), link-local (169.254.x.x, is mein cloud metadata 169.254.169.254 bhi hai) ya unspecified address par resolve ho, refuse kar diya jata hai. Sirf local testing ke liye `.env` mein `ALLOW_PRIVATE_CRAWL=true` rakhein.

* Dashboard: http://localhost:3000 (SEO Spider: http://localhost:3000/spider)
* API docs: http://localhost:8000/docs
* PDF Studio API: http://localhost:8001
* PDF Studio editor: http://localhost:8080

> `GOOGLE_API_KEY` khaali ho to NAP consistency check khamoshi se skip ho jata hai (status `skipped_no_key`) — PageSpeed key (`PSI_API_KEY`) fallback ke tor par use hota hai jab set ho.

## Docker ke baghair (local)

PostgreSQL 16 aur Redis chahiye.

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt && playwright install chromium
```

```bash
alembic upgrade head
```

```bash
celery -A worker.tasks worker -l info --concurrency 2
```

```bash
uvicorn api.main:app --port 8000
```

```bash
cd dashboard && npm install && npm run dev
```

PDF Studio local (PHP 8.2+ aur Composer chahiye):

```bash
cd pdf-studio/backend && composer install && cp .env.example .env && php artisan key:generate && php artisan serve --port 8001
```

Tests:

```bash
pytest -q
```

## Google setup

* **PageSpeed key:** Google Cloud console mein "PageSpeed Insights API" enable karke API key banayein.
* **NAP consistency (local listings):** `GOOGLE_API_KEY` wohi Google Cloud key hai jo Knowledge Graph aur Places APIs ke liye use hoti hai — site ka naam, address, phone aur hours Google listing se compare hote hain. Wahi key jo `PSI_API_KEY` ke liye hai, kaam karti hai jab ye APIs project par enable hon. Key khaali ho to check khamoshi se skip ho jata hai (`skipped_no_key`); `PSI_API_KEY` set ho to woh fallback ke tor par use hoti hai. Alag Knowledge Graph key ke liye `KG_API_KEY` bhi hai.
* **Search Console:** service account banayein, "Google Search Console API" enable karein, JSON key download karein, aur Search Console mein Settings > Users and permissions mein us email ko user add karein. `.env` mein `GSC_SERVICE_ACCOUNT` mein file ka path dein.
* URL Inspection API ki limit takreeban 2,000 URLs rozana per property hai. Default mein 30 sab se ahem pages inspect hote hain (`gsc_inspect`).
* Secrets sirf server ke `.env` mein rehte hain, database mein save nahi hote.

## API

| Method | Path | Kaam |
|---|---|---|
| POST | `/api/crawls` | Naya crawl queue karein (`url`, `max_pages`, `render_count`, `psi_pages`, `rendering`, `list_urls`, `confirm_permission`) |
| DELETE | `/api/crawls/{id}` | Crawl aur us ki saari rows delete karein (pages, page_html, issues, links, templates, AI review); queued/running crawl 409 deta hai, pehle cancel karein |
| GET | `/api/crawls/{id}/progress?since=n` | Live progress |
| GET | `/api/crawls/{id}` | Summary, totals, templates, PSI, GSC, diff |
| GET | `/api/crawls/{id}/issues?category=&module=` | Prioritized issues |
| GET | `/api/crawls/{id}/pages?q=` | Pages table |
| GET | `/api/crawls/{id}/root-causes` | Root causes, saboot aur fix steps ke saath |
| GET | `/api/crawls/{id}/report.pdf` | PDF report |
| GET | `/api/crawls/{id}/report.html` | Wahi report HTML mein (preview) |
| GET | `/api/crawls/{id}/tasks.csv` | Developer task list |
| GET | `/api/sites` | Saari sites aur aakhri crawl |
| GET | `/api/crawls/{id}/report-designed.pdf` | PDF Studio wali designed report (`template_id`, `cover_style`, `accent`, `typography`, `chart_palette`, `status`, `paper`, `company`, `author`) |
| GET | `/api/pdf-studio/options` | Templates, covers aur palettes ki list |
| GET | `/api/crawls/{id}/spider/pages` | Spider: har URL ki row |
| GET | `/api/crawls/{id}/spider/external` | Spider: external links |
| GET | `/api/crawls/{id}/spider/images` | Spider: images |
| GET | `/api/crawls/{id}/spider/sitemaps` | Spider: sitemap URLs aur files |
| POST | `/api/crawls/{id}/chat` | Analysis chatbot (Ask AI) |
| GET | `/api/ai/status` | AI key set hai ya nahi, model ka naam |
| POST | `/api/crawls/{id}/spider/custom` | Custom Search ya Extraction (`kind`, `mode`, `query`, `attribute`, `scope`) |

Retention: koi automatic cleanup nahi hai — purane crawls ki `page_html` rows disk barhati rehti hain, is liye zaroorat khatam hone par finished crawl ko `DELETE /api/crawls/{id}` se delete karein (site ki cached Google listing delete nahi hoti). Opt-in automatic cleanup bhi hai: Celery task `cleanup_old_crawls` finished crawls (done/failed/cancelled) delete karta hai jin ki `finished_at` `RETENTION_DAYS` se purani ho (default 0 = band); `wat-beat` service (Celery beat) task ko rozana 03:00 UTC par chalata hai, lekin default config par kuch delete nahi hota jab tak `RETENTION_DAYS` set na ho — haath se trigger bhi abhi bhi chalta hai (`celery -A worker.tasks call cleanup_old_crawls`).

## Folder structure

```
crawler/        httpx + Playwright crawler, parsing, robots.txt, sitemaps
checks/         indexability, onpage, schema, rendering, performance, search_console, site_quality
integrations/   PageSpeed Insights, Search Console
scoring/        verification, templates, priority + health, root_cause
reports/        PDF report (Jinja2 template + fonts), PDF Studio bridge (paperform.py), task CSV
worker/         Celery app
api/            FastAPI (main.py, spider.py, chat.py)
db/             SQLAlchemy models + Alembic migrations
dashboard/      Next.js (app/ pages, components/CrawlView.js, components/spider/)
pdf-studio/     PDF Studio: Laravel API (backend/) aur editor (frontend/)
tests/          pytest
```

## Agle phases

Blueprint ke Phase 3 se 8 (content engine, local SEO, backlinks, AI visibility, security agent, Cloudflare, alerts) ke liye folders aur database pehle se is tarah bane hain ke naye `checks/` modules aur `integrations/` asaani se jud saken.

## Tamper-proofing (agar attacker andar aa jaye to file change na kar sake)

Goal: koi bhi attacker jo container ke andar aa jaye, code files change na kar sake aur kuch add na kar sake. Ye teen layers hain, aur koi bhi layer akeli kaafi nahi.

### Layer 1: read-only containers (docker-compose.yml)

Har app service read-only root filesystem par chalta hai, `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]`, aur sirf woh tmpfs mounts jo service ko waqai chahiye. Per-service audit (code se verify kiya gaya, andaza nahi):

| Service | Read-only | tmpfs mounts aur kyun (code path) | Kya writable reh gaya, kyun |
|---|---|---|---|
| api | yes | /tmp 512m: Playwright Chromium temp profile + shared memory, `--disable-dev-shm-usage` ki wajah se (crawler/engine.py:378, reports/pdf.py:131). PDF/CSV sirf memory mein bante hain (api/main.py:1357,1369,1409; reports/tasks.py:7 StringIO; reports/pdf.py:149 bytes return karta hai). | kuch nahi; state Postgres/Redis mein hai |
| worker | yes | /tmp 512m: wahi Chromium temp profile (crawler/engine.py:378). worker/tasks.py mein koi file write nahi. | kuch nahi |
| wat-beat | yes | /tmp 512m: worker jaisa (beat sirf Postgres/Redis se baat karta hai). | kuch nahi |
| dashboard | yes | /tmp 64m; /app/.next/cache 128m: Next.js standalone server (`node server.js`, dashboard/Dockerfile) ka cache. Saare fetches `cache: 'no-store'` hain (dashboard/lib/api.js:34), is liye cache sirf safety net hai. | kuch nahi |
| postgres | yes | /tmp 64m; /var/run/postgresql 10m: socket/pid files. Data pgdata named volume par hai. | cap_drop aur security_opt NAHI lagaye: official postgres entrypoint pehle root bankar data dir chown karta hai aur postgres user par drop karta hai (CAP_CHOWN / CAP_SETUID / CAP_SETGID chahiye), ALL drop karne se startup toot jata |
| redis | yes | /tmp 64m; /data 64m: RDB/AOF persistence kabhi on ho to us ke liye (abhi koi volume nahi, data pehle se ephemeral hai). | kuch nahi; port 6379 unprivileged hai, koi setuid helper nahi |

Chromium pehle se `--no-sandbox` par chalta hai (crawler/engine.py:378, reports/pdf.py:131), is liye CAP_SYS_ADMIN ki zaroorat nahi: koi cap_add nahi hai, kahin bhi nahi. `privileged: true` kahin nahi hai. `PYTHONDONTWRITEBYTECODE=1` aur `HOME=/tmp` is liye set hain ke Python `__pycache__` read-only image mein likhne ki koshish na kare aur Chromium/fontconfig cache /tmp tmpfs mein jaye.

Full-platform compose (`docker-compose.full-platform.yml`) mein wat-* services par wahi hardening hai. `paperform-api` aur `paperform-frontend` JAAN BOOJH KAR writable chhode gaye hain: paperform-api Laravel hai jismein `CACHE_STORE=file`, `SESSION_DRIVER=file` aur `bootstrap/cache` writes hain, aur paperform-frontend port 80 par serve karta hai (CAP_NET_BIND_SERVICE chahiye); un ke Dockerfiles is workspace mein nahi hain, is liye read-only force karna verify kiye baghair Studio tod sakta hai.

### Layer 2: integrity check (scripts/integrity_check.py)

SHA256 manifest se verify karta hai ke shipped code files badli to nahi:

```bash
python scripts/integrity_check.py generate   # har deploy / patch ke baad, manifest dobara banayein
python scripts/integrity_check.py verify     # exit 0 = sab match; exit 1 = tampered/missing files list hoti hain
```

Manifest `scripts/SHA256SUMS` mein hai. Hash sirf shipped code ka hota hai; `__pycache__`, `.env`, logs, data dirs, `node_modules`, `.next` exclude hain. Ye check JAAN BOOJH KAR container startup par hard fail nahi hai: manifest na ho to API phir bhi start hoti hai (verify exit 2 deta hai). Ise har deploy ke baad aur schedule par (rozana cron) chalana operator ki zimmedari hai.

### Layer 3: host-side file lock (scripts/lock_files.sh, scripts/unlock_files.sh)

Linux host par deployed code ko `chattr +i` (immutable) se lock karta hai:

```bash
sudo bash scripts/lock_files.sh     # deploy ke baad, stack roki hui ho to
sudo bash scripts/unlock_files.sh   # kisi bhi upgrade se PEHLE, phir lock dobara lagayein
```

Sachai: `chattr +i` container-root tampering ko sirf is liye rokta hai ke compose `CAP_LINUX_IMMUTABLE` drop karta hai (`cap_drop: [ALL]`). Host-root compromise is patch ke scope se bahar hai: host ka root khud `chattr -i` chala sakta hai. Windows par chattr nahi hota: wahan read-only file attributes / ACLs istemal karein, ya lock step Linux VM side par chalaiye jahan containers chalte hain. Scripts is VM par kabhi run nahi kiye gaye; sirf ship kiye gaye hain.
