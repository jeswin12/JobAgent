"""Hard filters: one test per rule, with pass, flag and reject cases."""

from datetime import datetime, timedelta, timezone

import pytest

from jobagent.config import CONFIG_DIR, load_yaml
from jobagent.filters import apply_filters, required_years
from jobagent.models import Job

CRITERIA = load_yaml(CONFIG_DIR / "criteria.yaml")
NOW = datetime(2026, 12, 7, 6, 0, tzinfo=timezone.utc)


def make_job(**overrides) -> Job:
    base = dict(
        source="himalayas", source_id="1", company="Acme", title="Implementation Specialist",
        url="https://example.com/1", location_text="Worldwide", posted_at=NOW - timedelta(days=2),
        description="Help customers set up the product. 1-2 years of experience preferred.",
        salary_min=20000, salary_max=30000, salary_currency="USD", salary_period="year", is_remote=True,
    )
    base.update(overrides)
    return Job(**base)


def check(**overrides):
    return apply_filters(make_job(**overrides), CRITERIA, now=NOW)


def test_good_job_passes():
    result = check()
    assert result.status == "pass", result.reasons
    assert any("Shift timing" in a for a in result.asks)     # unstated shift -> ask, not reject


# ---------- freshness ----------
def test_old_posting_rejected():
    assert check(posted_at=NOW - timedelta(days=12)).status == "reject"   # limit is 10 days


def test_unknown_date_flagged():
    assert check(posted_at=None).status == "flag"


# ---------- location ----------
@pytest.mark.parametrize("location", ["India", "APAC", "Anywhere in the world", "Europe, LATAM, APAC, the U.S., Canada",
                                      "Asia Pacific", "Remote - India"])
def test_locations_that_include_india_pass(location):
    assert check(location_text=location).status == "pass"


@pytest.mark.parametrize("location", ["USA", "United Kingdom", "Europe", "Canada", "US or Canada", "Philippines only"])
def test_other_country_locations_rejected(location):
    result = check(location_text=location)
    assert result.status == "reject"
    assert "location restricted" in result.reasons[0]


def test_vague_location_flagged():
    assert check(location_text="Remote").status == "flag"
    assert check(location_text="").status == "flag"


def test_onsite_rejected():
    assert check(is_remote=False).status == "reject"


# ---------- work authorization ----------
def test_us_work_authorization_rejected():
    result = check(description="You must be authorized to work in the United States.")
    assert result.status == "reject"


def test_india_work_authorization_ok():
    assert check(description="You must be authorized to work in India.").status == "pass"


def test_located_in_apac_ok():
    assert check(description="Candidates must be located in APAC time zones.").status == "pass"


def test_clearance_rejected():
    assert check(description="Requires an active security clearance.").status == "reject"


def test_visa_sponsorship_flagged_not_rejected():
    assert check(description="We do not offer visa sponsorship; this is a remote role.").status == "flag"


# ---------- level ----------
@pytest.mark.parametrize("title", ["Senior Implementation Specialist", "Team Lead, Onboarding", "Operations Manager",
                                   "Head of Operations", "Sr. Business Analyst"])
def test_senior_titles_rejected(title):
    assert check(title=title).status == "reject"


def test_project_manager_flagged_not_rejected():
    result = check(title="Technical Project Manager")
    assert result.status == "flag"


def test_senior_project_manager_rejected():
    assert check(title="Senior Project Manager").status == "reject"


def test_too_many_years_rejected():
    result = check(description="Minimum of 5 years of experience in implementation.")
    assert result.status == "reject"
    assert "5+ years" in result.reasons[0]


def test_three_years_ok():
    assert check(description="3+ years of experience in operations.").status == "pass"


def test_required_years_ignores_unrelated_numbers():
    assert required_years("We were founded 10 years ago and serve 500 customers.") is None
    assert required_years("2-4 years of relevant experience") == 2


# ---------- role type ----------
@pytest.mark.parametrize("title", ["Software Engineer", "Python Developer", "Data Scientist", "SQL Analyst"])
def test_coding_roles_rejected(title):
    assert check(title=title).status == "reject"


def test_implementation_engineer_allowed():
    assert check(title="Implementation Engineer").status == "pass"


def test_call_centre_rejected():
    result = check(title="Customer Support Agent")
    assert result.status == "reject"
    assert "TEER 4" in result.reasons[0]


def test_ai_trainer_labelled_side_income():
    result = check(title="AI Trainer (English)")
    assert any("side income" in label for label in result.labels)


def test_other_language_rejected():
    assert check(description="Fluent in German required.").status == "reject"


# ---------- pay ----------
def test_low_pay_rejected():
    result = check(salary_min=300, salary_max=500, salary_period="month")   # USD 6,000/yr ≈ ₹5.3 LPA
    assert result.status == "reject"
    assert "below" in result.reasons[0]


def test_unstated_pay_asks():
    result = check(salary_min=None, salary_max=None, salary_currency="")
    assert result.status == "pass"
    assert any("Salary not stated" in a for a in result.asks)


def test_straddling_pay_asks():
    result = check(salary_min=600000, salary_max=1000000, salary_currency="INR")
    assert result.status == "pass"
    assert any("straddles" in a for a in result.asks)


def test_commission_only_rejected():
    assert check(description="This is a commission only role.").status == "reject"


# ---------- hours, scams, contracts ----------
def test_six_day_week_rejected():
    assert check(description="Work 6 days a week.").status == "reject"


def test_night_shift_asks():
    result = check(description="Night shift, US hours.")
    assert result.status == "pass"
    assert any("night shift" in a for a in result.asks)


def test_scam_rejected():
    assert check(description="Contact us on WhatsApp only. Training fee applies.").status == "reject"


def test_contractor_asks_about_lawyer():
    result = check(description="This is an independent contractor role.")
    assert any("lawyer" in a for a in result.asks)


def test_blocklisted_company_rejected():
    criteria = {**CRITERIA, "employer": {**CRITERIA["employer"], "company_blocklist": ["Acme"]}}
    assert apply_filters(make_job(), criteria, now=NOW).status == "reject"


def test_every_reject_has_a_reason():
    result = check(title="Senior Engineer", location_text="USA", posted_at=NOW - timedelta(days=30))
    assert result.status == "reject" and result.reasons


def test_hidden_employer_asks():
    result = check(description="This position is listed on behalf of a partner company, who manages all applications.")
    assert any("Real employer is hidden" in a for a in result.asks)


# ---------- added after the first live scan (9 Dec 2026) ----------
@pytest.mark.parametrize("title", ["Accounts Receivable Analyst", "SAP Datasphere Consultant", "Hindi Language Specialist",
                                   "Asesor Remoto de Ventas", "Video Editor"])
def test_non_target_roles_rejected(title):
    result = check(title=title)
    assert result.status == "reject"


@pytest.mark.parametrize("title", ["Sales Operations Associate - New York", "People Operations Analyst | United Kingdom | Remote",
                                   "Project Coordinator (US)", "Implementation Specialist, EMEA"])
def test_place_in_title_rejected(title):
    result = check(title=title)
    assert result.status == "reject" and "title is limited" in result.reasons[0]


@pytest.mark.parametrize("title", ["REMOTE (INDIA): Project Coordinator", "Implementation Specialist - APAC",
                                   "Customer Success Associate (Technical Implementation)", "AI Operations Associate"])
def test_target_roles_still_pass(title):
    assert check(title=title).status == "pass"


def test_ai_trader_cofounder_rejected():
    assert check(title="AI Infrastructure Co-Founder / CEO").status == "reject"
