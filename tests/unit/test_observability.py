import app.core.observability as core_obs
import app.observability as legacy_obs


def test_observability_compatibility_reexports_same_collectors():
    """Verifica que app.observability y app.core.observability compartan las mismas instancias."""
    assert legacy_obs.REQUESTS is core_obs.REQUESTS
    assert legacy_obs.AGENT_RUNS is core_obs.AGENT_RUNS
    assert legacy_obs.TOOL_LATENCY is core_obs.TOOL_LATENCY
    assert legacy_obs.AUDITS_TOTAL is core_obs.AUDITS_TOTAL
    assert legacy_obs.timed_operation is core_obs.timed_operation
    assert legacy_obs.setup_observability is core_obs.setup_observability
