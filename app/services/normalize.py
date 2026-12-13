from __future__ import annotations

import re
from typing import Any


SKILL_ALIASES = {
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "postgre sql": "PostgreSQL",
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "py": "Python",
    "python": "Python",
    "golang": "Go",
    "go": "Go",
    "aws": "AWS",
    "amazon web services": "AWS",
    "gcp": "GCP",
    "google cloud": "GCP",
    "azure": "Azure",
    "ms excel": "Excel",
    "excel": "Excel",
    "powerbi": "Power BI",
    "power bi": "Power BI",
    "tableau": "Tableau",
    "sql": "SQL",
    "nosql": "NoSQL",
    "mongodb": "MongoDB",
    "mongo": "MongoDB",
    "mysql": "MySQL",
    "node": "Node.js",
    "nodejs": "Node.js",
    "node.js": "Node.js",
    "react": "React",
    "reactjs": "React",
    "react.js": "React",
    "angular": "Angular",
    "vue": "Vue.js",
    "vuejs": "Vue.js",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "k8s": "Kubernetes",
    "terraform": "Terraform",
    "java": "Java",
    "c#": "C#",
    "c++": "C++",
    "spark": "Apache Spark",
    "apache spark": "Apache Spark",
    "hadoop": "Hadoop",
    "airflow": "Airflow",
    "dbt": "dbt",
    "snowflake": "Snowflake",
    "redshift": "Redshift",
    "bigquery": "BigQuery",
    "pandas": "Pandas",
    "numpy": "NumPy",
    "scikit-learn": "scikit-learn",
    "sklearn": "scikit-learn",
    "tensorflow": "TensorFlow",
    "pytorch": "PyTorch",
    "ml": "Machine Learning",
    "machine learning": "Machine Learning",
    "nlp": "NLP",
    "llm": "LLMs",
    "llms": "LLMs",
    "git": "Git",
    "linux": "Linux",
    "jira": "Jira",
    "agile": "Agile",
    "scrum": "Scrum",
    "ci/cd": "CI/CD",
    "communication": "Communication",
    "stakeholder management": "Stakeholder Management",
}

# Common skills to look for in descriptions (fallback extraction aid)
# NOTE: single-letter/ambiguous tokens ("R", "Go") are deliberately excluded
# from keyword extraction — they false-positive on ordinary words
# ("go-to-market", "R&D"). The LLM batch extractor can still surface them
# via SKILL_ALIASES when context makes the language meaning clear.
COMMON_SKILLS = [
    "Python", "SQL", "Excel", "Tableau", "Power BI", "Java", "JavaScript", "TypeScript",
    "AWS", "Azure", "GCP", "Docker", "Kubernetes", "Spark", "Hadoop", "Airflow", "dbt",
    "Snowflake", "Redshift", "BigQuery", "PostgreSQL", "MySQL", "MongoDB", "Git", "Linux",
    "Machine Learning", "Statistics", "A/B Testing", "ETL", "Data Modeling", "Looker",
    "React", "Node.js", "C++", "C#", "REST", "API", "Kafka", "Terraform", "CI/CD", "Golang",
    "Pandas", "NumPy", "scikit-learn", "TensorFlow", "PyTorch", "NLP", "LLMs",
    "Communication", "Stakeholder Management", "Agile", "Scrum", "Jira",
]


def canonical_skill(name: str) -> str:
    n = name.strip().lower()
    n = re.sub(r"[\s_]+", " ", n)
    n = n.replace("node js", "node.js")
    if n in SKILL_ALIASES:
        return SKILL_ALIASES[n]
    # Title-case unknown skills conservatively
    if len(name.strip()) <= 4 and name.strip().isupper():
        return name.strip()
    return name.strip().title() if name.strip() else name.strip()


def dedupe_postings(postings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = set()
    out = []
    for p in postings:
        sid = str(p.get("source_id") or "").strip()
        if sid:
            key = f"id:{sid}"
        else:
            key = "h:" + "|".join([
                (p.get("title") or "").strip().lower(),
                (p.get("company") or "").strip().lower(),
                (p.get("location") or "").strip().lower(),
                (p.get("created") or "")[:10],
            ])
        if key in seen:
            continue
        seen.add(key)
        out.append(p)
    return out


def normalize_salary_to_annual(amount: float | None, period: str | None) -> float | None:
    if amount is None:
        return None
    try:
        v = float(amount)
    except Exception:
        return None
    p = (period or "year").lower().strip()
    if p in ("year", "annual", "annum", "per year"):
        return v
    if p in ("month", "monthly", "per month"):
        return v * 12
    if p in ("week", "weekly", "per week"):
        return v * 52
    if p in ("day", "daily", "per day"):
        return v * 260
    if p in ("hour", "hourly", "per hour"):
        return v * 2080
    return v  # assume annual if unknown


def extract_salary_obs(posting: dict[str, Any], default_currency: str = "USD") -> dict[str, Any] | None:
    smin = posting.get("salary_min")
    smax = posting.get("salary_max")
    if smin is None and smax is None:
        return None
    period = posting.get("salary_period") or "year"
    currency = (posting.get("salary_currency") or default_currency or "USD").upper()
    amin = normalize_salary_to_annual(smin, period)
    amax = normalize_salary_to_annual(smax, period)
    if amin is None and amax is None:
        return None
    if amin is not None and amax is not None and amin > amax:
        amin, amax = amax, amin
    mid = None
    if amin is not None and amax is not None:
        mid = (amin + amax) / 2
    else:
        mid = amin if amin is not None else amax
    return {
        "min_annual": amin,
        "max_annual": amax,
        "mid_annual": mid,
        "currency": currency,
        "source_id": posting.get("source_id", ""),
        "period_original": str(period),
    }


GENERIC_ROLE_TOKENS = {"engineer", "developer", "analyst", "manager", "consultant", "specialist", "executive", "associate", "senior", "sr", "junior", "jr", "lead", "principal", "staff", "trainee", "the", "and", "for", "in", "of", "a", "an"}


def clean_location(text: str) -> str:
    """Strip parenthetical fragments that corrupt location matching.

    Validated bug: intake fallback produced location 'Hyderabad (intern'
    and SerpApi rejected it (HTTP 400 unsupported location) -> 0 postings.
    """
    t = re.sub(r"\([^)]*\)", " ", text or "")
    t = t.split("(", 1)[0]
    t = re.sub(r"\s+", " ", t).strip(" ,;:")
    return t


# Distinctive-token synonyms: an "AI" role evidences in titles like
# "Machine Learning Intern" / "Artificial Intelligence Intern" too.
_TOKEN_SYNONYMS = {
    "ai": [r"ai", r"ml", r"artificial intelligence", r"machine learning"],
    "ml": [r"ml", r"ai", r"machine learning"],
}


def _token_in_title(token: str, title_l: str) -> bool:
    patterns = _TOKEN_SYNONYMS.get(token)
    if patterns:
        return any(re.search(rf"\b{re.escape(p)}\b", title_l) for p in patterns)
    if any(c in token for c in "+#"):
        return token in title_l
    return re.search(rf"\b{re.escape(token)}\b", title_l) is not None


def filter_relevant_by_title(
    postings: list[dict[str, Any]], role: str, seniority: str | None = None
) -> tuple[list[dict[str, Any]], list[str], bool]:
    """Keep only postings whose title evidences the requested role.

    Jobs APIs return loosely-matched results (e.g. generic IT-services
    postings for "Forward Deployed Engineer"), and counting those as
    relevant poisoned salary/skill stats in validation. Rule: every
    *distinctive* token of the role (all tokens except generic ones like
    engineer/analyst) must appear in the posting title, or the full phrase
    / role acronym must. Roles with no distinctive token keep everything.
    If seniority is intern-like, a second pass keeps only intern-titled
    postings when any exist (validated bug: intern searches returned
    senior-titled evidence with senior salaries).
    Returns (kept, dropped_titles_sample, seniority_filter_applied).
    """
    tokens = [t for t in re.findall(r"[a-z0-9+#]+", (role or "").lower()) if len(t) > 1]
    distinctive = [t for t in tokens if t not in GENERIC_ROLE_TOKENS]
    if not distinctive or not postings:
        return list(postings), [], False
    phrase = " ".join(tokens)
    acronym = "".join(t[0] for t in tokens)
    kept, dropped = [], []
    for p in postings:
        title_l = (p.get("title") or "").lower()
        acronym_hit = len(tokens) >= 2 and re.search(rf"\b{re.escape(acronym)}\b", title_l)
        if phrase in title_l or acronym_hit or all(_token_in_title(d, title_l) for d in distinctive):
            kept.append(p)
        elif len(dropped) < 5:
            dropped.append(p.get("title") or "?")

    applied = False
    sen_l = (seniority or "").lower()
    if kept and any(k in sen_l for k in ["intern", "fresher", "trainee", "entry"]):
        sub = [p for p in kept if re.search(r"\b(intern|internship|trainee|fresher)\b", (p.get("title") or "").lower())]
        if sub:
            kept, applied = sub, True
    return kept, dropped, applied


def extract_skills_from_text(text: str) -> list[str]:
    found = []
    lower = text.lower()
    for skill in COMMON_SKILLS:
        s = skill.lower()
        # word boundary-ish match
        pattern = r"(?<![a-z0-9+#.])" + re.escape(s) + r"(?![a-z0-9+#])"
        if re.search(pattern, lower):
            found.append(skill)
    # a few special cases
    if "powerbi" in lower and "Power BI" not in found:
        found.append("Power BI")
    if "nodejs" in lower and "Node.js" not in found:
        found.append("Node.js")
    return sorted(set(found))
