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


def test_calculate_health_outdated_release_no_points():
    overview = RepoOverview(
        owner="legacy",
        name="old-lib",
        full_name="legacy/old-lib",
        stars=10,
        license="MIT",
        open_issues=0,
        url="https://github.com/legacy/old-lib",
    )
    activity = RepoActivity(
        recent_commits_count=0,
        latest_release_tag="v0.1.0",
        latest_release_date="2020-01-01T00:00:00Z",  # Over 5 years ago
        open_pull_requests_count=0,
    )
    _, _, breakdown, risks = AuditService.calculate_health(overview, activity, [])
    # 0 commits (0) + outdated release (0) + 0 PRs (0) = 0 activity_score
    assert breakdown.activity_score == 0.0
    assert any(r.code == "OUTDATED_RELEASE" for r in risks)


def test_calculate_health_recent_vs_moderate_release():
    from datetime import datetime, timedelta, timezone

    overview = RepoOverview(
        owner="active",
        name="modern-lib",
        full_name="active/modern-lib",
        stars=100,
        license="MIT",
        open_issues=0,
        url="https://github.com/active/modern-lib",
    )

    # 1. Recent release: 30 days ago (<= 180 days -> 8 pts)
    recent_date = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    activity_recent = RepoActivity(
        recent_commits_count=0,
        latest_release_tag="v1.0.0",
        latest_release_date=recent_date,
        open_pull_requests_count=0,
    )
    _, _, breakdown_recent, risks_recent = AuditService.calculate_health(overview, activity_recent, [])
    assert breakdown_recent.activity_score == 8.0
    assert not any(r.code == "OUTDATED_RELEASE" for r in risks_recent)

    # 2. Moderate release: 250 days ago (180 < days <= 365 -> 4 pts)
    mod_date = (datetime.now(timezone.utc) - timedelta(days=250)).isoformat()
    activity_mod = RepoActivity(
        recent_commits_count=0,
        latest_release_tag="v0.9.0",
        latest_release_date=mod_date,
        open_pull_requests_count=0,
    )
    _, _, breakdown_mod, risks_mod = AuditService.calculate_health(overview, activity_mod, [])
    assert breakdown_mod.activity_score == 4.0
    assert not any(r.code == "OUTDATED_RELEASE" for r in risks_mod)
