from __future__ import annotations

import json
import re
import tomllib
from datetime import datetime, timezone
from xml.sax.saxutils import escape as xml_escape

from app.domain.audit import (
    DependencyAuditResult,
    DependencyItem,
    HealthBreakdown,
    RepoComparisonResult,
    RiskAlert,
)
from app.domain.github import RepoActivity, RepoOverview, TechStackItem


class AuditService:
    @staticmethod
    def calculate_health(
        overview: RepoOverview,
        activity: RepoActivity,
        tech_stack: list[TechStackItem],
    ) -> tuple[float, str, HealthBreakdown, list[RiskAlert]]:
        risks: list[RiskAlert] = []

        # 1. Community & Documentation (0 - 25)
        comm_score = 0.0
        if overview.description:
            comm_score += 6.0
        else:
            risks.append(
                RiskAlert(
                    level="INFO",
                    code="NO_DESCRIPTION",
                    title="Sin descripcion de proyecto",
                    description="El repositorio no tiene una descripcion clara en GitHub.",
                    recommendation="Agrega un resumen descriptivo en la cabecera del repo.",
                )
            )

        if overview.license and overview.license not in {"NOASSERTION", "NONE"}:
            comm_score += 10.0
        else:
            risks.append(
                RiskAlert(
                    level="CRITICAL",
                    code="NO_SPDX_LICENSE",
                    title="Licencia ausente o no estandar",
                    description="No se detecto una licencia de codigo abierto SPDX reconocida.",
                    recommendation="Anade un archivo LICENSE (MIT, Apache-2.0, etc.) para definir terminos legales.",
                )
            )

        if overview.stars >= 50:
            comm_score += 5.0
        elif overview.stars > 5:
            comm_score += 3.0

        if overview.has_wiki or overview.has_issues:
            comm_score += 4.0

        comm_score = min(25.0, comm_score)

        # 2. Activity & Momentum (0 - 25)
        act_score = 0.0
        if activity.recent_commits_count >= 5:
            act_score += 12.0
        elif activity.recent_commits_count > 0:
            act_score += 6.0
        else:
            risks.append(
                RiskAlert(
                    level="WARNING",
                    code="LOW_COMMIT_ACTIVITY",
                    title="Baja frecuencia de commits",
                    description="Pocos commits registrados en la rama principal recientemente.",
                    recommendation="Revisar si el proyecto esta mantenido activamente o en mantenimiento pasivo.",
                )
            )

        if activity.latest_release_tag:
            if activity.latest_release_date:
                try:
                    rel_dt = datetime.fromisoformat(activity.latest_release_date.replace("Z", "+00:00"))
                    days_ago = (datetime.now(timezone.utc) - rel_dt).days
                    if days_ago > 365:
                        risks.append(
                            RiskAlert(
                                level="WARNING",
                                code="OUTDATED_RELEASE",
                                title="Ultimo release desactualizado",
                                description=(
                                    f"El ultimo release ({activity.latest_release_tag}) "
                                    f"fue publicado hace {days_ago} dias (> 1 ano)."
                                ),
                                recommendation="Publicar una version actualizada con los ultimos cambios del repositorio.",
                            )
                        )
                    elif days_ago > 180:
                        act_score += 4.0
                    else:
                        act_score += 8.0
                except (ValueError, TypeError):
                    act_score += 4.0
            else:
                act_score += 8.0
        else:
            risks.append(
                RiskAlert(
                    level="INFO",
                    code="NO_RELEASES",
                    title="Sin tags de release oficiales",
                    description="El repositorio no publica releases etiquetados con versionado semantico.",
                    recommendation="Publicar tags git semanticos (v1.0.0) para consumidores del software.",
                )
            )

        if activity.open_pull_requests_count > 0:
            act_score += 5.0

        act_score = min(25.0, act_score)

        # 3. Issue Hygiene & Maintenance (0 - 25)
        # Exclude open pull requests from the issue backlog (GitHub counts PRs in open_issues_count)
        pure_open_issues = max(0, overview.open_issues - activity.open_pull_requests_count)
        maint_score = 25.0
        if pure_open_issues > 100:
            maint_score -= 10.0
            risks.append(
                RiskAlert(
                    level="WARNING",
                    code="HIGH_ISSUE_COUNT",
                    title="Alto volumen de issues abiertos",
                    description=f"El proyecto acumula {pure_open_issues} issues abiertos (excluyendo PRs).",
                    recommendation="Implementar triage sistematico y cerrar issues obsoletos.",
                )
            )
        elif pure_open_issues > 30:
            maint_score -= 5.0

        maint_score = max(5.0, min(25.0, maint_score))

        # 4. Code Hygiene & DevOps Stack (0 - 25)
        stack_score = 5.0
        tech_names = [t.name for t in tech_stack]
        if "Docker" in tech_names or "Docker Compose" in tech_names:
            stack_score += 8.0
        if "GitHub Actions" in tech_names:
            stack_score += 7.0
        else:
            risks.append(
                RiskAlert(
                    level="WARNING",
                    code="NO_CI_CD",
                    title="Sin integracion continua detectada",
                    description="No se identifico configuracion de GitHub Actions (.github/workflows).",
                    recommendation="Anadir pipeline de tests automaticos en cada pull request.",
                )
            )

        if any(c.category == "package_manager" for c in tech_stack):
            stack_score += 5.0

        stack_score = min(25.0, stack_score)

        total_score = round(comm_score + act_score + maint_score + stack_score, 1)

        # Grade
        if total_score >= 90:
            grade = "A+"
        elif total_score >= 80:
            grade = "A"
        elif total_score >= 70:
            grade = "B"
        elif total_score >= 60:
            grade = "C"
        elif total_score >= 50:
            grade = "D"
        else:
            grade = "F"

        breakdown = HealthBreakdown(
            community_score=round(comm_score, 1),
            activity_score=round(act_score, 1),
            maintenance_score=round(maint_score, 1),
            code_hygiene_score=round(stack_score, 1),
        )

        return total_score, grade, breakdown, risks

    @staticmethod
    def generate_executive_summary(
        overview: RepoOverview,
        activity: RepoActivity,
        score: float,
        grade: str,
        breakdown: HealthBreakdown,
        risks: list[RiskAlert],
        tech_stack: list[TechStackItem],
    ) -> str:
        tech_list = ", ".join(t.name for t in tech_stack) or "No detectado"
        risk_lines = (
            "\n".join(
                f"- **[{r.level}] {r.title}**: {r.description} *Recomendacion*: {r.recommendation}" for r in risks
            )
            or "- No se detectaron riesgos criticos inmediatos."
        )

        return f"""# Informe Ejecutivo de Auditoria: {overview.full_name}

**Fecha de Auditoria:** {datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
**Calificacion Global:** **{grade}** ({score}/100 puntos)

---

## 1. Ficha del Repositorio
- **Lenguaje principal:** {overview.language or "Varios / No especificado"}
- **Licencia:** {overview.license or "Sin Licencia Declarada (Alerta Legal)"}
- **Metricas comunitarias:** ⭐ {overview.stars:,} estrellas | 🍴 {overview.forks:,} forks | 📌 {overview.open_issues} issues abiertos
- **Ultimo release:** {activity.latest_release_tag or "Sin releases oficiales"}
- **Stack / DevOps detectado:** {tech_list}

---

## 2. Desglose del Health Score
| Area Evaluada | Puntuacion | Maximo |
|---|---|---|
| Comunidad y Licenciamiento | {breakdown.community_score} | 25 |
| Actividad y Ritmo de Desarrollo | {breakdown.activity_score} | 25 |
| Mantenimiento e Higiene de Issues | {breakdown.maintenance_score} | 25 |
| Ecosistema DevOps y Herramientas | {breakdown.code_hygiene_score} | 25 |
| **TOTAL** | **{score}** | **100** |

---

## 3. Matriz de Riesgos y Recomendaciones
{risk_lines}

---
*Informe generado automaticamente por RepoLens MCP Suite.*
"""

    @staticmethod
    def audit_dependencies(
        owner: str,
        repo: str,
        manifests: dict[str, str],
    ) -> DependencyAuditResult:
        items: list[DependencyItem] = []
        risks: list[RiskAlert] = []
        found_manifests = list(manifests.keys())

        if not manifests:
            risks.append(
                RiskAlert(
                    level="INFO",
                    code="NO_MANIFEST_FOUND",
                    title="Sin manifiestos de dependencias",
                    description="No se detectaron archivos comunes de dependencias (requirements.txt, package.json, pyproject.toml, Cargo.toml, go.mod).",
                    recommendation="Incluir un archivo de manifiesto estandar para rastrear dependencias.",
                )
            )
            return DependencyAuditResult(
                owner=owner,
                repo=repo,
                total_dependencies=0,
                pinned_count=0,
                unpinned_count=0,
                pinning_ratio=0.0,
                manifests_found=[],
                dependencies=[],
                risks=risks,
                score=0.0,
            )

        # 1. Parse requirements.txt
        if "requirements.txt" in manifests:
            raw = manifests["requirements.txt"]
            for line in raw.splitlines():
                line = line.strip()
                if not line or line.startswith("#") or line.startswith("-") or line.startswith("git+"):
                    continue
                match = re.match(r"^([A-Za-z0-9_.-]+)(.*)$", line)
                if match:
                    pkg_name = match.group(1)
                    spec = match.group(2).strip() or None
                    spec_no_extras = re.sub(r"^\[[^\]]*\]\s*", "", spec) if spec else ""
                    is_pinned = bool(spec_no_extras and spec_no_extras.startswith("==") and "*" not in spec_no_extras)
                    items.append(
                        DependencyItem(
                            name=pkg_name,
                            specifier=spec,
                            is_pinned=is_pinned,
                            manifest_file="requirements.txt",
                            category="runtime",
                        )
                    )

        # 2. Parse package.json
        if "package.json" in manifests:
            try:
                pkg_data = json.loads(manifests["package.json"])
                for cat, is_dev in [("dependencies", "runtime"), ("devDependencies", "dev")]:
                    deps = pkg_data.get(cat, {})
                    if isinstance(deps, dict):
                        for pkg_name, spec in deps.items():
                            spec_str = str(spec)
                            is_pinned = bool(
                                re.fullmatch(
                                    r"=?\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?",
                                    spec_str.strip(),
                                )
                            )
                            items.append(
                                DependencyItem(
                                    name=pkg_name,
                                    specifier=spec_str,
                                    is_pinned=is_pinned,
                                    manifest_file="package.json",
                                    category=is_dev,
                                )
                            )
            except Exception:
                pass

        # 3. Parse pyproject.toml
        if "pyproject.toml" in manifests:
            try:
                data = tomllib.loads(manifests["pyproject.toml"])
                proj_deps = data.get("project", {}).get("dependencies", [])
                if isinstance(proj_deps, list):
                    for dep in proj_deps:
                        match = re.match(r"^([A-Za-z0-9_.-]+)(.*)$", dep.strip())
                        if match:
                            pkg_name = match.group(1)
                            spec = match.group(2).strip() or None
                            spec_no_extras = re.sub(r"^\[[^\]]*\]\s*", "", spec) if spec else ""
                            is_pinned = bool(
                                spec_no_extras and spec_no_extras.startswith("==") and "*" not in spec_no_extras
                            )
                            items.append(
                                DependencyItem(
                                    name=pkg_name,
                                    specifier=spec,
                                    is_pinned=is_pinned,
                                    manifest_file="pyproject.toml",
                                    category="runtime",
                                )
                            )
                poetry_deps = data.get("tool", {}).get("poetry", {}).get("dependencies", {})
                if isinstance(poetry_deps, dict):
                    for pkg_name, spec in poetry_deps.items():
                        if pkg_name.lower() == "python":
                            continue
                        spec_str = str(spec) if not isinstance(spec, dict) else str(spec.get("version", ""))
                        is_pinned = bool(
                            re.fullmatch(
                                r"={0,2}\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?",
                                spec_str.strip(),
                            )
                        )
                        items.append(
                            DependencyItem(
                                name=pkg_name,
                                specifier=spec_str,
                                is_pinned=is_pinned,
                                manifest_file="pyproject.toml (poetry)",
                                category="runtime",
                            )
                        )
            except Exception:
                pass

        # 4. Parse Cargo.toml. Se parsea como TOML real: una tabla `[dependencies.tokio]` es la
        # dependencia `tokio` (con `version`, `features`...), no una seccion cuyas claves sean
        # dependencias; el parser linea a linea registraba "version" y "features" como paquetes.
        if "Cargo.toml" in manifests:
            try:
                cargo = tomllib.loads(manifests["Cargo.toml"])
            except tomllib.TOMLDecodeError:
                cargo = {}
            cargo_deps = cargo.get("dependencies", {})
            if isinstance(cargo_deps, dict):
                for pkg_name, value in cargo_deps.items():
                    spec_str: str | None = None
                    if isinstance(value, str):
                        spec_str = value.strip()
                    elif isinstance(value, dict) and value.get("version") is not None:
                        spec_str = str(value["version"]).strip()
                    is_pinned = bool(spec_str and spec_str.startswith("=") and "*" not in spec_str)
                    items.append(
                        DependencyItem(
                            name=pkg_name,
                            specifier=spec_str,
                            is_pinned=is_pinned,
                            manifest_file="Cargo.toml",
                            category="runtime",
                        )
                    )

        # 5. Parse go.mod
        if "go.mod" in manifests:
            raw = manifests["go.mod"]
            in_require = False
            for line in raw.splitlines():
                line = line.strip()
                if line.startswith("require ("):
                    in_require = True
                    continue
                elif in_require and line == ")":
                    in_require = False
                    continue
                if in_require or line.startswith("require "):
                    clean = line.replace("require ", "").strip()
                    parts = clean.split()
                    if len(parts) >= 2:
                        pkg_name = parts[0]
                        version = parts[1]
                        is_pinned = bool(version and "*" not in version)
                        items.append(
                            DependencyItem(
                                name=pkg_name,
                                specifier=version,
                                is_pinned=is_pinned,
                                manifest_file="go.mod",
                                category="runtime",
                            )
                        )

        total = len(items)
        pinned = sum(1 for it in items if it.is_pinned)
        unpinned = total - pinned
        pinning_ratio = round(pinned / total, 3) if total > 0 else 0.0

        wildcard_count = sum(1 for it in items if it.specifier and ("*" in it.specifier or it.specifier == "latest"))
        if wildcard_count > 0:
            risks.append(
                RiskAlert(
                    level="CRITICAL",
                    code="WILDCARD_DEPENDENCIES",
                    title=f"{wildcard_count} dependencias con comodin o version 'latest'",
                    description="El uso de versiones comodin ('*' o 'latest') expone el proyecto a roturas imprevistas y ataques de cadena de suministro.",
                    recommendation="Sustituir comodines por rangos acotados o versiones fijas con hash verificable.",
                )
            )

        if unpinned > 0:
            risks.append(
                RiskAlert(
                    level="WARNING",
                    code="UNPINNED_DEPENDENCIES",
                    title=f"{unpinned} dependencias sin fijar version exacta",
                    description=f"{round((unpinned / total) * 100, 1) if total > 0 else 0}% de las dependencias analizadas no tienen version fija (==).",
                    recommendation="Fijar versiones exactas en entornos de produccion o usar archivos de lock (package-lock.json, poetry.lock, Pipfile.lock).",
                )
            )

        base_score = 50.0
        pinning_score = pinning_ratio * 50.0
        score = round(base_score + pinning_score, 1)
        if wildcard_count > 0:
            score = max(0.0, round(score - (wildcard_count * 15.0), 1))

        return DependencyAuditResult(
            owner=owner,
            repo=repo,
            total_dependencies=total,
            pinned_count=pinned,
            unpinned_count=unpinned,
            pinning_ratio=pinning_ratio,
            manifests_found=found_manifests,
            dependencies=items,
            risks=risks,
            score=min(100.0, max(0.0, score)),
        )

    @staticmethod
    def compare_repositories(
        overview_a: RepoOverview,
        overview_b: RepoOverview,
        activity_a: RepoActivity,
        activity_b: RepoActivity,
        score_a: float,
        grade_a: str,
        score_b: float,
        grade_b: str,
        tech_stack_a: list[TechStackItem] | None = None,
        tech_stack_b: list[TechStackItem] | None = None,
    ) -> RepoComparisonResult:
        tech_stack_a = tech_stack_a or []
        tech_stack_b = tech_stack_b or []

        points_a = 0
        points_b = 0

        if score_a > score_b + 5:
            points_a += 2
        elif score_b > score_a + 5:
            points_b += 2
        elif score_a > score_b:
            points_a += 1
        elif score_b > score_a:
            points_b += 1

        if overview_a.stars > overview_b.stars:
            points_a += 1
        elif overview_b.stars > overview_a.stars:
            points_b += 1

        if activity_a.recent_commits_count > activity_b.recent_commits_count:
            points_a += 1
        elif activity_b.recent_commits_count > activity_a.recent_commits_count:
            points_b += 1

        has_ci_a = any(t.category == "ci_cd" for t in tech_stack_a)
        has_ci_b = any(t.category == "ci_cd" for t in tech_stack_b)
        if has_ci_a and not has_ci_b:
            points_a += 1
        elif has_ci_b and not has_ci_a:
            points_b += 1

        if points_a > points_b:
            winner = "repo_a"
            winner_name = overview_a.full_name
            verdict = (
                f"{overview_a.full_name} presenta mejor perfil global ({points_a} vs {points_b} puntos comparativos) "
                f"con una calificacion de {grade_a} ({score_a}/100) frente a {grade_b} ({score_b}/100)."
            )
        elif points_b > points_a:
            winner = "repo_b"
            winner_name = overview_b.full_name
            verdict = (
                f"{overview_b.full_name} presenta mejor perfil global ({points_b} vs {points_a} puntos comparativos) "
                f"con una calificacion de {grade_b} ({score_b}/100) frente a {grade_a} ({score_a}/100)."
            )
        else:
            winner = "tie"
            winner_name = "Empate tecnico"
            verdict = (
                f"Ambos repositorios presentan niveles de madurez muy similares ({score_a} vs {score_b} puntos). "
                f"La eleccion depende de requerimientos funcionales especificos."
            )

        summary = f"""# Comparativa de Repositorios: {overview_a.full_name} vs {overview_b.full_name}

| Criterio | {overview_a.full_name} | {overview_b.full_name} |
|---|---|---|
| **Health Score** | **{score_a}** ({grade_a}) | **{score_b}** ({grade_b}) |
| **Estrellas** | ⭐ {overview_a.stars:,} | ⭐ {overview_b.stars:,} |
| **Forks** | 🍴 {overview_a.forks:,} | 🍴 {overview_b.forks:,} |
| **Issues Abiertos** | 📌 {overview_a.open_issues} | 📌 {overview_b.open_issues} |
| **Commits Recientes (90d)** | 💻 {activity_a.recent_commits_count} | 💻 {activity_b.recent_commits_count} |
| **Ultimo Release** | 🏷️ {activity_a.latest_release_tag or "Sin releases"} | 🏷️ {activity_b.latest_release_tag or "Sin releases"} |
| **Licencia SPDX** | ⚖️ {overview_a.license or "N/A"} | ⚖️ {overview_b.license or "N/A"} |
| **Integracion Continua** | {"✅ Detectada" if has_ci_a else "❌ No"} | {"✅ Detectada" if has_ci_b else "❌ No"} |

### 🏆 Veredicto: {winner_name}
{verdict}
"""

        return RepoComparisonResult(
            repo_a=overview_a.full_name,
            repo_b=overview_b.full_name,
            overview_a=overview_a,
            overview_b=overview_b,
            activity_a=activity_a,
            activity_b=activity_b,
            score_a=score_a,
            grade_a=grade_a,
            score_b=score_b,
            grade_b=grade_b,
            winner=winner,
            verdict=verdict,
            summary=summary,
        )

    @staticmethod
    def generate_badge_svg(score: float, grade: str, label: str = "RepoLens", value_text: str | None = None) -> str:
        color_map = {
            "A+": "#4c1",
            "A": "#4c1",
            "B": "#97ca00",
            "C": "#dfb317",
            "D": "#fe7d37",
            "F": "#e05d44",
        }
        color = color_map.get(grade.upper(), "#9f9f9f")
        text_val = value_text if value_text is not None else f"{score:.0f}% {grade}"
        # El SVG se sirve como image/svg+xml con cache publica: un label o una nota
        # con "<" o "&" rompia el XML o permitia inyectar marcado (script en SVG
        # abierto directamente). Los anchos se calculan con el texto sin escapar.
        label_xml = xml_escape(label, {'"': "&quot;"})
        text_xml = xml_escape(text_val, {'"': "&quot;"})

        label_len = len(label)
        val_len = len(text_val)
        w_left = max(55, label_len * 7 + 12)
        w_right = max(50, val_len * 7 + 14)
        total_w = w_left + w_right
        x_left = w_left / 2
        x_right = w_left + (w_right / 2)

        return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="20" role="img" aria-label="{label_xml}: {text_xml}">
  <title>{label_xml}: {text_xml}</title>
  <linearGradient id="s" x2="0" y2="100%">
    <stop offset="0" stop-color="#bbb" stop-opacity=".1"/>
    <stop offset="1" stop-opacity=".1"/>
  </linearGradient>
  <clipPath id="r">
    <rect width="{total_w}" height="20" rx="3" fill="#fff"/>
  </clipPath>
  <g clip-path="url(#r)">
    <rect width="{w_left}" height="20" fill="#555"/>
    <rect x="{w_left}" width="{w_right}" height="20" fill="{color}"/>
    <rect width="{total_w}" height="20" fill="url(#s)"/>
  </g>
  <g fill="#fff" text-anchor="middle" font-family="Verdana,Geneva,DejaVu Sans,sans-serif" text-rendering="geometricPrecision" font-size="110">
    <text aria-hidden="true" x="{int(x_left * 10)}" y="150" fill="#010101" fill-opacity=".3" transform="scale(.1)" textLength="{w_left * 8 - 140}">{label_xml}</text>
    <text x="{int(x_left * 10)}" y="140" transform="scale(.1)" fill="#fff" textLength="{w_left * 8 - 140}">{label_xml}</text>
    <text aria-hidden="true" x="{int(x_right * 10)}" y="150" fill="#010101" fill-opacity=".3" transform="scale(.1)" textLength="{w_right * 8 - 140}">{text_xml}</text>
    <text x="{int(x_right * 10)}" y="140" transform="scale(.1)" fill="#fff" textLength="{w_right * 8 - 140}">{text_xml}</text>
  </g>
</svg>"""

