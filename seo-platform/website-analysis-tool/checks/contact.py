"""Contact integrity: the business details a visitor actually sees.

Email addresses, phone numbers and the WhatsApp button are the ways a
visitor becomes a customer, so a wrong one is not a cosmetic issue: it
sends enquiries to a competitor, or to a number that does not exist.
These checks read the contact data the crawler already collects
(crawler/extract.py nap()) plus the links (ctx.links), and validate it
against the site's own country (detect_country): UK rules for a UK
business, US (NANP) rules for a US one. A number valid in either system
is a real number, so it is never flagged on a non-UK site; a UK site
keeps exactly the validation it had before. Each check is independent:
one failing never stops the others.
"""
import ipaddress
import re
from collections import Counter
from urllib.parse import urlsplit

from checks.context import Ctx
from crawler.extract import UK_POSTCODE
from crawler.parse import bare_host

WA_ME = re.compile(r"wa\.me/(\d+)", re.I)
WA_API = re.compile(r"api\.whatsapp\.com/send[^?#]*\?[^#]*\bphone=(\d+)", re.I)

# UK national significant number: 10 digits after the country code or the
# trunk 0. First digit 1/2/3 = geographic or non-geographic, 5 = corporate,
# 7 = mobile or personal, 8 = freephone or special rate, 9 = premium rate.
# 0, 4 and 6 never start a UK number.
UK_FIRST_DIGITS = set("1235789")


def digits_of(raw: str) -> str:
    return re.sub(r"\D", "", raw or "")


def uk_nsn(digits: str) -> str | None:
    """National significant number after stripping +44 or the trunk 0.

    Returns None when the digits cannot be a UK number at all (no country
    or trunk prefix and not 10 digits long). A returned value shorter or
    longer than 10 digits is a real number that is too short or too long,
    which is why uk_valid() still checks the length.
    """
    d = digits or ""
    if d.startswith("44") and len(d) >= 11:
        return d[2:]
    if d.startswith("0"):
        return d[1:]
    return d if len(d) == 10 else None


def uk_valid(nsn: str | None) -> bool:
    return bool(nsn) and len(nsn) == 10 and nsn[0] in UK_FIRST_DIGITS and len(set(nsn)) > 1


def us_nsn(digits: str) -> str | None:
    """10-digit NANP number after stripping a leading 1 (country code)."""
    d = digits or ""
    if d.startswith("1") and len(d) == 11:
        return d[1:]
    return d if len(d) == 10 else None


def us_valid(nsn: str | None) -> bool:
    """NANP: area code and exchange both start 2-9, not a placeholder run."""
    return bool(nsn) and len(nsn) == 10 and nsn[0] in "23456789" and nsn[3] in "23456789" and len(set(nsn)) > 1


def _phone_key(digits: str) -> tuple[str, str] | None:
    """(country, 10-digit NSN) when the digits are a valid UK or US number.

    UK first: a number valid in both systems (e.g. 2079460958) is the
    site's own country's number, and the caller prefers its own country.
    """
    nsn = uk_nsn(digits)
    if nsn and uk_valid(nsn):
        return ("UK", nsn)
    nsn = us_nsn(digits)
    if nsn and us_valid(nsn):
        return ("US", nsn)
    return None


def any_nsn(digits: str) -> str | None:
    """The 10-digit number when the digits are valid in the UK or the US, else None."""
    key = _phone_key(digits)
    return key[1] if key else None


def _site_domain(c: Ctx) -> str:
    host = (c.site.domain or "").strip()
    if not host and c.site.start_url:
        host = urlsplit(c.site.start_url).hostname or ""
    return bare_host(host)


def _no_port(host: str) -> str:
    if host.startswith("["):  # IPv6 literal "[::1]:8080"
        return host[1:].split("]")[0]
    h, sep, port = host.rpartition(":")
    return h if sep and port.isdigit() and ":" not in h else host


def _is_own(domain: str, site: str) -> bool:
    # The site is stored as its netloc; an email domain never has a port.
    domain, site = _no_port(bare_host(domain)), _no_port(site or "")
    return bool(domain) and (domain == site or (bool(site) and domain.endswith("." + site)))


def _nap_phones(c: Ctx):
    """(digits, raw as shown, page url, from a tel: link) for every phone found."""
    out = []
    for p in c.html:
        nap = p.get("nap") or {}
        for raw in nap.get("phones") or []:
            out.append((digits_of(raw), raw, p["url"], False))
        for raw in nap.get("tel_links") or []:
            out.append((digits_of(raw), "tel:" + raw, p["url"], True))
        for raw in nap.get("phones_uk") or []:
            out.append((digits_of(raw), raw, p["url"], False))
    return out


def detect_country(c: Ctx) -> str:
    """"UK" or "US", from the strongest signal the crawl gives, in order:

    1. LocalBusiness schema addressCountry, when the site states one.
    2. A UK postcode in an extracted address, or a US state in one.
    3. The domain: .uk is UK, .us is US (.com says nothing either way).
    4. Only US-shaped phones on the site and no UK-shaped ones.
    Fallback is UK: the user's main market, and the behaviour the checks
    had before country detection existed.
    """
    for p in c.html:
        ac = ((p.get("nap") or {}).get("schema") or {}).get("address_country") or ""
        if ac in ("UK", "US"):
            return ac
    for p in c.html:
        for a in ((p.get("nap") or {}).get("addresses") or []):
            if UK_POSTCODE.search(a or ""):
                return "UK"
    for p in c.html:
        if (p.get("nap") or {}).get("states"):
            return "US"
    host = _site_domain(c)
    if host.endswith(".uk"):
        return "UK"
    if host.endswith(".us"):
        return "US"
    us_phones = uk_phones = False
    for p in c.html:
        nap = p.get("nap") or {}
        us_phones = us_phones or bool(nap.get("phones"))
        uk_phones = uk_phones or bool(nap.get("phones_uk"))
    if us_phones and not uk_phones:
        return "US"
    return "UK"


def _main_phone_key(c: Ctx) -> tuple[str, str] | None:
    """The site's main number as (country, 10-digit NSN): the valid number seen on the most pages.

    The site's own country's numbers win; when it has none (a US site
    showing only a +44 office number, or the reverse) any valid number
    still counts, so the WhatsApp and NAP comparisons have a main phone.
    """
    country = detect_country(c)
    counts: Counter = Counter()
    for digits, _, _, _ in _nap_phones(c):
        key = _phone_key(digits)
        if key:
            counts[key] += 1
    if not counts:
        return None
    same = [k for k in counts if k[0] == country]
    pool = same if same else list(counts)
    return max(pool, key=lambda k: counts[k])


def _main_phone(c: Ctx) -> str | None:
    """The site's main number as a 10 digit NSN: the valid number seen on the most pages."""
    key = _main_phone_key(c)
    return key[1] if key else None


def _main_phone_display(c: Ctx) -> str | None:
    """The site's main number written the way the site writes it.

    _main_phone returns the comparison key (a 10 digit NSN, so a UK
    "0113 496 0000" comes back as "1134960000"), which is right for
    matching but wrong to show a person. This picks the most common
    visible spelling of that same number; tel: links only count when the
    number never appears as visible text."""
    key = _main_phone_key(c)
    if not key:
        return None
    shown: Counter = Counter()
    linked: Counter = Counter()
    for digits, raw, _, is_tel in _nap_phones(c):
        if _phone_key(digits) == key:
            (linked if is_tel else shown)[raw.removeprefix("tel:").strip()] += 1
    pool = shown or linked
    return pool.most_common(1)[0][0] if pool else key[1]


def _has_real_domain(site: str) -> bool:
    """False for a site on a bare IP or localhost: there is no domain an
    email address could belong to, so "belongs to another domain" would
    flag every address."""
    host = _no_port(site)
    if host == "localhost" or host.endswith(".localhost"):
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        return bool(host)


def _foreign_emails(c: Ctx):
    site = _site_domain(c)
    if not _has_real_domain(site):
        return
    found = {}
    for p in c.html:
        nap = p.get("nap") or {}
        for e in (nap.get("emails") or []) + (nap.get("emails_text") or []):
            found.setdefault((e or "").strip().lower(), set()).add(p["url"])
    foreign = {}
    for email, pages in found.items():
        if "@" not in email:
            continue
        domain = email.split("@", 1)[1]
        if domain and not _is_own(domain, site):
            foreign[email] = pages
    if not foreign:
        return
    rows = [{"Email": e, "Domain": e.split("@", 1)[1], "Pages": len(ps)} for e, ps in sorted(foreign.items())[:30]]
    c.add(key="foreign-emails", module="Local SEO",
          title=f"{len(foreign)} email address{'es' if len(foreign) > 1 else ''} on the site belong{'s' if len(foreign) == 1 else ''} to another domain",
          impact=3, effort=1,
          detail="These addresses use someone else's domain, so enquiries and replies go to another business. They usually arrive with copied footer text, a bought template or a supplier's sample content.",
          fix="Replace every address below with an address on your own domain, in the footer, contact page and schema. Then check the inbox of the old address for enquiries sent there by mistake.",
          pages=sorted({u for ps in foreign.values() for u in ps}),
          evidence={"emails": rows})


def _invalid_reason(d: str, country: str = "UK") -> str:
    if country == "US":
        if d.startswith("1") and len(d) == 11:
            return "not a valid US number"
        return "too short" if len(d) < 10 else "too long" if len(d) > 10 else "not a valid US number"
    if d.startswith("44"):
        return "too short" if len(d) < 12 else "too long" if len(d) > 12 else "not a valid UK number"
    if d.startswith("0"):
        return "too short" if len(d) < 11 else "too long" if len(d) > 11 else "not a valid UK number"
    return "too short" if len(d) < 10 else "too long" if len(d) > 10 else "not a valid UK number"


def _phone_invalid(c: Ctx):
    country = detect_country(c)
    by_key = {}
    for digits, raw, url, tel in _nap_phones(c):
        if country == "UK":
            # Unchanged: a UK site is judged by UK rules alone.
            nsn = uk_nsn(digits)
            if nsn is not None and uk_valid(nsn):
                continue
        else:
            # A US site is judged by US rules, and a number valid in the
            # UK (a +44 office number) is a real number, not an error.
            if _phone_key(digits) is not None:
                continue
            nsn = us_nsn(digits)
        key = nsn if nsn is not None else digits
        slot = by_key.setdefault(key, {"raw": raw, "pages": set(), "tel": False, "digits": digits})
        slot["pages"].add(url)
        slot["tel"] = slot["tel"] or tel
        if len(raw) > len(slot["raw"]):
            slot["raw"] = raw
    if not by_key:
        return
    rows = []
    for key, v in sorted(by_key.items()):
        rows.append({"Number": v["raw"], "Problem": _invalid_reason(v["digits"], country), "Pages": len(v["pages"]), "In a tel: link": "yes" if v["tel"] else "no"})
    any_tel = any(v["tel"] for v in by_key.values())
    c.add(key="phone-invalid", module="Local SEO",
          title=f"{len(by_key)} phone number{'s' if len(by_key) > 1 else ''} on the site {'is' if len(by_key) == 1 else 'are'} not valid {country} numbers",
          impact=3, effort=1, confidence="Confirmed" if any_tel else "Likely",
          detail="A visitor who dials one of these gets nothing, or the wrong business. Check the number against the one on the Google Business Profile and the phone bill.",
          fix="Correct the number everywhere it appears: header, footer, contact page, LocalBusiness schema and any tel: links.",
          pages=sorted({u for v in by_key.values() for u in v["pages"]}),
          evidence={"phones": rows})


def _whatsapp_mismatch(c: Ctx):
    country = detect_country(c)
    main = _main_phone_key(c)
    found = {}
    for l in c.links:
        to = l.get("to_url") or ""
        m = WA_ME.search(to) or WA_API.search(to)
        if not m:
            continue
        found.setdefault(digits_of(m.group(1)), set()).add(l.get("from_url") or "")
    if not found:
        return
    rows = []
    for digits, pages in sorted(found.items()):
        if _phone_key(digits) is None:
            problem = f"not a valid {country} number"
        elif main is None:
            continue
        elif _number_identity(digits) != main[1]:
            # NSN-only comparison, the same basis the B-N44 routing check
            # uses: _phone_key tries UK first, so a NANP number that is
            # also UK-shaped (212-555-0132) comes out as a UK key from
            # its bare form and a US key from its +1 form, and the two
            # forms of one number would false-flag as a mismatch (P2-31).
            problem = f"different from the main phone (ends {main[1][-4:]})"
        else:
            continue
        rows.append({"WhatsApp number": "+" + digits if digits.startswith("44") or (digits.startswith("1") and len(digits) == 11) else digits,
                     "Problem": problem,
                     "Main phone": ("..." + main[1][-4:]) if main else "none found", "Pages": len(pages)})
    if not rows:
        return
    c.add(key="whatsapp-mismatch", module="Local SEO",
          title=f"{len(rows)} WhatsApp number{'s' if len(rows) > 1 else ''} do{'es' if len(rows) == 1 else ''} not match the site's main phone",
          impact=3, effort=1,
          detail="The floating WhatsApp button dials a different number from the one in the header and footer, or a number that is not valid. Chats from the site go to the wrong phone, or nowhere.",
          fix="Set the WhatsApp link to the business's real number, in international format without the + (for example wa.me/447700900123 for 07700 900123), and check it opens a chat with the right account.",
          pages=sorted({u for ps in found.values() for u in ps if u}),
          evidence={"numbers": rows})


def _number_identity(digits: str) -> str | None:
    """Identity of one phone/WhatsApp number for routing comparison.

    A number valid in the UK or the US is keyed by its 10-digit NSN
    (any_nsn): +44 20 7946 0958, 020 7946 0958, tel:2079460958 and
    wa.me/442079460958 are one number, and so are +1 212 555 0132 and
    212 555 0132. The NSN alone (not the _phone_key country) is used
    deliberately: a NANP number that is also UK-shaped would otherwise
    split into a UK key from its bare form and a US key from its +1
    form. A number valid in neither system (for example a UAE mobile)
    is keyed by the last 9 digits with the trunk 0 stripped, so it
    still counts as a distinct number instead of being invisible: the
    last 9 digits are the same in the national form (056 239 4782) and
    the international form (wa.me/971562394782). Shorter digit runs are
    not numbers at all and are left to phone-invalid.
    """
    nsn = any_nsn(digits)
    if nsn is not None:
        return nsn
    d = (digits or "").lstrip("0")
    if len(d) >= 9:
        return "other:" + d[-9:]
    return None


def _wa_numbers(c: Ctx):
    """(digits, from_url, in the header zone) for every WhatsApp link."""
    out = []
    for l in c.links:
        to = l.get("to_url") or ""
        m = WA_ME.search(to) or WA_API.search(to)
        if m:
            out.append((digits_of(m.group(1)), l.get("from_url") or "", (l.get("zone") or "") == "header"))
    return out


def _multi_number_routing(c: Ctx):
    """2+ distinct numbers site-wide while the header CTA dials only one.

    Belle Femme (BF-03): the header Book Appointment always opened the
    Jumeirah WhatsApp while five WhatsApp numbers were in use, with no
    routing. This check is the deterministic part only: it counts the
    distinct numbers and names which one the header CTA points to.
    Whether the routing is actually missing (branch pages, a branch
    picker, a booking form) is a judgement for the AI review, not this
    check. Quiet when the site has one number, when there is no header
    call/WhatsApp CTA at all, or when the header CTAs across the crawl
    cover every number on the site (the CTA rotates per branch page).
    """
    numbers = {}  # identity -> {"display", "kinds", "pages"}

    def record(digits, display, page, kind):
        ident = _number_identity(digits)
        if ident is None:
            return
        slot = numbers.setdefault(ident, {"display": display, "kinds": set(), "pages": set()})
        slot["kinds"].add(kind)
        if page:
            slot["pages"].add(page)
        if len(display) > len(slot["display"]):
            slot["display"] = display

    for p in c.html:
        for raw in (p.get("nap") or {}).get("header_tel") or []:
            record(digits_of(raw), raw, p["url"], "Tel: link")
    for digits, raw, url, tel in _nap_phones(c):
        record(digits, raw[4:] if tel else raw, url, "Tel: link" if tel else "Phone")
    for digits, page, _in_header in _wa_numbers(c):
        record(digits, "+" + digits, page, "WhatsApp")
    if len(numbers) < 2:
        return
    header = set()
    for p in c.html:
        for raw in (p.get("nap") or {}).get("header_tel") or []:
            ident = _number_identity(digits_of(raw))
            if ident is not None:
                header.add(ident)
    for digits, _page, in_header in _wa_numbers(c):
        if in_header:
            ident = _number_identity(digits)
            if ident is not None:
                header.add(ident)
    if not header:
        return  # no header call/WhatsApp CTA at all: nothing routes, nothing to flag here
    if header >= set(numbers):
        return  # the header CTA covers every number on the site
    rows = []
    for ident, v in sorted(numbers.items(), key=lambda kv: (kv[0] not in header, kv[1]["display"])):
        first = sorted(v["pages"])[0] if v["pages"] else ""
        rows.append({"Number": v["display"], "Kind": ", ".join(sorted(v["kinds"])),
                     "Header CTA": "yes" if ident in header else "no",
                     "Pages": len(v["pages"]), "Example page": c.path(first) if first else ""})
    header_desc = " and ".join("..." + numbers[i]["display"][-4:] for i in sorted(header, key=lambda k: numbers[k]["display"]))
    c.add(key="multi-number-routing", module="Local SEO",
          title=f"{len(numbers)} distinct phone/WhatsApp numbers on the site, but the header CTA only ever reaches {header_desc}",
          impact=3, effort=1,
          detail="A visitor who taps the header call or WhatsApp button always reaches the same number, while other numbers appear elsewhere on the site (branch numbers, service numbers, footer). A visitor on a branch or service page can end up messaging the wrong branch. This check only counts the numbers and the header target; whether the site actually routes (a branch picker, per-branch headers, a booking form) needs a human or AI look at the pages.",
          fix="Route the header call/WhatsApp button to the number for the branch or service on the page the visitor is on, or put a branch picker on the button. Keep every number that appears on the site reachable, and remove numbers that are no longer in use.",
          pages=sorted({u for v in numbers.values() for u in v["pages"]}),
          evidence={"numbers": rows[:30]})


# NANP area code -> the major cities it covers. Only codes whose
# coverage can be stated confidently are listed: without an entry the
# check stays quiet rather than guessing. A code covers a metro, so
# the value is a set, not one city (212 is New York, 310 is Los
# Angeles and Santa Monica, 760 is Palm Springs and Palm Desert).
# Spellings are the city names as business_city returns them.
AREA_CODE_CITIES = {
    "201": {"Jersey City", "Hoboken", "Hackensack"},
    "202": {"Washington", "Washington DC"},
    "203": {"Bridgeport", "New Haven", "Stamford", "Greenwich", "Norwalk"},
    "205": {"Birmingham"},
    "206": {"Seattle"},
    "207": {"Portland", "Bangor", "Augusta"},
    "208": {"Boise"},
    "209": {"Stockton", "Modesto"},
    "210": {"San Antonio"},
    "212": {"New York", "New York City"},
    "213": {"Los Angeles"},
    "214": {"Dallas"},
    "215": {"Philadelphia"},
    "216": {"Cleveland"},
    "217": {"Springfield", "Champaign"},
    "218": {"Duluth"},
    "219": {"Gary", "Hammond"},
    "224": {"Evanston", "Schaumburg", "Arlington Heights", "Waukegan"},
    "225": {"Baton Rouge"},
    "228": {"Biloxi", "Gulfport"},
    "229": {"Albany"},
    "231": {"Traverse City", "Muskegon"},
    "234": {"Akron", "Canton"},
    "239": {"Fort Myers", "Naples", "Cape Coral"},
    "240": {"Rockville", "Frederick", "Gaithersburg", "Hagerstown"},
    "248": {"Troy", "Southfield", "Royal Oak"},
    "251": {"Mobile"},
    "252": {"Greenville", "Rocky Mount"},
    "253": {"Tacoma"},
    "254": {"Waco", "Killeen", "Temple"},
    "256": {"Huntsville", "Decatur"},
    "260": {"Fort Wayne"},
    "262": {"Racine", "Kenosha", "Waukesha"},
    "267": {"Philadelphia"},
    "269": {"Kalamazoo", "Battle Creek"},
    "270": {"Owensboro", "Paducah", "Bowling Green"},
    "272": {"Scranton", "Wilkes-Barre"},
    "276": {"Bristol"},
    "281": {"Houston"},
    "301": {"Rockville", "Frederick", "Gaithersburg", "Hagerstown"},
    "302": {"Wilmington", "Dover"},
    "303": {"Denver"},
    "304": {"Charleston", "Huntington", "Morgantown"},
    "305": {"Miami"},
    "309": {"Peoria"},
    "310": {"Los Angeles", "Santa Monica", "Beverly Hills", "Torrance"},
    "312": {"Chicago"},
    "313": {"Detroit"},
    "314": {"St. Louis"},
    "315": {"Syracuse"},
    "316": {"Wichita"},
    "317": {"Indianapolis"},
    "318": {"Shreveport"},
    "319": {"Cedar Rapids"},
    "320": {"St. Cloud"},
    "321": {"Orlando", "Melbourne"},
    "323": {"Los Angeles"},
    "325": {"Abilene", "San Angelo"},
    "330": {"Akron", "Canton"},
    "331": {"Naperville", "Aurora", "Elgin"},
    "334": {"Montgomery"},
    "336": {"Greensboro", "Winston-Salem", "High Point"},
    "337": {"Lafayette"},
    "346": {"Houston"},
    "347": {"New York", "New York City"},
    "351": {"Lowell", "Lawrence", "Haverhill"},
    "352": {"Gainesville", "Ocala"},
    "360": {"Vancouver", "Bellingham", "Olympia"},
    "361": {"Corpus Christi"},
    "385": {"Salt Lake City"},
    "386": {"Daytona Beach", "Deltona", "Palm Coast"},
    "401": {"Providence", "Warwick", "Cranston"},
    "402": {"Omaha", "Lincoln"},
    "404": {"Atlanta"},
    "405": {"Oklahoma City"},
    "406": {"Billings", "Missoula", "Bozeman", "Helena"},
    "407": {"Orlando"},
    "408": {"San Jose"},
    "409": {"Beaumont", "Port Arthur"},
    "410": {"Baltimore"},
    "412": {"Pittsburgh"},
    "413": {"Springfield", "Pittsfield"},
    "414": {"Milwaukee"},
    "415": {"San Francisco"},
    "417": {"Springfield", "Joplin"},
    "419": {"Toledo"},
    "424": {"Los Angeles", "Santa Monica", "Beverly Hills", "Torrance"},
    "425": {"Bellevue", "Everett", "Redmond", "Kirkland"},
    "434": {"Lynchburg", "Charlottesville", "Danville"},
    "435": {"St. George", "Logan", "Cedar City"},
    "440": {"Parma", "Lakewood", "Euclid", "Mentor"},
    "443": {"Baltimore"},
    "445": {"Philadelphia"},
    "469": {"Dallas"},
    "470": {"Atlanta"},
    "478": {"Macon", "Warner Robins"},
    "480": {"Mesa", "Scottsdale", "Tempe", "Chandler", "Gilbert"},
    "484": {"Allentown", "Reading", "Bethlehem"},
    "501": {"Little Rock"},
    "502": {"Louisville"},
    "503": {"Portland"},
    "504": {"New Orleans"},
    "505": {"Albuquerque", "Santa Fe"},
    "507": {"Rochester", "Mankato", "Winona"},
    "508": {"Worcester", "Fall River", "New Bedford"},
    "509": {"Spokane", "Yakima", "Kennewick"},
    "510": {"Oakland", "Berkeley", "Fremont", "Hayward"},
    "512": {"Austin"},
    "513": {"Cincinnati"},
    "515": {"Des Moines"},
    "517": {"Lansing", "Jackson"},
    "518": {"Albany", "Troy", "Schenectady"},
    "520": {"Tucson"},
    "530": {"Redding", "Chico", "Davis"},
    "531": {"Omaha", "Lincoln"},
    "540": {"Roanoke", "Fredericksburg", "Harrisonburg"},
    "541": {"Eugene", "Salem", "Medford", "Bend"},
    "551": {"Jersey City", "Hoboken", "Hackensack"},
    "559": {"Fresno", "Visalia"},
    "561": {"West Palm Beach", "Boca Raton"},
    "562": {"Long Beach", "Downey", "Whittier"},
    "563": {"Davenport", "Bettendorf"},
    "571": {"Arlington", "Alexandria", "Fairfax", "Reston"},
    "573": {"Columbia", "Jefferson City", "Cape Girardeau"},
    "574": {"South Bend", "Elkhart", "Mishawaka"},
    "575": {"Las Cruces", "Roswell", "Hobbs"},
    "580": {"Lawton", "Enid"},
    "585": {"Rochester"},
    "586": {"Warren", "Sterling Heights"},
    "601": {"Jackson"},
    "602": {"Phoenix"},
    "603": {"Manchester", "Nashua", "Concord"},
    "605": {"Sioux Falls", "Rapid City"},
    "606": {"Ashland", "Pikeville"},
    "607": {"Binghamton", "Ithaca", "Elmira"},
    "608": {"Madison"},
    "609": {"Atlantic City", "Trenton", "Vineland"},
    "610": {"Allentown", "Reading", "Bethlehem"},
    "612": {"Minneapolis"},
    "614": {"Columbus"},
    "615": {"Nashville"},
    "616": {"Grand Rapids"},
    "617": {"Boston"},
    "618": {"Belleville", "East St. Louis", "Carbondale"},
    "619": {"San Diego"},
    "620": {"Hutchinson", "Dodge City"},
    "623": {"Glendale", "Peoria", "Surprise"},
    "626": {"Pasadena", "El Monte", "West Covina"},
    "628": {"San Francisco"},
    "630": {"Naperville", "Aurora", "Elgin"},
    "636": {"St. Charles", "O'Fallon"},
    "646": {"New York", "New York City"},
    "650": {"Palo Alto", "San Mateo", "Redwood City", "Mountain View"},
    "651": {"St. Paul"},
    "657": {"Anaheim", "Santa Ana", "Irvine", "Huntington Beach"},
    "661": {"Bakersfield"},
    "667": {"Baltimore"},
    "669": {"San Jose"},
    "678": {"Atlanta"},
    "682": {"Fort Worth", "Arlington"},
    "701": {"Fargo", "Bismarck", "Grand Forks"},
    "702": {"Las Vegas", "Henderson", "North Las Vegas"},
    "703": {"Arlington", "Alexandria", "Fairfax", "Reston"},
    "704": {"Charlotte"},
    "706": {"Augusta", "Columbus", "Athens"},
    "707": {"Santa Rosa", "Napa", "Vallejo", "Eureka"},
    "708": {"Oak Park", "Cicero", "Berwyn"},
    "712": {"Sioux City", "Council Bluffs"},
    "713": {"Houston"},
    "714": {"Anaheim", "Santa Ana", "Irvine", "Huntington Beach"},
    "716": {"Buffalo", "Niagara Falls"},
    "717": {"Harrisburg", "Lancaster", "York"},
    "718": {"New York", "New York City", "Brooklyn", "Queens", "Bronx", "Staten Island"},
    "719": {"Colorado Springs", "Pueblo"},
    "720": {"Denver"},
    "724": {"Greensburg", "New Castle"},
    "725": {"Las Vegas", "Henderson", "North Las Vegas"},
    "727": {"St. Petersburg", "Clearwater", "Largo"},
    "731": {"Jackson"},
    "732": {"New Brunswick", "Edison", "Toms River"},
    "734": {"Ann Arbor", "Ypsilanti", "Livonia"},
    "737": {"Austin"},
    "740": {"Athens", "Lancaster", "Newark"},
    "747": {"Burbank", "Los Angeles"},
    "754": {"Fort Lauderdale", "Hollywood", "Pembroke Pines"},
    "757": {"Virginia Beach", "Norfolk", "Hampton", "Newport News"},
    "760": {"Palm Springs", "Palm Desert", "Oceanside", "Escondido", "Victorville", "Carlsbad"},
    "763": {"Brooklyn Park", "Plymouth", "Maple Grove"},
    "765": {"Lafayette", "Muncie", "Anderson"},
    "769": {"Jackson"},
    "770": {"Atlanta", "Marietta", "Sandy Springs", "Roswell"},
    "772": {"Port St. Lucie", "Fort Pierce", "Vero Beach"},
    "773": {"Chicago"},
    "774": {"Worcester", "Fall River", "New Bedford"},
    "775": {"Reno", "Sparks", "Carson City"},
    "781": {"Waltham", "Quincy", "Braintree"},
    "786": {"Miami"},
    "801": {"Salt Lake City"},
    "802": {"Burlington", "Montpelier", "Rutland"},
    "803": {"Columbia", "Sumter", "Rock Hill"},
    "804": {"Richmond", "Petersburg"},
    "805": {"Santa Barbara", "Ventura", "San Luis Obispo", "Oxnard"},
    "806": {"Amarillo", "Lubbock"},
    "808": {"Honolulu", "Hilo", "Kahului"},
    "810": {"Flint", "Port Huron"},
    "812": {"Evansville", "Bloomington", "Terre Haute"},
    "813": {"Tampa"},
    "814": {"Erie", "Altoona", "State College"},
    "815": {"Rockford", "Joliet"},
    "816": {"Kansas City", "Independence", "St. Joseph"},
    "817": {"Fort Worth", "Arlington"},
    "818": {"Glendale", "Burbank"},
    "828": {"Asheville", "Hickory"},
    "830": {"New Braunfels", "Seguin", "Boerne"},
    "831": {"Monterey", "Santa Cruz", "Salinas"},
    "832": {"Houston"},
    "843": {"Charleston", "Myrtle Beach", "Florence"},
    "845": {"Poughkeepsie", "Newburgh", "Middletown"},
    "847": {"Evanston", "Schaumburg", "Waukegan", "Skokie"},
    "848": {"New Brunswick", "Edison", "Toms River"},
    "850": {"Tallahassee", "Pensacola", "Panama City"},
    "856": {"Camden", "Cherry Hill", "Vineland"},
    "857": {"Boston"},
    "858": {"San Diego"},
    "859": {"Lexington", "Covington"},
    "860": {"Hartford", "New Britain", "Bristol"},
    "862": {"Newark", "Paterson", "East Orange"},
    "863": {"Lakeland", "Winter Haven"},
    "864": {"Greenville", "Spartanburg", "Anderson"},
    "865": {"Knoxville", "Oak Ridge", "Maryville"},
    "870": {"Jonesboro", "Pine Bluff", "El Dorado"},
    "872": {"Chicago"},
    "878": {"Pittsburgh"},
    "901": {"Memphis"},
    "903": {"Tyler", "Longview", "Sherman"},
    "904": {"Jacksonville"},
    "906": {"Marquette", "Sault Ste. Marie", "Escanaba"},
    "907": {"Anchorage", "Fairbanks", "Juneau"},
    "908": {"Elizabeth", "Plainfield", "Somerville"},
    "909": {"San Bernardino", "Ontario", "Pomona", "Rancho Cucamonga"},
    "910": {"Fayetteville", "Wilmington", "Jacksonville"},
    "912": {"Savannah", "Brunswick", "Statesboro"},
    "913": {"Overland Park", "Olathe", "Shawnee"},
    "914": {"Yonkers", "White Plains", "New Rochelle"},
    "915": {"El Paso"},
    "916": {"Sacramento"},
    "917": {"New York", "New York City"},
    "918": {"Tulsa", "Broken Arrow"},
    "919": {"Raleigh", "Durham", "Chapel Hill", "Cary"},
    "920": {"Green Bay", "Appleton", "Oshkosh"},
    "925": {"Concord", "Walnut Creek", "Livermore", "Antioch"},
    "928": {"Flagstaff", "Yuma", "Prescott"},
    "929": {"New York", "New York City", "Brooklyn", "Queens", "Bronx", "Staten Island"},
    "931": {"Clarksville", "Cookeville"},
    "936": {"Conroe", "Huntsville"},
    "937": {"Dayton", "Springfield"},
    "938": {"Huntsville", "Decatur"},
    "940": {"Denton", "Wichita Falls"},
    "941": {"Sarasota", "Bradenton", "Venice"},
    "945": {"Dallas"},
    "947": {"Troy", "Southfield", "Royal Oak"},
    "949": {"Irvine", "Newport Beach", "Laguna Beach", "Mission Viejo"},
    "951": {"Riverside", "Corona", "Moreno Valley", "Temecula", "Murrieta", "Hemet"},
    "952": {"Bloomington", "Eden Prairie", "Burnsville"},
    "954": {"Fort Lauderdale", "Hollywood", "Pembroke Pines"},
    "956": {"McAllen", "Brownsville", "Laredo", "Harlingen"},
    "970": {"Fort Collins", "Grand Junction", "Loveland"},
    "971": {"Portland"},
    "972": {"Dallas"},
    "973": {"Newark", "Paterson", "East Orange"},
    "978": {"Lowell", "Lawrence", "Haverhill"},
    "979": {"College Station", "Bryan", "Lake Jackson"},
    "980": {"Charlotte"},
    "984": {"Raleigh", "Durham", "Chapel Hill", "Cary"},
    "989": {"Saginaw", "Midland", "Bay City"},
}


def _norm_city_name(name: str) -> str:
    """City name with case and punctuation stripped, for comparing the
    business city against the area-code mapping ("New York City" and
    "new york city" are the same city)."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _area_code_city(c: Ctx):
    """The main phone's NANP area code points at a different city than
    the business is in (AM-05: (951) 323-5342 on a Palm Desert site;
    951 covers Riverside County while Palm Desert uses 760).

    VERIFY ONLY, low severity: an area code is often kept after a
    move, so this never asserts a mismatch as fact. It stays quiet
    when the business city is unknown, when the site is not a US one,
    when the main phone has no NANP area code, or when the code has
    no mapping entry.
    """
    # Lazy import: checks.content_integrity imports checks.contact.
    from checks.content_integrity import business_city

    if detect_country(c) != "US":
        return
    city = business_city(c)
    if not city:
        return
    counts: Counter = Counter()
    display: dict[str, str] = {}
    pages: dict[str, set] = {}

    def record(digits: str, shown: str, url: str):
        nsn = us_nsn(digits)
        if nsn and us_valid(nsn):
            counts[nsn] += 1
            if len(shown) > len(display.get(nsn, "")):
                display[nsn] = shown
            pages.setdefault(nsn, set()).add(url)

    # Only numbers the extractor classified as US-shaped, plus tel:
    # links carrying an explicit +1 country code. A bare 10-digit
    # tel: link is ambiguous (tel:2079460958 is a UK number written
    # without its trunk 0) and is left to the other phone checks.
    for p in c.html:
        nap = p.get("nap") or {}
        for raw in nap.get("phones") or []:
            record(digits_of(raw), raw, p["url"])
        for raw in nap.get("tel_links") or []:
            d = digits_of(raw)
            if len(d) == 11 and d.startswith("1"):
                record(d, raw, p["url"])
    if not counts:
        return
    nsn = counts.most_common(1)[0][0]
    code = nsn[:3]
    cities = AREA_CODE_CITIES.get(code)
    if not cities:
        return
    if _norm_city_name(city) in {_norm_city_name(x) for x in cities}:
        return
    covers = ", ".join(sorted(cities))
    c.add(key="phone-area-code-city", module="Local SEO",
          title=f"Phone area code {code} does not match the business city {city} — verify the number",
          impact=1, effort=1, confidence="Likely",
          detail=f"The main phone {display.get(nsn, nsn)} uses area code {code}, which covers {covers}, while the business address says {city}. This is only a prompt to verify: area codes are often kept after a move, so the number may still be right even though the code points elsewhere. Do not change the number on the strength of this alone.",
          fix="Verify the number against the Google Business Profile and the phone bill. If the business moved and kept the old number, leave the number alone and make sure the address is correct everywhere instead.",
          pages=sorted(pages.get(nsn, set())),
          evidence={"phones": [{"Phone": display.get(nsn, nsn), "Area code": code,
                                "Area code covers": covers, "Business city": city}]})


def run(c: Ctx):
    """Each check is wrapped so one failing never stops the others."""
    for step in (_foreign_emails, _phone_invalid, _whatsapp_mismatch, _multi_number_routing, _area_code_city):
        try:
            step(c)
        except Exception:  # noqa: BLE001 - a contact check must never break the audit
            continue
