"""Rotas `POST /api/executions/{ref}/...` das ações da UI (PER-53), atrás de Bearer ou cookie de sessão
(`http_auth.auth_dependency`; ação por cookie exige `X-Factory-UI: 1`).

As rotas só escrevem no Linear (comentário e status) e nunca sinalizam o Temporal: o webhook do Linear
devolve o reply ao workflow pelo caminho de sempre. Rotas `async`; o SQLite vai para `asyncio.to_thread`
(uma conexão só leitura por requisição) e o client do Temporal é lido de `request.app.state.temporal`
a cada requisição, porque o lifespan o cria depois de `create_private_app`.
"""

import asyncio
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from temporalio.exceptions import ApplicationError

from software_factory.http_auth import auth_dependency
from software_factory.linear.actions import (
    UI_FOOTER,
    LinearActionError,
    action_comment_id,
    issue_states,
    move_issue_to,
    reply_comment,
)
from software_factory.linear.client import LinearClient
from software_factory.orchestration.issue_view import STATUS_RUNNING
from software_factory.orchestration.models import STATE_PAUSED, QuestionReason
from software_factory.ui import reads
from software_factory.ui.http_api import UiBackend
from software_factory.ui.temporal_reads import TemporalUnavailable, runs_for_issue

logger = logging.getLogger(__name__)

MAX_ANSWER_CHARS = 10_000
LINEAR_OFF = "LINEAR_API_KEY ausente: ações pela UI desligadas"
BAD_ANSWER = 'corpo inválido: envie {"text": "..."}'
BAD_SHA = 'corpo inválido: envie {"sha": "..."}'


@contextmanager
def _linear_errors() -> Iterator[None]:
    """Recusa de negócio do Linear vira 409; falha do Linear, 502; Temporal fora, 503."""
    try:
        yield
    except LinearActionError as error:
        raise HTTPException(409, str(error)) from None
    except (ApplicationError, httpx.HTTPError) as error:
        # `str(error)` do ApplicationError/httpx não carrega a chave (ela só vai no cabeçalho).
        logger.warning("ação da UI: falha no Linear: %s", error)
        raise HTTPException(502, f"Linear: {error}") from None
    except TemporalUnavailable as error:
        raise HTTPException(503, f"Temporal indisponível: {error}") from None


async def _json_body(request: Request, key: str, message: str) -> str:
    """Valor string de `key` no corpo JSON, com `strip()`; 422 com `message` se faltar ou não for string."""
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(422, message) from None
    value = body.get(key) if isinstance(body, dict) else None
    if not isinstance(value, str):
        raise HTTPException(422, message)
    return value.strip()


def _find_issue(backend: UiBackend, ref: str) -> str:
    with reads.readonly(backend.db_path) as conn:
        issue = reads.find_issue(conn, ref)
    if issue is None:
        raise HTTPException(404, f"issue {ref} não encontrada")
    return issue.issue_id


def _open_questions(backend: UiBackend, issue_id: str) -> list[dict]:
    with reads.readonly(backend.db_path) as conn:
        return [q for q in reads.open_questions(conn) if q["issue_id"] == issue_id]


async def _waiting_question(request: Request, backend: UiBackend, issue_id: str) -> dict[str, Any]:
    """Pergunta aberta mais recente da issue cujo run (workflow_id e run_id) está `running`; senão 409."""
    questions = await asyncio.to_thread(_open_questions, backend, issue_id)
    if questions:
        runs = await runs_for_issue(request.app.state.temporal, issue_id)
        running = {
            (r.workflow_id, r.run_id) for r in runs if r.execution.status == STATUS_RUNNING
        }
        for question in reversed(questions):
            if (question["workflow_id"], question.get("run_id")) in running:
                return question
    raise HTTPException(409, "a issue não está aguardando resposta")


def build_actions_router(token: str, backend: UiBackend, linear: LinearClient | None) -> APIRouter:
    router = APIRouter(prefix="/api", dependencies=[Depends(auth_dependency(token))])

    def require_linear() -> LinearClient:
        if linear is None:
            raise HTTPException(503, LINEAR_OFF)
        return linear

    async def post_reply(
        client: LinearClient, issue_id: str, question: dict, comment_id: str, body: str
    ) -> str:
        created = await reply_comment(client, issue_id, question["comment_id"], comment_id, body)
        return "posted" if created else "already_posted"

    @router.post("/executions/{ref}/answer")
    async def answer(ref: str, request: Request) -> dict[str, Any]:
        client = require_linear()
        text = await _json_body(request, "text", BAD_ANSWER)
        if not text or len(text) > MAX_ANSWER_CHARS:
            raise HTTPException(422, BAD_ANSWER)
        issue_id = await asyncio.to_thread(_find_issue, backend, ref)
        with _linear_errors():
            question = await _waiting_question(request, backend, issue_id)
            if question["reason"] == QuestionReason.SENSITIVE_MERGE.value:
                raise HTTPException(409, "pergunta de merge sensível: use /approve-merge")
            comment_id = action_comment_id("answer", question["comment_id"])
            status = await post_reply(client, issue_id, question, comment_id, text + UI_FOOTER)
        return {"status": status, "comment_id": comment_id}

    @router.post("/executions/{ref}/approve-merge")
    async def approve_merge(ref: str, request: Request) -> dict[str, Any]:
        client = require_linear()
        sha = (await _json_body(request, "sha", BAD_SHA)).lower()
        if not sha:
            raise HTTPException(422, BAD_SHA)
        issue_id = await asyncio.to_thread(_find_issue, backend, ref)
        with _linear_errors():
            question = await _waiting_question(request, backend, issue_id)
            if question["reason"] != QuestionReason.SENSITIVE_MERGE.value:
                raise HTTPException(409, "não há confirmação de merge sensível pendente")
            asked = question["sha"] or ""
            if sha != asked.lower():
                raise HTTPException(409, f"o sha perguntado agora é {asked}; houve push depois")
            comment_id = action_comment_id("approve-merge", question["comment_id"], asked)
            body = f"Confirmo o merge do sha `{asked}`." + UI_FOOTER
            status = await post_reply(client, issue_id, question, comment_id, body)
        return {"status": status, "comment_id": comment_id, "sha": asked}

    @router.post("/executions/{ref}/stop")
    async def stop(ref: str, request: Request) -> dict[str, Any]:
        client = require_linear()
        issue_id = await asyncio.to_thread(_find_issue, backend, ref)
        with _linear_errors():
            states = await issue_states(client, issue_id)
            if states.current.lower() == STATE_PAUSED.lower():
                return {"status": "already_paused"}
            if not any(s["name"].lower() == STATE_PAUSED.lower() for s in states.states):
                # Antes do Temporal: sem o status não há o que fazer, rode ou não uma execução.
                available = ", ".join(s["name"] for s in states.states)
                raise HTTPException(
                    409, f"status {STATE_PAUSED!r} não existe no time da issue (há: {available})"
                )
            runs = await runs_for_issue(request.app.state.temporal, issue_id)
            if not any(r.execution.status == STATUS_RUNNING for r in runs):
                raise HTTPException(409, "nenhuma execução rodando para esta issue")
            await move_issue_to(client, issue_id, states, STATE_PAUSED)
        return {"status": "paused"}

    return router
