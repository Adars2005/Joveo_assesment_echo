from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

from app.services.normalize import canonical_skill, extract_salary_obs, extract_skills_from_text


def _quantile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    xs = sorted(values)
    if len(xs) == 1:
        return float(xs[0])
    pos = (len(xs) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    frac = pos - lo
    return float(xs[lo] * (1 - frac) + xs[hi] * frac)


def compute_market_stats(
    postings: list[dict[str, Any]],
    total_fetched: int,
    default_currency: str = "USD",
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    employers = Counter()
    skills = Counter()
    titles = []
    recent_30 = 0
    salary_obs = []

    for p in postings:
        company = (p.get("company") or "").strip()
        if company:
            employers[company] += 1
        title = (p.get("title") or "").strip()
        if title:
            titles.append(title)

        # recency
        created = p.get("created")
        if created:
            try:
                dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
                if (now - dt).days <= 30:
                    recent_30 += 1
            except Exception:
                pass

        # salary
        obs = extract_salary_obs(p, default_currency=default_currency)
        if obs and obs.get("mid_annual") is not None:
            salary_obs.append(obs)

        # skills - from description; count once per posting
        text = f"{p.get('title','')} {p.get('description','')}"
        found = set(canonical_skill(s) for s in extract_skills_from_text(text))
        for s in found:
            skills[s] += 1

    mids = [float(o["mid_annual"]) for o in salary_obs if o.get("mid_annual") is not None]
    # filter obvious outliers using simple IQR fence when enough data
    filtered_mids = mids
    if len(mids) >= 8:
        q1 = _quantile(mids, 0.25)
        q3 = _quantile(mids, 0.75)
        iqr = q3 - q1
        lo = q1 - 1.5 * iqr
        hi = q3 + 1.5 * iqr
        kept = [v for v in mids if lo <= v <= hi]
        if len(kept) >= max(5, int(len(mids) * 0.6)):
            filtered_mids = kept

    currency = default_currency.upper() if default_currency else "USD"
    # prefer most common currency among observations
    if salary_obs:
        c = Counter([o.get("currency", currency) for o in salary_obs])
        currency = c.most_common(1)[0][0]

    stats = {
        "total_fetched": total_fetched,
        "total_unique": len(postings),
        "relevant_postings": len(postings),
        "recent_postings_30d": recent_30,
        "unique_employers": len([k for k in employers.keys() if k]),
        "top_employers": [{"skill": k, "count": v} for k, v in employers.most_common(10)],
        "top_skills": [{"skill": k, "count": v} for k, v in skills.most_common(15)],
        "salary_count": len(filtered_mids),
        "salary_disclosure_rate": round((len(mids) / len(postings)) if postings else 0.0, 4),
        "salary_currency": currency,
        "salary_min": min(filtered_mids) if filtered_mids else None,
        "salary_max": max(filtered_mids) if filtered_mids else None,
        "salary_median": _quantile(filtered_mids, 0.5) if filtered_mids else None,
        "salary_p25": _quantile(filtered_mids, 0.25) if filtered_mids else None,
        "salary_p75": _quantile(filtered_mids, 0.75) if filtered_mids else None,
        "sample_titles": list(dict.fromkeys(titles))[:10],
    }
    return stats
