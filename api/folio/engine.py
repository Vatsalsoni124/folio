from __future__ import annotations

import os
import re
from collections import Counter
from functools import lru_cache
from math import isfinite

from .engine_documents import export_resume, parse_document, parse_text
from .engine_revisions import revise

__all__ = ['analyze', 'export_resume', 'parse_document', 'parse_text', 'revise']

WEIGHTS = {'required_skills': 30, 'experience': 25, 'keywords': 15, 'formatting': 15, 'quality': 10, 'qualifications': 5}
LABELS = {'required_skills': 'Required skills', 'experience': 'Experience relevance', 'keywords': 'Keyword coverage',
          'formatting': 'Parsing and formatting', 'quality': 'Resume quality', 'qualifications': 'Qualifications'}

ALIASES = {
    'Python': ('python',), 'JavaScript': ('javascript', 'js', 'ecmascript'), 'TypeScript': ('typescript', 'ts'),
    'Java': ('java',), 'C++': ('c++', 'cpp'), 'C#': ('c#', 'c sharp'), 'Golang': ('golang',), 'Rust': ('rust',),
    'React': ('react', 'react.js', 'reactjs'), 'Next.js': ('next.js', 'nextjs', 'next js'),
    'Node.js': ('node.js', 'nodejs', 'node js'), 'Vue': ('vue', 'vue.js', 'vuejs'), 'Angular': ('angular',),
    'FastAPI': ('fastapi', 'fast api'), 'Django': ('django',), 'Spring Boot': ('spring boot',),
    'SQL': ('sql', 'structured query language'), 'PostgreSQL': ('postgresql', 'postgres'), 'MySQL': ('mysql',),
    'SQLite': ('sqlite',), 'MongoDB': ('mongodb', 'mongo db'), 'Redis': ('redis',), 'GraphQL': ('graphql',),
    'REST APIs': ('rest apis', 'rest api', 'restful api', 'restful apis', 'restful services'),
    'Docker': ('docker',), 'Kubernetes': ('kubernetes', 'k8s'), 'Terraform': ('terraform',), 'Linux': ('linux',),
    'Git': ('git',), 'CI/CD': ('ci/cd', 'continuous integration and delivery', 'continuous integration', 'continuous delivery'),
    'GitHub Actions': ('github actions',), 'AWS': ('aws', 'amazon web services'),
    'Azure': ('azure', 'microsoft azure'), 'GCP': ('gcp', 'google cloud platform', 'google cloud'),
    'HTML': ('html', 'html5'), 'CSS': ('css', 'css3'), 'Tailwind CSS': ('tailwind css', 'tailwindcss'),
    'Figma': ('figma',), 'Adobe Photoshop': ('adobe photoshop', 'photoshop'), 'Adobe Illustrator': ('adobe illustrator', 'illustrator'),
    'Design systems': ('design systems', 'design system'), 'UX research': ('ux research', 'user experience research', 'user research'),
    'Usability testing': ('usability testing', 'user testing'), 'Prototyping': ('prototyping', 'interactive prototyping'),
    'Interaction design': ('interaction design',), 'Accessibility': ('accessibility', 'a11y'), 'WCAG': ('wcag',),
    'Information architecture': ('information architecture',), 'Wireframing': ('wireframing', 'wireframes'),
    'Excel': ('excel', 'microsoft excel'), 'Google Sheets': ('google sheets',), 'Tableau': ('tableau',),
    'Power BI': ('power bi', 'powerbi'), 'Salesforce': ('salesforce',), 'HubSpot': ('hubspot',), 'Jira': ('jira',),
    'Data visualization': ('data visualization', 'data visualisation'), 'Data analysis': ('data analysis', 'data analytics'),
    'Machine learning': ('machine learning',), 'Natural language processing': ('natural language processing', 'nlp'),
    'PyTorch': ('pytorch',), 'TensorFlow': ('tensorflow',), 'Statistics': ('statistics', 'statistical analysis'),
    'A/B testing': ('a/b testing', 'ab testing', 'split testing'), 'ETL': ('etl', 'extract transform load'),
    'Agile': ('agile',), 'Scrum': ('scrum',), 'Project management': ('project management', 'project planning'),
    'Product management': ('product management',), 'Stakeholder management': ('stakeholder management',),
    'Budgeting': ('budgeting', 'budget management'), 'Financial modeling': ('financial modeling', 'financial modelling'),
    'Financial reporting': ('financial reporting',), 'Forecasting': ('forecasting',), 'Accounting': ('accounting',),
    'Customer service': ('customer service', 'customer support', 'client service'),
    'Account management': ('account management',), 'Lead generation': ('lead generation', 'prospecting'),
    'Copywriting': ('copywriting', 'copy writing'), 'Content strategy': ('content strategy',),
    'SEO': ('seo', 'search engine optimization', 'search engine optimisation'), 'Google Analytics': ('google analytics',),
    'Supply chain management': ('supply chain management', 'supply-chain management'),
    'Inventory management': ('inventory management', 'stock control'), 'Quality assurance': ('quality assurance',),
    'Unit testing': ('unit testing', 'unit tests'), 'Integration testing': ('integration testing', 'integration tests'),
}
ACTION = re.compile(r'^(?:[•●▪*–—-]\s*)?(?:achieved|analyzed|analysed|automated|built|coached|collaborated|created|delivered|designed|developed|directed|established|evaluated|founded|generated|grew|implemented|improved|increased|introduced|launched|led|maintained|managed|mentored|organized|organised|optimized|planned|produced|reduced|researched|resolved|reviewed|scaled|shipped|simplified|supported|tested|trained|wrote)\b', re.I)
NEGATED = re.compile(r'(?:\bno\b|\bnot\s+(?:yet\s+)?(?:familiar|experienced|proficient|trained|used|claim)|\bwithout\b|\black(?:s|ing)?\b|\blearning\b|\bstudying\b|\baspiring\b)\b[^.;:|]{0,54}$', re.I)
PLANNED = re.compile(r'^\s*\(?\s*(?:coursework planned|certification pending|in progress|expected graduation|not completed|planned)\b', re.I)
QUALIFICATIONS = {
    "Bachelor's degree": r"\b(?:bachelor(?:['’]s)?(?: degree)?|b\.?(?:a|sc|s|e|tech)\.?)(?=\W|$)",
    "Master's degree": r"\b(?:master(?:['’]s)?(?: degree)?|m\.?(?:a|sc|s|e|tech|ba)\.?)(?=\W|$)",
    'Doctorate': r'\b(?:ph\.?d\.?|doctorate|doctoral degree)(?=\W|$)',
    'PMP': r'\b(?:pmp|project management professional)\b',
    'CPA': r'\b(?:cpa|certified public accountant)\b',
    'Chartered Accountant': r'\bchartered accountant\b',
    'Registered Nurse': r'\b(?:registered nurse|RN license|RN licence)\b',
    'Security clearance': r'\b(?:active\s+)?(?:top secret |secret )?security clearance\b',
    'Driver’s license': r"\bdriver(?:s|['’]s)? licen[cs]e\b",
}
STOP = set('a about above across after all also an and any are as at be been being both by can candidate company days do does each experience familiar familiarity for from have having here how if in include including into is it its job knowledge looking may minimum must necessary need new no not of on one or our people position preferred proficiency professional provide required requirements responsibilities role should skills some such team than that the their them they this through to under up use used using want we what when where which who will with work working would year years you your'.split())
REQUIRED_HEADING = re.compile(r'^(?:requirements|qualifications|minimum (?:requirements|qualifications)|(?:essential|required|core) (?:skills|qualifications|requirements)|what you(?:’|\x27)ll need|what you bring|must[- ]haves?|required)\s*:?', re.I)
PREFERRED_HEADING = re.compile(r'^(?:(?:preferred|desired|bonus|optional) (?:skills|requirements|qualifications)|nice[- ]to[- ]haves?|preferred|bonus)\s*:?', re.I)
RESPONSIBILITY_HEADING = re.compile(r'^(?:responsibilities|duties|what you(?:’|\x27)ll do)(?:\s*:\s*|$)', re.I)
OTHER_HEADING = re.compile(r'^(?:about (?:us|the role)|benefits|compensation|what we offer|location|how to apply)(?:\s*:\s*|$)', re.I)
PREFERRED_LINE = re.compile(r'\b(?:preferred|optional|a plus|nice to have|bonus|desirable)\b', re.I)
REQUIRED_LINE = re.compile(r'\b(?:required|requirements include|must have|minimum|essential|proficiency in|experience (?:in|with)|knowledge of|proficient in)\b', re.I)
BULLET = re.compile(r'^[•●▪*–—-]\s*|^\d+[.)]\s+')


@lru_cache(maxsize=512)
def _term(term: str) -> re.Pattern:
    return re.compile(rf'(?<!\w){re.escape(term)}(?!\w)', re.I)


def _evidence(term: str, line: str) -> bool:
    return any(_affirmed(line, match) for match in _term(term).finditer(line))


def _affirmed(line: str, match: re.Match) -> bool:
    prefix = line[max(0, match.start() - 90):match.start()]
    suffix = line[match.end():match.end() + 45]
    if _negated(prefix) or PLANNED.match(suffix):
        return False
    # These names also occur as ordinary verbs in CVs.
    verb_suffix = {'react': r'\s+(?:to|quickly)\b', 'excel': r'\s+(?:at|quickly)\b'}.get(match.group().casefold())
    return not (verb_suffix and re.match(verb_suffix, suffix, re.I))


def _negated(prefix: str) -> bool:
    return bool(NEGATED.search(re.split(r'\b(?:but|however|although)\b', prefix, flags=re.I)[-1]))


def _known_skills(line: str) -> dict[str, str]:
    detected = {}
    for skill, aliases in ALIASES.items():
        match = next((alias for alias in aliases if _evidence(alias, line)), None)
        if match:
            detected[skill] = match
    # A compound like “Tailwind CSS” only supplies evidence for the compound unless CSS appears independently.
    if 'Tailwind CSS' in detected and not _evidence('css', _term('tailwind css').sub('', line)):
        detected.pop('CSS', None)
    return detected


ROLE_SIGNALS = {
    "Software Engineer": (("software developer", "full stack developer", "full stack engineer"),
                          ("JavaScript", "TypeScript", "Java", "Python", "Unit testing")),
    "Frontend Developer": (("front end engineer", "front-end engineer", "frontend engineer", "web developer"),
                           ("React", "Next.js", "Angular", "Vue", "HTML", "CSS")),
    "Backend Engineer": (("backend developer", "back end engineer", "api developer"),
                         ("FastAPI", "Django", "Spring Boot", "Node.js", "REST APIs", "PostgreSQL")),
    "Platform Engineer": (("devops engineer", "site reliability engineer", "infrastructure engineer"),
                          ("Kubernetes", "Terraform", "Docker", "Linux", "CI/CD", "AWS", "Azure", "GCP")),
    "Data Analyst": (("business intelligence analyst", "reporting analyst", "bi analyst"),
                     ("Data analysis", "Data visualization", "Excel", "Tableau", "Power BI", "SQL")),
    "Data Engineer": (("analytics engineer", "data platform engineer", "etl developer"),
                      ("ETL", "SQL", "Python", "PostgreSQL")),
    "Machine Learning Engineer": (("data scientist", "applied scientist", "ml engineer"),
                                  ("Machine learning", "PyTorch", "TensorFlow", "Statistics", "Natural language processing")),
    "Product Designer": (("ux designer", "ui designer", "user experience designer"),
                         ("Figma", "Interaction design", "Design systems", "Prototyping", "Wireframing")),
    "UX Researcher": (("user researcher", "user experience researcher", "design researcher"),
                      ("UX research", "Usability testing", "Information architecture")),
    "Product Manager": (("product owner",), ("Product management", "A/B testing", "Stakeholder management")),
    "Project Coordinator": (("project manager", "program coordinator", "program manager"),
                            ("Project management", "Agile", "Scrum", "Stakeholder management")),
    "Financial Analyst": (("finance analyst", "accountant", "financial accountant"),
                          ("Accounting", "Financial modeling", "Financial reporting", "Forecasting", "Budgeting")),
    "Content Marketing Specialist": (("content strategist", "copywriter", "seo specialist", "marketing manager"),
                                    ("Copywriting", "Content strategy", "SEO", "Google Analytics")),
    "Customer Support Specialist": (("customer service representative", "support agent", "customer success specialist"),
                                    ("Customer service", "Salesforce", "HubSpot", "Account management")),
    "Sales Development Representative": (("sales representative", "business development representative", "account executive"),
                                         ("Lead generation", "Account management", "Salesforce", "HubSpot")),
    "Supply Chain Analyst": (("logistics coordinator", "operations analyst", "inventory analyst"),
                             ("Supply chain management", "Inventory management", "Forecasting", "Excel")),
    "QA Engineer": (("quality assurance engineer", "software tester", "test engineer"),
                    ("Quality assurance", "Integration testing", "Unit testing")),
}


def role_suggestions(parsed: dict, profile: dict | None = None) -> list[dict]:
    sections = parsed.get("sections", [])
    lines = [(section.get("name", ""), line) for section in sections for line in section.get("lines", [])]
    ranked = []
    for title, (aliases, related) in ROLE_SIGNALS.items():
        named = next((term for term in (title, *aliases)
                      if any(_evidence(term, line) for _section, line in lines)), None)
        named_work = next((term for term in (title, *aliases)
                           if any(_section in {"experience", "projects"} and _evidence(term, line)
                                  for _section, line in lines)), None)
        evidence = [skill for skill in related if any(_evidence(alias, line)
                    for _section, line in lines for alias in ALIASES.get(skill, (skill,)))]
        # A target role in the user's profile is an explicit preference; other roles need resume evidence.
        preferred = any(_term(title).search(value) or any(_term(alias).search(value) for alias in aliases)
                        for value in (profile or {}).get("target_roles", []) if isinstance(value, str))
        if preferred or named or len(evidence) >= 3:
            score = 100 * preferred + 14 * bool(named_work) + 5 * bool(named) + 2 * len(evidence)
            ranked.append((score, {"title": title, "skills": evidence[:4], "source": "profile" if preferred else "resume"}))

    for value in (profile or {}).get("target_roles", []):
        if (not isinstance(value, str) or not value.strip() or
                any(_term(term).search(value) for title, (aliases, _related) in ROLE_SIGNALS.items() for term in (title, *aliases))):
            continue
        ranked.append((100, {"title": value.strip()[:80], "skills": [], "source": "profile"}))

    ranked.sort(key=lambda match: match[0], reverse=True)
    return [role for _, role in ranked[:3]]


def _skills_from_list(line: str) -> list[str]:
    phrase = re.sub(r'^(?:skills?\s*:\s*|(?:experience (?:with|in)|proficiency in|knowledge of|proficient in|must have)\s+)', '', line, flags=re.I)
    items = re.split(r'[,;|]|\s+and\s+', phrase, flags=re.I)
    found = []
    for item in items[:24]:
        cleaned = re.sub(r'\s+(?:is (?:required|preferred)|required|preferred|a plus)$', '', item.strip(' .:()'), flags=re.I)
        words = cleaned.split()
        if (1 <= len(words) <= 4 and 2 <= len(cleaned) <= 45 and not _known_skills(cleaned)
                and all(re.fullmatch(r'[\w+#/.&-]+', word) for word in words)
                and not any(word.casefold() in STOP or word.isdigit() for word in words)
                and not any(re.search(pattern, cleaned, re.I) for pattern in QUALIFICATIONS.values())
                and not ACTION.match(cleaned)):
            found.append(cleaned)
    return found


def _job_clauses(job: str):
    mode = None
    for raw in job.splitlines():
        line = BULLET.sub('', raw.strip()).strip()
        if not line:
            continue
        heading = REQUIRED_HEADING.match(line) or PREFERRED_HEADING.match(line)
        if heading and (line[heading.end():].startswith(' ') or heading.end() == len(line) or ':' in heading.group()):
            mode = 'required' if REQUIRED_HEADING.match(line) else 'preferred'
            line = line[heading.end():].strip(' :–—-')
        elif role_heading := RESPONSIBILITY_HEADING.match(line):
            mode = 'responsibility'
            line = line[role_heading.end():]
        elif other_heading := OTHER_HEADING.match(line):
            mode = 'other'
            line = line[other_heading.end():]
        for clause in re.split(r'(?<=[.!?])\s+(?=[A-Z])', line):
            if clause:
                preference = ('preferred' if PREFERRED_LINE.search(clause) else 'required' if REQUIRED_LINE.search(clause) else mode)
                yield preference, clause


def _job_requirements(job: str) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    required: dict[str, str] = {}
    preferred: dict[str, str] = {}
    qualifications: dict[str, str] = {}
    for preference, line in _job_clauses(job):
        if preference not in {'required', 'preferred'}:
            continue
        target = preferred if preference == 'preferred' else required
        skills = _known_skills(line)
        for skill in _skills_from_list(line):
            existing = next((key for key in [*required, *preferred] if key.casefold() == skill.casefold()), skill)
            skills.setdefault(existing, skill)
        for skill, alias in skills.items():
            if len(target) >= 60:
                break
            target.setdefault(skill, alias)
        if preference == 'required':
            for qualification, pattern in QUALIFICATIONS.items():
                if (match := re.search(pattern, line, re.I)) and not _negated(line[:match.start()]):
                    qualifications[qualification] = match.group()
    # Phrases with no eligibility cue are not represented as mandatory requirements.
    # Preserve their useful context as preferred cues when no structured requirement can be inferred.
    if not required and not preferred:
        preferred = _known_skills(job)
    for skill in required:
        preferred.pop(skill, None)
    return required, preferred, qualifications


def _words(text: str) -> list[str]:
    return [word for word in re.findall(r"[a-z][a-z'-]{2,}", text.casefold()) if word not in STOP]


def _keyword_candidates(job: str, skills: list[str]) -> list[str]:
    excluded = {word for skill in skills for alias in ALIASES.get(skill, (skill,)) for word in _words(alias)}
    excluded.update(word for qualification in QUALIFICATIONS for word in _words(qualification))
    clauses = ' '.join(clause for preference, clause in _job_clauses(job) if preference != 'other')
    return [word for word, _ in Counter(word for word in _words(clauses) if word not in excluded).most_common(14)]


@lru_cache(maxsize=1)
def _sentencizer():
    try:
        import spacy

        pipeline = spacy.blank('en')
        pipeline.add_pipe('sentencizer')
        return pipeline
    except ImportError:
        return None


def _sentences(text: str) -> list[str]:
    pipeline = _sentencizer()
    if pipeline and text:
        return [sentence.text.strip() for sentence in pipeline(text).sents]
    return [sentence.strip() for sentence in re.split(r'(?<=[.!?])\s+|\n+', text) if sentence.strip()]


@lru_cache(maxsize=2)
def _embedding_model(path: str):
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(path, device='cpu', local_files_only=True, trust_remote_code=False)


def _semantic_candidates(missing: list[str], lines: list[str]) -> tuple[list[dict], str | None]:
    model_path = os.environ.get('FOLIO_EMBEDDING_MODEL')
    if not model_path or not missing or not lines:
        return [], None
    query = missing[:16]
    examples = list(dict.fromkeys(line[:400] for line in lines if len(line.split()) >= 4))[:64]
    if not examples:
        return [], None
    try:
        model = _embedding_model(model_path)
        vectors = model.encode([*query, *examples], normalize_embeddings=True, show_progress_bar=False)
        similarities = vectors[:len(query)] @ vectors[len(query):].T
        candidates = []
        for skill, values in zip(query, similarities, strict=True):
            best = int(values.argmax())
            score = float(values[best])
            if isfinite(score) and score >= 0.62:
                candidates.append({'skill': skill, 'method': 'semantic', 'evidence': examples[best], 'similarity': round(score, 2)})
        return candidates, None
    except (ImportError, RuntimeError, ValueError, OSError, AttributeError):
        return [], 'The configured local semantic model was unavailable. Exact and synonym evidence were still evaluated.'


def _strength(ratio: float | None) -> int | None:
    return None if ratio is None else round(min(1, max(0, ratio)) * 100)


def _ratio(yes: list, total: list | dict) -> float | None:
    return len(yes) / len(total) if total else None


def _weights(custom: dict | None) -> dict:
    if custom is None:
        return WEIGHTS
    if set(custom) - WEIGHTS.keys():
        raise ValueError('One or more scoring category weights are unknown.')
    weights = {**WEIGHTS, **custom}
    if any(isinstance(weight, bool) or not isinstance(weight, (int, float)) or not isfinite(weight)
           or not 0 <= weight <= 100 for weight in weights.values()) or not sum(weights.values()):
        raise ValueError('Scoring weights must be numbers from 0 to 100, with at least one positive value.')
    return weights


def analyze(parsed: dict, job_description: str = '', weights: dict | None = None) -> dict:
    job = job_description.strip()
    weights = _weights(weights)
    sections = parsed['sections']
    lines = list(dict.fromkeys(line for section in sections for line in section['lines']))
    experience_lines = list(dict.fromkeys(
        line for section in sections if section['name'] in {'experience', 'projects'} for line in section['lines']
    ))
    required, preferred, qualifications = _job_requirements(job)
    matched = []
    missing = []
    for skill, requested in [*required.items(), *preferred.items()]:
        aliases = (requested, *(alias for alias in ALIASES.get(skill, ()) if alias != requested))
        match = next(((alias, line) for alias in aliases for line in lines if _evidence(alias, line)), None)
        if match:
            alias, evidence = match
            matched.append({'skill': skill, 'method': 'exact' if alias == requested else 'synonym', 'evidence': evidence[:400]})
        elif skill in required:
            missing.append(skill)
    required_hits = [item for item in matched if item['skill'] in required]
    semantic, model_warning = _semantic_candidates(missing, experience_lines)
    experience_evidence = []
    experience_terms = _keyword_candidates(job, [*required, *preferred])
    responsibility_lines = [line for preference, line in _job_clauses(job)
                            if preference in {None, 'responsibility'} and len(line.split()) >= 5]
    responsibilities = [sentence for sentence in _sentences('\n'.join(responsibility_lines)) if len(_words(sentence)) >= 3]
    responsibility_terms = set(_words(' '.join(responsibilities))) & set(experience_terms)
    context_hits: set[str] = set()
    for line in experience_lines:
        if len(line.split()) >= 5:
            overlap = {word for word in responsibility_terms if _evidence(word, line)}
            if (len(overlap) >= 2 or (overlap and ACTION.match(line))) and overlap - context_hits:
                context_hits.update(overlap)
                experience_evidence.append(line[:400])
    # Keep job skills, responsibility vocabulary, qualifications and general keywords in distinct scoring buckets.
    keywords = [term for term in experience_terms if term not in responsibility_terms]
    good_keywords = [term for term in keywords if any(_evidence(term, line) for line in lines)]
    missing_keywords = [term for term in keywords if term not in good_keywords]
    qualification_matches = {}
    qualification_lines = [line for section in sections if section['name'] in {'education', 'certifications', 'additional', 'summary'}
                           for line in section['lines']]
    for qualification in qualifications:
        for line in qualification_lines:
            match = re.search(QUALIFICATIONS[qualification], line, re.I)
            if match and _affirmed(line, match):
                qualification_matches[qualification] = line[:400]
                break

    warnings = parsed['warnings'][:]
    header = '\n'.join(line for section in sections if section['name'] == 'header' for line in section['lines'][:8])
    has_email = re.search(r'[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}', parsed['text'])
    phones = re.findall(r'\+?\d[\d .()-]{7,}\d', header)
    has_contact = bool(has_email or any(
        8 <= len(re.sub(r'\D', '', phone)) <= 15 and not re.fullmatch(r'\d{1,4}-\d{1,2}-\d{2,4}', phone)
        for phone in phones
    ))
    section_names = {section['name'] for section in sections}
    significant = [line for line in experience_lines if len(line.split()) >= 5 and not re.fullmatch(r'[\w ,–|/\-]+(?:\d{4})', line)]
    action_lines = [line for line in significant if ACTION.match(line)]
    measurable = [line for line in action_lines if re.search(r'\b\d+(?:[.,]\d+)?\s*(?:%|[x×]|hours?|minutes?|days?|users?|clients?|customers?|teams?|projects?|requests?|participants?|units?)\b|\d\s*%', line, re.I)]
    readable = [line for line in significant if 6 <= len(line.split()) <= 34]
    duplicate_count = sum(len(section['lines']) for section in sections) - len(lines)
    quality_checks = [has_contact, 'experience' in section_names or 'projects' in section_names,
                      'skills' in section_names, bool(action_lines), bool(measurable),
                      bool(readable and len(readable) >= len(significant) / 2), not duplicate_count]
    quality_evidence = [f'{len(action_lines)} distinctive action-led description(s).',
                        f'{len(measurable)} description(s) include a specific measurable detail.',
                        f'{len(readable)} description(s) fit a readable line length.']
    feedback = []
    if not has_contact:
        feedback.append('Add a current email address or phone number to the main document body.')
    if not action_lines:
        feedback.append('Begin experience descriptions with a specific action that reflects your contribution.')
    if not measurable:
        feedback.append('Where you can verify a result, describe the outcome or scope in concrete terms.')
    if duplicate_count:
        feedback.append('Consolidate repeated lines. Repetition does not add evidence or improve compatibility.')
    if significant and len(readable) < len(significant) / 2:
        feedback.append('Break long descriptions into shorter statements that each highlight one contribution.')
    if warnings:
        feedback.append('Review the ATS X-Ray for missing text, unexpected reading order and characters.')

    uncertainty = []
    if job and not required:
        uncertainty.append('No skills could be confirmed as required from the job’s wording. Required skills are unscored.')
    if job and not responsibility_terms:
        uncertainty.append('No distinct responsibilities could be reliably separated from the job description.')
    if re.search(r'\b\d+\+?\s*years?\b', job, re.I):
        uncertainty.append('A tenure requirement was detected. Verify relevant and non-overlapping dates manually.')
    if job and re.search(r'\bor equivalent\b|\bor (?:a )?related (?:field|degree)\b', job, re.I):
        uncertainty.append('The role may accept equivalent qualifications. Review eligibility with the employer.')
    if semantic:
        uncertainty.append('Semantic candidates are leads for review. Similar wording alone does not verify a required skill.')
    if model_warning:
        uncertainty.append(model_warning)

    values = {
        'required_skills': (_ratio(required_hits, required), [item['evidence'] for item in required_hits]),
        'experience': (len(context_hits) / len(responsibility_terms) if responsibility_terms else None, experience_evidence),
        'keywords': (_ratio(good_keywords, keywords), good_keywords),
        'formatting': (1 - min(0.85, 0.16 * len(warnings)), warnings or ['No reading-order warnings from the supported parser.']),
        'quality': (sum(quality_checks) / len(quality_checks), quality_evidence),
        'qualifications': (_ratio(list(qualification_matches), qualifications), list(qualification_matches.values())),
    }
    categories = [{'id': key, 'label': LABELS[key], 'score': _strength(ratio), 'weight': weights[key],
                   'evidence': evidence[:14]} for key, (ratio, evidence) in values.items()]
    active_categories = [category for category in categories if category['score'] is not None and category['weight']]
    total = sum(category['weight'] for category in active_categories)
    if not total:
        raise ValueError('No applicable scoring category has a positive weight.')
    score = round(sum(category['score'] * category['weight'] for category in active_categories) / total)
    return {'score': score, 'label': 'Estimated compatibility' if job else 'Resume health', 'categories': categories,
            'matched_skills': matched, 'missing_skills': missing, 'preferred_skills': list(preferred),
            'keywords': {'matched': good_keywords, 'missing': missing_keywords}, 'warnings': warnings,
            'feedback': feedback, 'uncertainty': uncertainty, 'semantic_candidates': semantic,
            'qualifications': {'matched': [{'qualification': name, 'evidence': evidence} for name, evidence in qualification_matches.items()],
                               'missing': [name for name in qualifications if name not in qualification_matches]}}
