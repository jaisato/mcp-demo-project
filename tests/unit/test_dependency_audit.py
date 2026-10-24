import pytest
from app.services.audit_service import AuditService


def test_dependency_audit_requirements_pinned():
    manifests = {
        "requirements.txt": """
# Production dependencies
fastapi==0.115.0
pydantic==2.9.2
uvicorn>=0.30.0
# Comments and flags ignored
-r other.txt
requests
"""
    }
    result = AuditService.audit_dependencies("owner", "repo", manifests)

    assert result.owner == "owner"
    assert result.repo == "repo"
    assert result.total_dependencies == 4  # fastapi, pydantic, uvicorn, requests
    assert result.pinned_count == 2        # fastapi, pydantic
    assert result.unpinned_count == 2      # uvicorn, requests
    assert result.pinning_ratio == 0.5
    assert len(result.dependencies) == 4
    assert any(r.code == "UNPINNED_DEPENDENCIES" for r in result.risks)


def test_dependency_audit_wildcards_flagged():
    manifests = {
        "requirements.txt": "evil-pkg==*\nnormal==1.0.0",
        "package.json": '{"dependencies": {"express": "latest", "lodash": "^4.17.21"}}'
    }
    result = AuditService.audit_dependencies("owner", "repo", manifests)

    assert any(r.code == "WILDCARD_DEPENDENCIES" for r in result.risks)
    assert any(r.level == "CRITICAL" for r in result.risks)
    assert result.score < 50.0  # Penalized by wildcards


def test_dependency_audit_package_json():
    manifests = {
        "package.json": """{
            "dependencies": {
                "react": "18.2.0",
                "next": "^14.0.0"
            },
            "devDependencies": {
                "typescript": "~5.0.0"
            }
        }"""
    }
    result = AuditService.audit_dependencies("owner", "repo", manifests)

    assert result.total_dependencies == 3
    assert result.pinned_count == 1  # react is pinned without ^ or ~
    assert result.unpinned_count == 2
    assert "package.json" in result.manifests_found


def test_dependency_audit_pyproject_toml():
    manifests = {
        "pyproject.toml": """
[project]
name = "demo"
dependencies = [
    "httpx==0.27.0",
    "click>=8.0",
]

[tool.poetry.dependencies]
python = "^3.12"
pydantic = "2.8.2"
"""
    }
    result = AuditService.audit_dependencies("owner", "repo", manifests)

    # httpx, click, pydantic (python is skipped)
    assert result.total_dependencies == 3
    assert result.pinned_count == 2  # httpx==0.27.0 and pydantic 2.8.2


def test_dependency_audit_empty_manifests():
    result = AuditService.audit_dependencies("owner", "repo", {})

    assert result.total_dependencies == 0
    assert result.score == 0.0
    assert any(r.code == "NO_MANIFEST_FOUND" for r in result.risks)