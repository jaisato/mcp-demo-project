from app.domain.github import RepoActivity, RepoOverview, TechStackItem
from app.services.audit_service import AuditService


def test_compare_repositories_winner_selection():
    overview_a = RepoOverview(
        owner="pallets",
        name="flask",
        full_name="pallets/flask",
        stars=68000,
        forks=16000,
        open_issues=25,
        license="BSD-3-Clause",
        url="https://github.com/pallets/flask",
    )
    activity_a = RepoActivity(
        recent_commits_count=15,
        latest_release_tag="3.0.3",
    )
    tech_a = [TechStackItem(category="ci_cd", name="GitHub Actions", file_evidence=".github/workflows/tests.yml")]

    overview_b = RepoOverview(
        owner="dead-project",
        name="abandoned",
        full_name="dead-project/abandoned",
        stars=500,
        forks=50,
        open_issues=120,
        license=None,
        url="https://github.com/dead-project/abandoned",
    )
    activity_b = RepoActivity(
        recent_commits_count=0,
        latest_release_tag=None,
    )
    tech_b = []

    res = AuditService.compare_repositories(
        overview_a=overview_a,
        overview_b=overview_b,
        activity_a=activity_a,
        activity_b=activity_b,
        score_a=88.5,
        grade_a="A",
        score_b=35.0,
        grade_b="F",
        tech_stack_a=tech_a,
        tech_stack_b=tech_b,
    )

    assert res.winner == "repo_a"
    assert "pallets/flask" in res.verdict
    assert "| **Health Score** | **88.5** (A) | **35.0** (F) |" in res.summary


def test_compare_repositories_tie():
    ov = RepoOverview(
        owner="org",
        name="repo",
        full_name="org/repo",
        stars=1000,
        forks=100,
        url="https://github.com/org/repo",
    )
    act = RepoActivity(recent_commits_count=10)

    res = AuditService.compare_repositories(
        overview_a=ov,
        overview_b=ov,
        activity_a=act,
        activity_b=act,
        score_a=75.0,
        grade_a="B",
        score_b=75.0,
        grade_b="B",
    )

    assert res.winner == "tie"
    assert "Empate" in res.verdict or "similares" in res.verdict
