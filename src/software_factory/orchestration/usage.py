"""Id do workflow do aviso de uso da sessão."""

from software_factory.orchestration.models import UsageAlert


def usage_alert_workflow_id(alert: UsageAlert) -> str:
    return f"usage-alert-{alert.window.replace('_', '-')}-{alert.resets_at}"
