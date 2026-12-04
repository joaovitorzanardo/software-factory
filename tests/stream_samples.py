"""Eventos reais do `claude -p --output-format stream-json --verbose` (Claude Code com assinatura,
capturados em 2026-11-18), encurtados. Base dos testes da contagem de tokens."""

INIT_EVENT = {"type": "system", "subtype": "init", "model": "claude-opus-5-5"}

# Um evento `assistant` por bloco de conteúdo: o mesmo `message.id` aparece repetido. O
# `output_tokens` dele é um retrato do streaming, menor que o total da mensagem.
ASSISTANT_EVENT = {
    "type": "assistant",
    "message": {
        "id": "msg_011ChBVCgRW8h2r3ANTJ5jN2",
        "usage": {
            "input_tokens": 2,
            "cache_creation_input_tokens": 3143,
            "cache_read_input_tokens": 37118,
            "output_tokens": 4,
        },
        "content": [{"type": "text", "text": "..."}],
    },
}

# Emitido depois de cada resposta da API; `utilization` vem com granularidade de 0.01.
RATE_LIMIT_EVENT = {
    "type": "rate_limit_event",
    "rate_limit_info": {
        "status": "allowed",
        "resetsAt": 1795065000,
        "rateLimitType": "five_hour",
        "unifiedWindows": {
            "five_hour": {"utilization": 0.61, "resetsAt": 1795065000, "status": "allowed"},
            "seven_day": {"utilization": 0.1, "resetsAt": 1795568400, "status": "allowed"},
        },
    },
}

# `usage` soma a sessão inteira (todas as mensagens).
RESULT_EVENT = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "result": "Há 3 arquivos.",
    "num_turns": 2,
    "total_cost_usd": 0.3330276,
    "usage": {
        "input_tokens": 4,
        "cache_creation_input_tokens": 40261,
        "cache_read_input_tokens": 37118,
        "output_tokens": 175,
    },
}

# Edição negada (capturado em 2026-12-01 no template `claude` do E2B, Claude Code 2.1.332, com
# `--allowedTools "Read,Grep,Glob,Edit,Write,Bash"`): o subtipo é `success` mesmo com a negativa;
# a edição em `notes.md` passou e a de `.claude/` não. Encurtado.
DENIED_RESULT_EVENT = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "num_turns": 7,
    "stop_reason": "end_turn",
    "terminal_reason": "completed",
    "result": (
        "I changed `notes.md` but not `.claude/commands/research-week.md`. Editing the command"
        " file was blocked by a permission prompt that wasn't granted."
    ),
    "permission_denials": [
        {
            "tool_name": "Edit",
            "tool_use_id": "toolu_01NVobna6De1rAYySUVxpyKC",
            "tool_input": {
                "file_path": "/home/user/repo/.claude/commands/research-week.md",
                "old_string": "OLD",
                "new_string": "NEW",
                "replace_all": False,
            },
        }
    ],
}

# Mesma sessão com `--permission-mode bypassPermissions`: as duas edições passaram.
BYPASS_RESULT_EVENT = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "num_turns": 6,
    "stop_reason": "end_turn",
    "terminal_reason": "completed",
    "result": "Both files now have `OLD` replaced with `NEW`.",
    "permission_denials": [],
}

# PROVISÓRIO: trocar pelo stream real (Task 1 da PER-20). Montado a partir do formato conhecido:
# o `rate_limit_event` da janela de 5h rejeitada e o `result` de erro com o texto antigo
# `Claude AI usage limit reached|<epoch>`. Falta confirmar o exit code e se o `resetsAt` vem
# no texto do `result` ou só no evento.
USAGE_LIMIT_REJECTED_EVENT = {
    "type": "rate_limit_event",
    "rate_limit_info": {
        "status": "rejected",
        "resetsAt": 1795065000,
        "rateLimitType": "five_hour",
        "unifiedWindows": {
            "five_hour": {"utilization": 1.0, "resetsAt": 1795065000, "status": "rejected"},
            "seven_day": {"utilization": 0.4, "resetsAt": 1795568400, "status": "allowed"},
        },
    },
}

USAGE_LIMIT_RESULT_EVENT = {
    "type": "result",
    "subtype": "success",
    "is_error": True,
    "result": "Claude AI usage limit reached|1795065000",
    "num_turns": 1,
    "total_cost_usd": 0,
    "usage": {
        "input_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
        "output_tokens": 0,
    },
}

# PROVISÓRIO: trocar pelo stream real (Task 1 da PER-44). Limite semanal montado a partir do
# `USAGE_LIMIT_REJECTED_EVENT`: a janela `seven_day` rejeitada, a de 5h liberada, e o texto
# que o CLI escreve no limite semanal (sem o epoch `|<n>` do formato antigo).
WEEKLY_LIMIT_REJECTED_EVENT = {
    "type": "rate_limit_event",
    "rate_limit_info": {
        "status": "rejected",
        "resetsAt": 1795568400,
        "rateLimitType": "seven_day",
        "unifiedWindows": {
            "five_hour": {"utilization": 0.2, "resetsAt": 1795065000, "status": "allowed"},
            "seven_day": {"utilization": 1.0, "resetsAt": 1795568400, "status": "rejected"},
        },
    },
}

WEEKLY_LIMIT_RESULT_EVENT = {
    "type": "result",
    "subtype": "success",
    "is_error": True,
    "result": "You've hit your weekly limit · resets 8pm",
    "num_turns": 1,
    "total_cost_usd": 0,
    "usage": {
        "input_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
        "output_tokens": 0,
    },
}

# PROVISÓRIO: trocar pelo stream real (Task 1 da PER-44; capturar com uma API key de uma org do
# Console sem saldo). Crédito de API zerado, montado a partir do formato conhecido dos erros de
# API do Claude Code: um `assistant` sintético (`isApiErrorMessage`, `model == "<synthetic>"`,
# `error == "billing_error"`) com o texto do erro, e o `result` de erro com o mesmo texto.
# Sem `rate_limit_event` e sem horário de reset.
CREDIT_ASSISTANT_EVENT = {
    "type": "assistant",
    "error": "billing_error",
    "isApiErrorMessage": True,
    "message": {
        "id": "msg_synthetic_credit",
        "model": "<synthetic>",
        "role": "assistant",
        "content": [{"type": "text", "text": "Credit balance is too low"}],
        "usage": {
            "input_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            "output_tokens": 0,
        },
    },
}

CREDIT_RESULT_EVENT = {
    "type": "result",
    "subtype": "success",
    "is_error": True,
    "result": "Credit balance is too low",
    "num_turns": 1,
    "total_cost_usd": 0,
    "usage": {
        "input_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
        "output_tokens": 0,
    },
}

# Stream real de `claude -p --model claude-sonet-inexistente` (exit 1), recortado: modelo que
# não existe é erro da sessão, não limite de uso (PER-51).
MODEL_NOT_FOUND_TEXT = (
    "There's an issue with the selected model (claude-sonet-inexistente). It may not exist or "
    "you may not have access to it. Run --model to pick a different model."
)
MODEL_NOT_FOUND_ASSISTANT_EVENT = {
    "type": "assistant",
    "error": "model_not_found",
    "is_api_error_message": True,
    "api_error_status": 404,
    "api_error_type": "not_found_error",
    "message": {
        "id": "1d607b37-1775-4265-8c79-ce0a87cad8fb",
        "model": "<synthetic>",
        "role": "assistant",
        "stop_reason": "stop_sequence",
        "type": "message",
        "content": [{"type": "text", "text": MODEL_NOT_FOUND_TEXT}],
        "usage": {
            "input_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            "output_tokens": 0,
        },
    },
}
MODEL_NOT_FOUND_RESULT_EVENT = {
    "type": "result",
    "subtype": "success",
    "is_error": True,
    "terminal_reason": "api_error",
    "api_error_status": 404,
    "api_error_type": "not_found_error",
    "result": MODEL_NOT_FOUND_TEXT,
    "num_turns": 1,
    "total_cost_usd": 0,
    "usage": {
        "input_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
        "output_tokens": 0,
    },
}
