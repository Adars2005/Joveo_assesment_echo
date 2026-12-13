from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


Confidence = Literal["High", "Medium", "Low"]
Outlook = Literal["Favourable", "Competitive", "Hard to fill"]
SalaryPeriod = Literal["year", "month", "week", "day", "hour", "unknown"]


class HiringRequest(BaseModel):
    role: str = Field(..., description="Role/title requested by the user")
    location: str = Field(..., description="Location requested by the user")
    seniority: Optional[str] = Field(None, description="Seniority if specified (junior/mid/senior/lead/etc.)")
    work_mode: Optional[str] = Field(None, description="Remote/hybrid/on-site if specified")
    currency: Optional[str] = Field(None, description="Preferred currency code, e.g. USD/INR")
    country_code: Optional[str] = Field(None, description="ISO-like country code for jobs API, e.g. us, in, gb")
    raw_text: str = Field("", description="Original user request")


class ClarityDecision(BaseModel):
    is_clear: bool = Field(..., description="Whether the request is specific enough to search")
    questions: list[str] = Field(default_factory=list, description="1-3 targeted clarifying questions if ambiguous")
    reason: str = Field("", description="Short reason for the decision")
    inferred_role: Optional[str] = Field(None, description="Normalized role if inferable")
    inferred_location: Optional[str] = Field(None, description="Normalized location if inferable")
    inferred_country_code: Optional[str] = Field(None, description="Inferred country code if confident")
    inferred_seniority: Optional[str] = Field(None, description="Inferred seniority if present")
    inferred_work_mode: Optional[str] = Field(None, description="Inferred work mode if present")


class SearchPlan(BaseModel):
    role_canonical: str = Field(..., description="Canonical role name")
    title_variants: list[str] = Field(..., description="Title variants to search")
    location_query: str = Field(..., description="Location query to pass to jobs API")
    country_code: str = Field(..., description="Country code for Adzuna (us, gb, in, etc.)")
    max_days_old: int = Field(30, description="How recent postings should be")
    target_postings: int = Field(80, description="Target number of postings to collect")
    seniority: Optional[str] = None
    work_mode: Optional[str] = None
    currency: Optional[str] = None
    notes: list[str] = Field(default_factory=list)


class JobPosting(BaseModel):
    source_id: str = ""
    title: str = ""
    company: str = ""
    location: str = ""
    created: Optional[str] = None
    description: str = ""
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_currency: Optional[str] = None
    salary_period: SalaryPeriod = "unknown"
    redirect_url: str = ""
    category: str = ""
    contract_type: str = ""
    raw: dict = Field(default_factory=dict)


class SalaryObservation(BaseModel):
    min_annual: Optional[float] = None
    max_annual: Optional[float] = None
    mid_annual: Optional[float] = None
    currency: str = "USD"
    source_id: str = ""
    period_original: str = "unknown"


class SkillCount(BaseModel):
    skill: str
    count: int
    examples: list[str] = Field(default_factory=list)


class BatchAnalysis(BaseModel):
    batch_index: int = 0
    postings_analyzed: int = 0
    relevant_postings: int = 0
    top_skills: list[SkillCount] = Field(default_factory=list)
    salary_observations: list[SalaryObservation] = Field(default_factory=list)
    top_employers: list[SkillCount] = Field(default_factory=list)
    seniority_signals: list[str] = Field(default_factory=list)
    work_mode_signals: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class MarketStats(BaseModel):
    total_fetched: int = 0
    total_unique: int = 0
    relevant_postings: int = 0
    recent_postings_30d: int = 0
    unique_employers: int = 0
    top_employers: list[SkillCount] = Field(default_factory=list)
    top_skills: list[SkillCount] = Field(default_factory=list)
    salary_count: int = 0
    salary_disclosure_rate: float = 0.0
    salary_currency: str = "USD"
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_median: Optional[float] = None
    salary_p25: Optional[float] = None
    salary_p75: Optional[float] = None
    sample_titles: list[str] = Field(default_factory=list)


class Insight(BaseModel):
    text: str
    confidence: Confidence
    evidence_count: int
    evidence_basis: str = ""


class Recommendations(BaseModel):
    suggested_job_title: str
    salary_band: str
    top_skills_to_lead: list[str] = Field(default_factory=list)
    notes: str = ""


class HiringOutlook(BaseModel):
    label: Outlook
    reason: str


class MarketBrief(BaseModel):
    role: str
    location: str
    summary: str
    insights: list[Insight]
    recommendations: Recommendations
    hiring_outlook: HiringOutlook
    run_notes: list[str] = Field(default_factory=list)


class RunArtifacts(BaseModel):
    thread_id: str
    request: HiringRequest
    clarification_questions: list[str] = Field(default_factory=list)
    clarification_answers: dict[str, str] = Field(default_factory=dict)
    search_plan: Optional[SearchPlan] = None
    postings_count: int = 0
    brief: Optional[MarketBrief] = None
