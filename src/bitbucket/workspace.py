from __future__ import annotations

from typing import TYPE_CHECKING
from typing import Any
from typing import cast

from bitbucket._pagination import paginate
from bitbucket.ids import ProjectKey
from bitbucket.ids import RepositorySlug
from bitbucket.models.permission import RepositoryPermission
from bitbucket.models.pull_request import PullRequest
from bitbucket.models.workspace import Workspace
from bitbucket.models.workspace import WorkspaceMembership
from bitbucket.project import ProjectClient
from bitbucket.repository import RepositoryClient
from bitbucket.resources.base import page_from_payload
from bitbucket.resources.hooks import HooksResource
from bitbucket.resources.pipelines_config import WorkspacePipelinesConfig
from bitbucket.resources.projects import ProjectsResource
from bitbucket.resources.repositories import RepositoriesResource
from bitbucket.resources.search import SearchResource
from bitbucket.resources.snippets import SnippetsResource
from bitbucket.resources.workspaces import WorkspaceMembersResource
from bitbucket.resources.workspaces import WorkspacePermissionsResource
from bitbucket.retry import CqsKind
from bitbucket.snippet import SnippetClient

if TYPE_CHECKING:
    from collections.abc import Iterator

    from bitbucket._pagination import Page
    from bitbucket._transport import Transport
    from bitbucket.ids import WorkspaceSlug
    from bitbucket.models.pull_request import PullRequestState


class WorkspaceClient:
    def __init__(self, transport: Transport, slug: WorkspaceSlug) -> None:
        self.slug = slug
        self._transport = transport
        self.repositories = RepositoriesResource(transport, slug)
        self.hooks = HooksResource(transport, f"/workspaces/{slug}")
        self.projects = ProjectsResource(transport, f"/workspaces/{slug}")
        self.members = WorkspaceMembersResource(transport, f"/workspaces/{slug}")
        self.permissions = WorkspacePermissionsResource(transport, f"/workspaces/{slug}")
        self.search = SearchResource(transport, f"/workspaces/{slug}")
        self.pipelines_config = WorkspacePipelinesConfig(transport, f"/workspaces/{slug}")
        self.snippets = SnippetsResource(transport, f"/snippets/{slug}")

    def repository(self, slug: RepositorySlug | str) -> RepositoryClient:
        return RepositoryClient(self._transport, self.slug, RepositorySlug(str(slug)))

    def snippet(self, snippet_id: str) -> SnippetClient:
        return SnippetClient(self._transport, self.slug, snippet_id)

    def project(self, key: ProjectKey | str) -> ProjectClient:
        return ProjectClient(self._transport, self.slug, ProjectKey(str(key)))

    # GET .../workspaces/{workspace}
    def get(self) -> Workspace:
        data = self._transport.request("GET", f"/workspaces/{self.slug}", kind=CqsKind.QUERY)
        return Workspace.model_validate(data)

    # GET .../workspaces/{workspace}/settings/gpg/public-key
    def gpg_public_key(self) -> str:
        # Plain text; one key, or two while Bitbucket rotates it.
        path = f"/workspaces/{self.slug}/settings/gpg/public-key"
        return self._transport.request_text("GET", path, kind=CqsKind.QUERY)

    # GET .../user/workspaces/{workspace}/permission
    def my_permission(self) -> WorkspaceMembership:
        data = self._transport.request("GET", f"/user/workspaces/{self.slug}/permission", kind=CqsKind.QUERY)
        return WorkspaceMembership.model_validate(data)

    # GET .../user/workspaces/{workspace}/permissions/repositories (auto-paginating)
    def my_repository_permissions(
        self,
        *,
        q: str | None = None,
        sort: str | None = None,
    ) -> Iterator[RepositoryPermission]:
        return paginate(lambda cursor: self.my_repository_permissions_page(q=q, sort=sort, cursor=cursor))

    # GET .../user/workspaces/{workspace}/permissions/repositories
    def my_repository_permissions_page(
        self,
        *,
        q: str | None = None,
        sort: str | None = None,
        cursor: str | None = None,
    ) -> Page[RepositoryPermission]:
        if cursor:
            data = self._transport.request("GET", cursor, kind=CqsKind.QUERY)
        else:
            path = f"/user/workspaces/{self.slug}/permissions/repositories"
            data = self._transport.request("GET", path, kind=CqsKind.QUERY, params={"q": q, "sort": sort})
        return page_from_payload(cast("dict[str, Any]", data), RepositoryPermission)

    # GET .../workspaces/{workspace}/pullrequests/{user} (auto-paginating)
    def pull_requests_by_author(
        self,
        user: str,
        *,
        states: list[PullRequestState] | None = None,
        fields: str | None = None,
    ) -> Iterator[PullRequest]:
        # Returns PRs *authored* by `user`. Replacement for
        # /2.0/pullrequests/{user} (removed 2025-02-20); the workspace-scoped
        # route ignores the old `role` parameter.
        return paginate(
            lambda cursor: self.pull_requests_by_author_page(user, states=states, fields=fields, cursor=cursor)
        )

    # GET .../workspaces/{workspace}/pullrequests/{user}
    def pull_requests_by_author_page(
        self,
        user: str,
        *,
        states: list[PullRequestState] | None = None,
        fields: str | None = None,
        cursor: str | None = None,
    ) -> Page[PullRequest]:
        if cursor:
            data = self._transport.request("GET", cursor, kind=CqsKind.QUERY)
        else:
            params: dict[str, Any] = {"state": states, "fields": fields}
            path = f"/workspaces/{self.slug}/pullrequests/{user}"
            data = self._transport.request("GET", path, kind=CqsKind.QUERY, params=params)
        return page_from_payload(cast("dict[str, Any]", data), PullRequest)

    # GET /internal/workspaces/{workspace}/pullrequests (auto-paginating); unofficial, outside the spec
    def internal_pull_requests(
        self,
        *,
        q: str | None = None,
        sort: str | None = None,
        fields: str | None = None,
    ) -> Iterator[PullRequest]:
        return paginate(lambda cursor: self.internal_pull_requests_page(q=q, sort=sort, fields=fields, cursor=cursor))

    # GET /internal/workspaces/{workspace}/pullrequests; unofficial, so it may break without notice
    def internal_pull_requests_page(
        self,
        *,
        q: str | None = None,
        sort: str | None = None,
        fields: str | None = None,
        cursor: str | None = None,
    ) -> Page[PullRequest]:
        # Outside the OpenAPI spec and with no stability promise: it can change or
        # reject a token without notice. It is the only workspace-wide query that
        # filters on reviewers. Its `state` parameter is ignored, so put the state in
        # `q`; `source` and `destination` come back empty unless `fields` asks for them.
        # No per-repository fallback here by design: bitbucket-unofficial-cli owns it,
        # so a failure of this route surfaces to the caller.
        if cursor:
            data = self._transport.request("GET", cursor, kind=CqsKind.QUERY)
        else:
            path = self._transport.origin_url(f"/internal/workspaces/{self.slug}/pullrequests")
            params = {"q": q, "sort": sort, "fields": fields}
            data = self._transport.request("GET", path, kind=CqsKind.QUERY, params=params)
        return page_from_payload(cast("dict[str, Any]", data), PullRequest)
