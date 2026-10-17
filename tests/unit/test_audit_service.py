from app.domain.github import RepoActivity, RepoOverview, TechStackItem
from app.services.audit_service import AuditService


def test_calculate_health_high_quality_repo():
    overview = RepoOverview(
        owner="google",
        name="great-project",
        full_name="google/great-project",
        description="A comprehensive library",
        stars=1500,
        license="Apache-2.0",
        open_issues=5,
        url="https://github.com/google/great-project",
    )
    activity = RepoActivity(
        recent_commits_count=10,
        latest_release_tag="v2.0.0",
        open_pull_requests_count=2,
    )
    tech_stack = [
        TechStackItem(category="container", name="Docker", file_evidence="Dockerfile"),
        TechStackItem(category="ci_cd", name="GitHub Actions", file_evidence=".github"),
    ]

    score, grade, breakdown, risks = AuditService.calculate_health(overview, activity, tech_stack)
    assert score >= 75.0
    assert grade in {"A+", "A", "B"}
    assert breakdown.community_score > 15.0
    assert breakdown.activity_score > 15.0


def test_calculate_health_low_quality_repo():
    overview = RepoOverview(
        owner="abandoned",
        name="abandoned-project",
        full_name="abandoned/abandoned-project",
        description=None,
        stars=1,
        license=None,
        open_issues=250,
        url="https://github.com/abandoned/abandoned-project",
    )
    activity = RepoActivity(
        recent_commits_count=0,
        latest_release_tag=None,
        open_pull_requests_count=0,
    )
    tech_stack = []

    score, grade, breakdown, risks = AuditService.calculate_health(overview, activity, tech_stack)
    assert score < 60.0
    assert grade in {"D", "F"}
    assert any(r.code == "NO_SPDX_LICENSE" for r in risks)
    assert any(r.code == "HIGH_ISSUE_COUNT" for r in risks)
