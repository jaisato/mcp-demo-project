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


def test_dependency_audit_python_extras():
    manifests = {
        "requirements.txt": "requests[socks]==2.32.3\nurllib3[secure]>=2.0.0",
        "pyproject.toml": """
[project]
dependencies = [
    "uvicorn[standard]==0.30.0",
]
"""
    }
    result = AuditService.audit_dependencies("owner", "repo", manifests)
    assert result.total_dependencies == 3
    assert result.pinned_count == 2
    assert result.unpinned_count == 1


def test_dependency_audit_go_pseudo_version():
    manifests = {
        "go.mod": """
module example.com/app

go 1.22

require (
    github.com/gin-gonic/gin v1.9.1
    github.com/stretchr/testify v0.0.0-20260101120000-123456789abc
)
"""
    }
    result = AuditService.audit_dependencies("owner", "repo", manifests)
    assert result.total_dependencies == 2
    assert result.pinned_count == 2
    assert result.unpinned_count == 0
    assert result.pinning_ratio == 1.0


def test_dependency_audit_cargo_and_npm_ranges():
    manifests = {
        "Cargo.toml": """
[dependencies]
serde = "=1.0.104"
tokio = "1.0"
""",
        "package.json": """{
            "dependencies": {
                "exact": "1.2.3",
                "range_x": "1.x",
                "tilde": "~2.1.0"
            }
        }"""
    }
    result = AuditService.audit_dependencies("owner", "repo", manifests)
    # Cargo: 1 pinned (=1.0.104), 1 unpinned (tokio 1.0)
    # npm: 1 pinned (1.2.3), 2 unpinned (1.x, ~2.1.0)
    assert result.total_dependencies == 5
    assert result.pinned_count == 2
    assert result.unpinned_count == 3


def test_dependency_audit_cargo_dotted_and_inline_tables():
    manifests = {
        "Cargo.toml": """
[package]
name = "demo"
version = "0.1.0"

[dependencies]
serde = { version = "=1.0.104", features = ["derive"] }
anyhow = "1"

[dependencies.tokio]
version = "1.0"
features = ["full"]

[dev-dependencies]
criterion = "0.5"
"""
    }
    result = AuditService.audit_dependencies("owner", "repo", manifests)
    by_name = {d.name: d for d in result.dependencies}

    # `[dependencies.tokio]` es la dependencia tokio: ni "version"/"features" como paquetes
    # ni las dev-dependencies, que nunca se han contado.
    assert set(by_name) == {"serde", "anyhow", "tokio"}
    assert by_name["tokio"].specifier == "1.0" and by_name["tokio"].is_pinned is False
    assert by_name["serde"].specifier == "=1.0.104" and by_name["serde"].is_pinned is True
    assert by_name["anyhow"].is_pinned is False
    assert result.total_dependencies == 3
    assert result.pinned_count == 1


def test_dependency_audit_cargo_invalid_toml_does_not_crash():
    result = AuditService.audit_dependencies("owner", "repo", {"Cargo.toml": "[dependencies\nserde = "})
    assert result.total_dependencies == 0
    assert result.manifests_found == ["Cargo.toml"]
