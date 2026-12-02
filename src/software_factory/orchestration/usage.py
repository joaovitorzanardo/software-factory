"""Id do workflow do aviso de uso da sessão."""

from software_factory.orchestration.models import UsageAlert


def usage_alert_workflow_id(alert: UsageAlert) -> str:
    window = alert.window.replace("_", "-")
    # Claude mantém o formato original (ids de avisos já iniciados).
    prefix = "usage-alert" if alert.provider == "claude" else f"usage-alert-{alert.provider}"
    return f"{prefix}-{window}-{alert.resets_at}"
