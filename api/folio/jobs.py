import re
import json
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx

from .engine import ROLE_SIGNALS, _term

PUBLIC_BOARDS = (("stripe", "Stripe"), ("cloudflare", "Cloudflare"), ("khanacademy", "Khan Academy"))


class Description(HTMLParser):
    LINE_TAGS = {"br", "p", "li", "h1", "h2", "h3", "h4", "div"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = False

    def handle_starttag(self, tag, _attrs):
        if tag in ("script", "style"):
            self.hidden = True
        if tag in self.LINE_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = False
        if tag in self.LINE_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

    def text(self) -> str:
        return "\n".join(line.strip() for line in "".join(self.parts).splitlines() if line.strip())


def safe_url(value: str) -> str:
    if not value:
        return ""
    target = urlsplit(value)
    if (target.scheme != "https" or not target.hostname or target.username is not None
            or target.password is not None or any(ord(c) < 33 for c in value)):
        raise ValueError("Use an HTTPS posting URL.")
    return value


def job_json(endpoint: str, params: dict) -> dict:
    with httpx.Client(timeout=4, trust_env=False, follow_redirects=False) as client:
        with client.stream("GET", endpoint, params=params) as response:
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > 2_000_000:
                    raise ValueError("The posting is too large to import.")
    result = json.loads(data)
    if not isinstance(result, dict):
        raise ValueError("The job board response is unavailable.")
    return result


@lru_cache(maxsize=18)
def public_board(slug: str, company: str, _window: int) -> list[dict]:
    endpoint = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
    try:
        result = job_json(endpoint, {})
    except (httpx.HTTPError, ValueError):
        return []
    items = []
    postings = result.get("jobs")
    if not isinstance(postings, list):
        return items
    for item in postings[:1500]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), int) or not isinstance(item.get("title"), str):
            continue
        location = item.get("location")
        items.append({"id": f"{slug}-{item['id']}", "company": company, "title": item["title"][:180],
                      "location": str(location.get("name") or "")[:150] if isinstance(location, dict) else "",
                      "url": f"https://job-boards.greenhouse.io/{slug}/jobs/{item['id']}"})
    return items


def recommended_openings(roles: list[dict]) -> list[dict]:
    if not roles:
        return []
    window = int(time.time()) // 300
    with ThreadPoolExecutor(max_workers=len(PUBLIC_BOARDS)) as pool:
        boards = list(pool.map(lambda board: public_board(*board, window), PUBLIC_BOARDS))
    ranked = []
    for posting in (item for board in boards for item in board):
        for index, role in enumerate(roles):
            title = role["title"]
            signals = ROLE_SIGNALS.get(title)
            if not signals:
                continue
            aliases, _skills = signals
            if any(_term(term).search(posting["title"]) for term in (title, *aliases)):
                ranked.append((index, {**posting, "role": title}))
                break
    matches = []
    for index in range(len(roles)):
        matches.extend([posting for rank, posting in ranked if rank == index][:3])
    return matches


def import_job(value: str) -> dict:
    target = urlsplit(safe_url(value))
    if target.port not in (None, 443):
        raise ValueError("Use a public posting URL from Greenhouse or Lever.")
    gh = re.fullmatch(r"/([a-zA-Z0-9_-]{1,90})/jobs/([0-9]{1,20})/?", target.path)
    lever = re.fullmatch(r"/([a-zA-Z0-9_-]{1,90})/([0-9A-Fa-f-]{36})/?", target.path)
    if target.hostname in {"boards.greenhouse.io", "job-boards.greenhouse.io"} and gh:
        company, id = gh.groups()
        source = "Greenhouse"
        endpoint = f"https://boards-api.greenhouse.io/v1/boards/{company}/jobs/{id}"
    elif target.hostname == "jobs.lever.co" and lever:
        company, id = lever.groups()
        source = "Lever"
        endpoint = f"https://api.lever.co/v0/postings/{company}/{id}"
    else:
        raise ValueError("This posting source is unavailable for URL import. Paste its description instead.")

    # The network target is constructed from an official fixed origin and validated identifiers.
    result = job_json(endpoint, {"mode": "json"} if lever else {})
    if source == "Greenhouse":
        title = result.get("title")
        company = result.get("company_name") or company
        parser = Description()
        parser.feed(unescape(result.get("content", "")))
        description = parser.text()
    else:
        title = result.get("text")
        parts = [result.get("descriptionPlain") or ""]
        for section in result.get("lists") or []:
            parser = Description()
            parser.feed(section.get("content", ""))
            parts.extend([section.get("text") or "", parser.text()])
        parts.append(result.get("additionalPlain") or "")
        description = "\n\n".join(part for part in parts if part)
    if not title or not description:
        raise ValueError("The posting did not contain a usable title and description.")
    return {"title": str(title)[:180], "company": str(company)[:180], "description": description[:35000],
            "url": value, "source": source}
