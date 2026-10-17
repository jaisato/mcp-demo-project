from __future__ import annotations

from datetime import datetime, timezone

from app.domain.audit import (
    HealthBreakdown,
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
