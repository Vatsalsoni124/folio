"""Convert explicit hiring correspondence into bounded, reviewable evidence."""

import hashlib
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from email import policy
from email.message import EmailMessage
from email.parser import Parser
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.parser import parse as parse_date


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "head", "blockquote"}:
            self.hidden += 1
        elif not self.hidden and tag in {"p", "div", "section", "br", "li", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "head", "blockquote"}:
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden and tag in {"p", "div", "li"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def visible_text(html):
    parser = VisibleText()
    parser.feed(html)
    return "".join(parser.parts)


def clean(text, limit=200):
    return " ".join("".join(c for c in str(text) if c.isprintable() or c.isspace()).split())[:limit]


def normalized(value):
    text = unicodedata.normalize("NFKC", value or "").casefold()
    return " ".join(re.findall(r"[^\W_]+(?:[+#]+(?=\W|$))?", text, re.UNICODE))


def stable_reference(value):
    return re.sub(r"[^a-z0-9]", "", value.casefold()) if value else ""


STATUS_PATTERNS = {
    "applied": r"\b(?:thank you for (?:applying|your application)|we (?:have |just )?received your application|application (?:has been |was )?(?:received|submitted)|successfully applied)\b",
    "pending_response": r"\b(?:application (?:is )?pending(?: a)? response|we are awaiting (?:a|the|your) response)\b",
    "under_review": r"\b(?:your application (?:is |remains )?under review|we are (?:currently )?reviewing your application|application (?:has )?moved (?:to|into) (?:the )?review)\b",
    "shortlisted": r"\b(?:you (?:have been|are) shortlisted|shortlisted (?:you|your application)|you(?:'ve| have) made (?:the|our) shortlist|selected (?:you )?for (?:the )?next (?:stage|round))\b",
    "assessment_scheduled": r"\b(?:assessment (?:is |has been )?scheduled|(?:invite|inviting) you to (?:complete|take) (?:an? |the |our )?(?:assessment|test)|please complete (?:the |your |our )?(?:assessment|coding test))\b",
    "interview_scheduled": r"\b(?:interview (?:is |has been )?(?:scheduled|confirmed)|(?:scheduled|confirmed) (?:your|the) interview|invite you (?:to|for) (?:an? |the )?interview|your interview (?:will take place|is on))\b",
    "interview_completed": r"\b(?:thank you for (?:interviewing|attending (?:your |the )?interview)|interview (?:is |has been )?completed|thank you for taking (?:the |your )?time to interview)\b",
    "offer_received": r"\b(?:we are (?:pleased|excited|delighted) to offer you|we(?:'re| are) offering you (?:the|a) (?:position|role|job)|your (?:job|employment) offer|offer of employment|job offer[: \-])\b",
    "rejected": r"\b(?:we (?:will not|won't|cannot|can't|are unable to|are not able to|have decided not to) (?:move|proceed|continue) (?:forward )?(?:with (?:your application|your candidacy)|with you)|your application (?:was |has been )?(?:declined|rejected|unsuccessful)|you (?:were|have) not (?:been )?selected|we (?:have )?(?:decided|chosen) to (?:move|proceed) (?:forward )?with other candidates)\b",
    "withdrawn": r"\b(?:your application (?:has been |was |is )?withdrawn|we (?:have )?processed your withdrawal|we (?:have )?received your (?:application )?withdrawal)\b",
}

RECRUITMENT_CUE = re.compile(r"\b(?:recruit(?:er|ing|ment)|hiring|application|applying|candidate|interview|assessment|job offer|talent acquisition)\b", re.I)
NEGATED_CUE = re.compile(r"\b(?:not scheduled|not confirmed|not an offer|example|template|automated summary|job alert|jobalert)\b", re.I)
WEB_LINK = re.compile(r"https?://[^\s<>]+", re.I)
PLATFORM_DOMAINS = {
    "linkedin.com": "LinkedIn",
    "indeed.com": "Indeed",
    "indeed.co.in": "Indeed",
    "indeed.co.uk": "Indeed",
    "indeedmail.com": "Indeed",
    "naukri.com": "Naukri",
    "glassdoor.com": "Glassdoor",
    "greenhouse.io": "Greenhouse",
    "lever.co": "Lever",
    "myworkday.com": "Workday",
    "myworkdayjobs.com": "Workday",
    "ashbyhq.com": "Ashby",
}

MONTHS = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
ISO_DATETIME = re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|\s*[+-]\d{2}:?\d{2})?\b", re.I)
HUMAN_DATETIME = re.compile(
    rf"\b(?:{MONTHS}\s+\d{{1,2}}(?:st|nd|rd|th)?\s*,?\s*\d{{4}}|\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTHS}\s+\d{{4}})"
    r"\s*(?:,|at|–|—|-)?\s*\d{1,2}(?::\d{2})\s*(?:am|pm|a\.m\.|p\.m\.)?(?:\s*(?:UTC|GMT|[+-]\d{2}:?\d{2}))?",
    re.I,
)


def _date_evidence(line, tz_name):
    match = ISO_DATETIME.search(line) or HUMAN_DATETIME.search(line)
    if not match:
        return None
    try:
        date = parse_date(match.group())
        if not date.tzinfo:
            if not tz_name:
                return None
            zone = ZoneInfo(tz_name)
            local = date.replace(tzinfo=zone)
            if local.utcoffset() != local.replace(fold=1).utcoffset():
                return None
            date = local
        return date.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError, ZoneInfoNotFoundError):
        return None


def _field(lines, pattern):
    for line in lines:
        match = re.match(pattern, line, re.I)
        if match:
            return clean(match[1], 180)
    return ""


def _date_header(header):
    try:
        message_date = parsedate_to_datetime(header)
        if message_date.tzinfo:
            date = message_date.astimezone(timezone.utc)
            if date <= datetime.now(timezone.utc) + timedelta(hours=24):
                return date.isoformat()
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def extract_email(content, source, tz_name=None, provider_id=None, received_at=None):
    try:
        if re.match(r"^\s*(?:from|to|date|subject|message-id|mime-version|content-type|received|return-path):", content, re.I):
            message = Parser(policy=policy.default).parsestr(content.strip())
        else:
            message = EmailMessage()
            message.set_content(content)
        part = message.get_body(preferencelist=("plain", "html"))
    except (RecursionError, LookupError, UnicodeError, ValueError):
        return None
    subject = clean(message["subject"] or "", 250)
    sender = str(message["from"] or "")
    message_id = clean(message["message-id"] or "", 250)
    received_at = received_at or _date_header(message["date"])
    if not part or part.get_content_disposition() == "attachment":
        return None
    try:
        body = part.get_content()
    except (LookupError, UnicodeError, ValueError):
        body = part.get_payload(decode=True) or b""
    if isinstance(body, bytes):
        body = body.decode("utf-8", "replace")
    if part.get_content_type() == "text/html":
        body = visible_text(body)

    text_lines = []
    for raw_line in body[:64000].splitlines():
        line = clean(raw_line, 450)
        if not line or line.startswith(">"):
            continue
        if re.match(r"^On .+ wrote:$", line, re.I) or line == "-----Original Message-----":
            break
        text_lines.append(line)

    sentences = [subject] + [sentence for line in text_lines for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line)]
    if not RECRUITMENT_CUE.search("\n".join(sentences)):
        return None
    matches = {}
    for status, pattern in STATUS_PATTERNS.items():
        match = next((line for line in sentences if not NEGATED_CUE.search(line) and re.search(pattern, line, re.I)), "")
        if match:
            matches[status] = clean(WEB_LINK.sub("[link]", match), 320)
    if not matches:
        return None

    company = _field(text_lines, r"^(?:company|employer|organization)\s*:\s*(.{2,200})$")
    title = _field(text_lines, r"^(?:job title|position|role|job)\s*:\s*(.{2,200})$")
    if not (company and title):
        context = re.search(
            r"\b(?:thank you for applying (?:for|to)|application for|interview for) (?:the )?(.{2,100}?) (?:position |role )?(?:at|with) ([\w&.' -]{2,75})(?:[.!]|$)",
            "\n".join(sentences),
            re.I,
        )
        if context:
            title = title or clean(context[1], 180)
            company = company or clean(context[2], 180).rstrip(".")
    reference = _field(text_lines, r"^(?:(?:application|job|position|requisition|req\.?|candidate)\s*(?:id|ref(?:erence)?|number|#))\s*(?:[:#]\s*)?([A-Z0-9][A-Z0-9_./-]{2,48})\b")
    if not reference:
        reference = _field([subject], r"^.*?\b(?:application|req(?:uisition)?)\s*(?:id|ref(?:erence)?|#)\s*[:#]?\s*([A-Z0-9][A-Z0-9_.-]{2,48})\b")

    domain = parseaddr(sender)[1].partition("@")[2].casefold()
    platform = next((name for host, name in PLATFORM_DOMAINS.items() if domain == host or domain.endswith("." + host)), "")
    declared_platform = _field(text_lines, r"^(?:source|platform)\s*:\s*(.{2,50})$")
    if not platform and source == "manual":
        platform = next((name for name in PLATFORM_DOMAINS.values() if normalized(name) == normalized(declared_platform)), "")
    interview_at = next((date for line in sentences if re.search(r"\b(?:interview|appointment|when)\b", line, re.I) and (date := _date_evidence(line, tz_name))), None)
    deadline_at = next((date for line in sentences if re.search(r"\b(?:deadline|due by|complete by|submit by|respond by)\b", line, re.I) and (date := _date_evidence(line, tz_name))), None)
    next_steps = next((clean(WEB_LINK.sub("[link]", line), 350) for line in sentences if re.match(r"^(?:next steps?\b|please (?:confirm|reply|submit|complete|schedule|send)\b)", line, re.I)), "")
    status = next(iter(matches)) if len(matches) == 1 else None
    evidence = list(dict.fromkeys(matches.values()))[:5]
    content_digest = hashlib.sha256(normalized("\n".join([subject, *text_lines])).encode()).hexdigest()
    return {
        "source": source,
        "platform": platform,
        "subject": subject,
        "source_message_reference": message_id or clean(provider_id or "", 250) or f"Body fingerprint {content_digest[:16]}",
        "message_key": message_id.casefold() or (f"{source}:{provider_id}" if provider_id else content_digest),
        "content_digest": content_digest,
        "received_at": received_at,
        "status": status,
        "possible_statuses": list(matches),
        "company": company,
        "title": title,
        "reference": reference,
        "interview_at": interview_at,
        "deadline_at": deadline_at,
        "next_steps": next_steps,
        "evidence": evidence,
    }
