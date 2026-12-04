from temporalio import activity
from temporalio.exceptions import ApplicationError

from software_factory.linear.client import LinearClient
from software_factory.orchestration.dependencies import RELATIONS_PAGE_SIZE
from software_factory.orchestration.dependencies import unfinished_blockers as open_blockers
from software_factory.orchestration.models import (
    AttachLinkRequest,
    Blocker,
    BlocksRelationRequest,
    CommentRequest,
    CreateIssueRequest,
    FollowUpIssue,
    MoveIssueRequest,
    SubIssue,
    SubIssueRequest,
)

ISSUE_STATES_QUERY = """
query($id: String!) {
  issue(id: $id) { state { id name } team { states { nodes { id name } } } }
}
"""

# `inverseRelations`: relações em que esta issue é o alvo; `blocks` ali = a outra issue bloqueia esta.
BLOCKERS_QUERY = f"""
query($id: String!) {{
  issue(id: $id) {{
    inverseRelations(first: {RELATIONS_PAGE_SIZE}) {{
      nodes {{ type issue {{ identifier title url completedAt state {{ name type }} }} }}
    }}
  }}
}}
"""

UPDATE_STATE_MUTATION = """
mutation($id: String!, $stateId: String!) {
  issueUpdate(id: $id, input: {stateId: $stateId}) { success }
}
"""

COMMENT_EXISTS_QUERY = """
query($issueId: String!, $commentId: ID!) {
  issue(id: $issueId) { comments(filter: {id: {eq: $commentId}}) { nodes { id } } }
}
"""

COMMENT_CREATE_MUTATION = """
mutation($input: CommentCreateInput!) {
  commentCreate(input: $input) { success comment { id } }
}
"""

COMMENT_UPDATE_MUTATION = """
mutation($id: String!, $body: String!) { commentUpdate(id: $id, input: {body: $body}) { success } }
"""

ISSUE_EXISTS_QUERY = """
query($id: ID!) {
  issues(filter: {id: {eq: $id}}) { nodes { identifier url } }
}
"""

ISSUE_TEAM_QUERY = """
query($originId: String!) {
  issue(id: $originId) { team { id } }
}
"""

ISSUE_CREATE_MUTATION = """
mutation($input: IssueCreateInput!) {
  issueCreate(input: $input) { success issue { identifier url } }
}
"""

SUB_ISSUE_EXISTS_QUERY = """
query($id: ID!) {
  issues(filter: {id: {eq: $id}}) { nodes { id identifier url state { name } } }
}
"""

PARENT_ISSUE_QUERY = """
query($id: String!) {
  issue(id: $id) {
    team { id states { nodes { id name type position } } }
    project { id }
    labels { nodes { id } }
  }
}
"""

SUB_ISSUE_CREATE_MUTATION = """
mutation($input: IssueCreateInput!) {
  issueCreate(input: $input) { success issue { id identifier url state { name } } }
}
"""

RELATIONS_QUERY = """
query($id: String!) {
  issue(id: $id) { relations(first: 50) { nodes { type relatedIssue { id } } } }
}
"""

RELATION_CREATE_MUTATION = """
mutation($input: IssueRelationCreateInput!) {
  issueRelationCreate(input: $input) { success }
}
"""

ATTACHMENTS_QUERY = """
query($id: String!) {
  issue(id: $id) { attachments(first: 100) { nodes { url } } }
}
"""

ATTACHMENT_CREATE_MUTATION = """
mutation($input: AttachmentCreateInput!) {
  attachmentCreate(input: $input) { success }
}
"""


class LinearActivities:
    def __init__(self, client: LinearClient) -> None:
        self.client = client

    @activity.defn
    async def move_issue(self, request: MoveIssueRequest) -> bool:
        """True se a issue terminou em `to_state`; False se a guarda `from_state` pulou."""
        data = await self.client.execute(ISSUE_STATES_QUERY, {"id": request.issue_id})
        issue = data.get("issue")
        if issue is None:
            raise ApplicationError(
                f"issue {request.issue_id} não encontrada no Linear", non_retryable=True
            )
        current = issue["state"]["name"]
        states = issue["team"]["states"]["nodes"]
        names = {s["name"].lower() for s in states}
        missing = [
            name for name in (request.to_state, *request.require_states) if name.lower() not in names
        ]
        if missing:
            available = ", ".join(s["name"] for s in states)
            raise ApplicationError(
                f"status {', '.join(map(repr, missing))} não existe no time da issue"
                f" (há: {available})",
                non_retryable=True,
            )
        # Já no destino (inclusive retry após uma mutation aplicada): nada a fazer.
        if current.lower() == request.to_state.lower():
            return True
        if request.from_state and current.lower() != request.from_state.lower():
            activity.logger.info(
                "issue %s está em %r, não em %r; não move para %r",
                request.issue_id,
                current,
                request.from_state,
                request.to_state,
            )
            return False

        target = next(s for s in states if s["name"].lower() == request.to_state.lower())
        result = await self.client.execute(
            UPDATE_STATE_MUTATION, {"id": request.issue_id, "stateId": target["id"]}
        )
        if not result["issueUpdate"]["success"]:
            raise ApplicationError(f"Linear não atualizou o status da issue {request.issue_id}")
        activity.logger.info("issue %s: %r → %r", request.issue_id, current, target["name"])
        return True

    @activity.defn
    async def unfinished_blockers(self, issue_id: str) -> list[Blocker]:
        """Issues que bloqueiam `issue_id` e ainda não foram concluídas."""
        data = await self.client.execute(BLOCKERS_QUERY, {"id": issue_id})
        issue = data.get("issue")
        if issue is None:
            raise ApplicationError(f"issue {issue_id} não encontrada no Linear", non_retryable=True)
        return open_blockers(issue["inverseRelations"]["nodes"])

    async def _comment_exists(self, issue_id: str, comment_id: str) -> bool:
        data = await self.client.execute(
            COMMENT_EXISTS_QUERY, {"issueId": issue_id, "commentId": comment_id}
        )
        issue = data.get("issue")
        if issue is None:
            raise ApplicationError(f"issue {issue_id} não encontrada no Linear", non_retryable=True)
        return bool(issue["comments"]["nodes"])

    async def _create_comment(self, request: CommentRequest) -> str:
        result = await self.client.execute(
            COMMENT_CREATE_MUTATION,
            {
                "input": {
                    "id": request.comment_id,
                    "issueId": request.issue_id,
                    "body": request.body,
                }
            },
        )
        created = result["commentCreate"]
        if not created["success"]:
            raise ApplicationError(f"Linear não criou o comentário na issue {request.issue_id}")
        activity.logger.info(
            "comentário %s criado na issue %s", request.comment_id, request.issue_id
        )
        return created["comment"]["id"]

    @activity.defn
    async def post_comment(self, request: CommentRequest) -> str:
        """Id do comentário; idempotente: se `comment_id` já existe, não cria de novo."""
        # Retry depois de um comentário já criado: devolve o id sem mutation.
        if await self._comment_exists(request.issue_id, request.comment_id):
            return request.comment_id

        return await self._create_comment(request)

    @activity.defn
    async def upsert_comment(self, request: CommentRequest) -> str:
        """Id do comentário; cria se `comment_id` não existe, senão troca o corpo."""
        if not await self._comment_exists(request.issue_id, request.comment_id):
            return await self._create_comment(request)

        result = await self.client.execute(
            COMMENT_UPDATE_MUTATION, {"id": request.comment_id, "body": request.body}
        )
        if not result["commentUpdate"]["success"]:
            raise ApplicationError(
                f"Linear não atualizou o comentário {request.comment_id} da issue {request.issue_id}"
            )
        activity.logger.info(
            "comentário %s atualizado na issue %s", request.comment_id, request.issue_id
        )
        return request.comment_id

    @activity.defn
    async def create_issue(self, request: CreateIssueRequest) -> FollowUpIssue:
        """Follow-up no time da issue de origem; idempotente pelo id gerado pelo cliente.

        Criada sem labels: as de gatilho (Feature/Bug) fariam a factory iniciar nela sozinha.
        """
        existing = await self.client.execute(ISSUE_EXISTS_QUERY, {"id": request.new_issue_id})
        nodes = existing["issues"]["nodes"]
        # Retry depois de uma issue já criada: devolve a existente sem mutation.
        if nodes:
            return FollowUpIssue(identifier=nodes[0]["identifier"], url=nodes[0]["url"])

        data = await self.client.execute(ISSUE_TEAM_QUERY, {"originId": request.origin_issue_id})
        origin = data.get("issue")
        if origin is None:
            raise ApplicationError(
                f"issue {request.origin_issue_id} não encontrada no Linear", non_retryable=True
            )

        result = await self.client.execute(
            ISSUE_CREATE_MUTATION,
            {
                "input": {
                    "id": request.new_issue_id,
                    "teamId": origin["team"]["id"],
                    "title": request.title,
                    "description": request.description,
                }
            },
        )
        created = result["issueCreate"]
        if not created["success"]:
            raise ApplicationError(
                f"Linear não criou o follow-up da issue {request.origin_issue_id}"
            )
        issue = created["issue"]
        activity.logger.info(
            "follow-up %s criado a partir da issue %s", issue["identifier"], request.origin_issue_id
        )
        return FollowUpIssue(identifier=issue["identifier"], url=issue["url"])

    @activity.defn
    async def create_sub_issue(self, request: SubIssueRequest) -> SubIssue:
        """Sub-issue da divisão (PER-50), idempotente pelo id gerado no workflow.

        Nasce em Backlog: em To Do a factory começaria nela antes das relações `blocks` existirem.
        Leva projeto e labels da mãe (inclui a de gatilho, para ser pega quando for para To Do).
        """
        existing = await self.client.execute(SUB_ISSUE_EXISTS_QUERY, {"id": request.new_issue_id})
        nodes = existing["issues"]["nodes"]
        if nodes:
            return _sub_issue(nodes[0])

        data = await self.client.execute(PARENT_ISSUE_QUERY, {"id": request.parent_issue_id})
        parent = data.get("issue")
        if parent is None:
            raise ApplicationError(
                f"issue {request.parent_issue_id} não encontrada no Linear", non_retryable=True
            )
        backlog = [s for s in parent["team"]["states"]["nodes"] if s.get("type") == "backlog"]
        if not backlog:
            raise ApplicationError(
                "time sem status do tipo backlog: as sub-issues não podem nascer em To Do "
                "(a factory começaria antes das dependências existirem)",
                non_retryable=True,
            )
        state = min(backlog, key=lambda s: s.get("position", 0))
        issue_input = {
            "id": request.new_issue_id,
            "teamId": parent["team"]["id"],
            "title": request.title,
            "description": request.description,
            "parentId": request.parent_issue_id,
            "labelIds": [label["id"] for label in parent["labels"]["nodes"]],
            "stateId": state["id"],
        }
        if parent.get("project"):
            issue_input["projectId"] = parent["project"]["id"]
        result = await self.client.execute(SUB_ISSUE_CREATE_MUTATION, {"input": issue_input})
        created = result["issueCreate"]
        if not created["success"]:
            raise ApplicationError(
                f"Linear não criou a sub-issue da issue {request.parent_issue_id}"
            )
        sub = _sub_issue(created["issue"])
        activity.logger.info(
            "sub-issue %s criada a partir da issue %s", sub.identifier, request.parent_issue_id
        )
        return sub

    @activity.defn
    async def create_blocks_relation(self, request: BlocksRelationRequest) -> None:
        """`blocker_id` bloqueia `blocked_id`; não duplica uma relação `blocks` já existente."""
        data = await self.client.execute(RELATIONS_QUERY, {"id": request.blocker_id})
        issue = data.get("issue")
        if issue is None:
            raise ApplicationError(
                f"issue {request.blocker_id} não encontrada no Linear", non_retryable=True
            )
        for relation in issue["relations"]["nodes"]:
            if relation["type"] == "blocks" and relation["relatedIssue"]["id"] == request.blocked_id:
                return
        result = await self.client.execute(
            RELATION_CREATE_MUTATION,
            {
                "input": {
                    "issueId": request.blocker_id,
                    "relatedIssueId": request.blocked_id,
                    "type": "blocks",
                }
            },
        )
        if not result["issueRelationCreate"]["success"]:
            raise ApplicationError(
                f"Linear não criou a relação blocks {request.blocker_id} → {request.blocked_id}"
            )

    @activity.defn
    async def attach_link(self, request: AttachLinkRequest) -> None:
        """Anexa o link à issue; idempotente pela URL (já anexada: sem mutation)."""
        data = await self.client.execute(ATTACHMENTS_QUERY, {"id": request.issue_id})
        issue = data.get("issue")
        if issue is None:
            raise ApplicationError(
                f"issue {request.issue_id} não encontrada no Linear", non_retryable=True
            )
        if any(node["url"] == request.url for node in issue["attachments"]["nodes"]):
            return

        result = await self.client.execute(
            ATTACHMENT_CREATE_MUTATION,
            {
                "input": {
                    "issueId": request.issue_id,
                    "url": request.url,
                    "title": request.title,
                    "subtitle": request.subtitle,
                }
            },
        )
        if not result["attachmentCreate"]["success"]:
            raise ApplicationError(f"Linear não anexou o link na issue {request.issue_id}")
        activity.logger.info("link %s anexado à issue %s", request.url, request.issue_id)


def _sub_issue(node: dict) -> SubIssue:
    return SubIssue(
        issue_id=node["id"], identifier=node["identifier"], url=node["url"], state=node["state"]["name"]
    )
