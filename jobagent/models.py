"""The shapes of data passed between parts of JobAgent."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Job:
    """One job posting, in the same shape whatever source it came from."""

    source: str                      # e.g. "himalayas", "greenhouse:gitlab"
    source_id: str                   # the source's own id for this posting
    company: str
    title: str
    url: str                         # page to open (the source's page, which we must link back to)
    apply_url: str = ""
    location_text: str = ""          # where the employer will hire from, as the source states it
    posted_at: datetime | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str = ""
    salary_period: str = ""          # "year", "month", "hour" or ""
    salary_text: str = ""            # free-text salary when the source has no numbers
    employment_type: str = ""
    description: str = ""            # plain text
    is_remote: bool | None = None    # None = the source does not say

    @property
    def id(self) -> str:
        """Unique key across all sources."""
        return f"{self.source}:{self.source_id}"


@dataclass
class FilterResult:
    """What the hard filters decided about one job."""

    status: str = "pass"             # "pass", "flag" or "reject"
    reasons: list[str] = field(default_factory=list)   # why it was rejected or flagged
    asks: list[str] = field(default_factory=list)      # questions for the first screen
    labels: list[str] = field(default_factory=list)    # e.g. "side income only"

    def reject(self, reason: str) -> None:
        self.status = "reject"
        self.reasons.append(reason)

    def flag(self, reason: str) -> None:
        if self.status != "reject":
            self.status = "flag"
        self.reasons.append(reason)


@dataclass
class Score:
    """What the AI said about one job."""

    job_id: str
    score: int
    role_family: str = "none"
    summary: str = ""
    fit_reasons: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    red_flags: list[str] = field(default_factory=list)
