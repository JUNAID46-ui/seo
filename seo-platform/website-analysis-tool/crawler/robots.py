"""robots.txt evaluation with Google's rules: user-agent groups, longest match wins, * and $ wildcards.

Python's urllib.robotparser does not support wildcards, so this is a small dedicated parser.
"""
import re


def parse_groups(txt: str) -> list[dict]:
    groups, cur, last_ua = [], None, False
    for raw in (txt or "").splitlines():
        line = raw.split("#", 1)[0].strip()
        m = re.match(r"^([A-Za-z-]+)\s*:\s*(.*)$", line)
        if not m:
            continue
        key, val = m.group(1).lower(), m.group(2).strip()
        if key == "user-agent":
            if not last_ua:
                cur = {"agents": [], "rules": []}
                groups.append(cur)
            cur["agents"].append(val.lower())
            last_ua = True
        else:
            last_ua = False
            if cur is not None and key in ("allow", "disallow"):
                cur["rules"].append((key == "allow", val))
    return groups


def allows(txt: str, agent: str, path: str = "/") -> tuple[bool, str | None]:
    groups = parse_groups(txt)
    a = agent.lower()
    matched = [g for g in groups if any(x != "*" and x in a and (len(x) > 3 or x == a) for x in g["agents"])]
    if not matched:
        matched = [g for g in groups if "*" in g["agents"]]
    best = None
    for allow, rule in (r for g in matched for r in g["rules"]):
        if not rule:
            continue
        pattern = "^" + re.escape(rule).replace(r"\*", ".*")
        if pattern.endswith(r"\$"):
            pattern = pattern[:-2] + "$"
        if re.match(pattern, path):
            if best is None or len(rule) > len(best[1]) or (len(rule) == len(best[1]) and allow):
                best = (allow, rule)
    if best is None:
        return True, None
    return best[0], f"{'Allow' if best[0] else 'Disallow'}: {best[1]}"
