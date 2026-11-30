from __future__ import annotations

from typing import TYPE_CHECKING
from typing import Final

import pytest
import respx
from httpx import Response

from bitbucket.errors import BitbucketError
from bitbucket.models.merge import MergeParameters
from tests.conftest import BASE_URL

if TYPE_CHECKING:
    from bitbucket.client import BitbucketClient


def _pull_requests(client: BitbucketClient):
    return client.workspace("ws").repository("repo").pull_requests


@respx.mock
def test_pull_request_merge_posts_strategy_and_returns_task(client: BitbucketClient) -> None:
    # Arrange
    route = respx.post(f"{BASE_URL}/repositories/ws/repo/pullrequests/5/merge").mock(
        return_value=Response(202, json={"task_id": "abc"}),
    )
    payload = MergeParameters(merge_strategy="squash")
    # Act
    task = _pull_requests(client).merge(5, payload)
    # Assert
    assert task.task_id == "abc"
    assert route.calls[0].request.content == b'{"merge_strategy":"squash"}'


@respx.mock
def test_pull_request_merge_task_status_returns_terminal_state(client: BitbucketClient) -> None:
    # Arrange
    respx.get(f"{BASE_URL}/repositories/ws/repo/pullrequests/5/merge/task-status/abc").mock(
        return_value=Response(200, json={"task_status": "SUCCESS"}),
    )
    # Act
    status = _pull_requests(client).merge_task_status(5, "abc")
    # Assert
    assert status.task_status == "SUCCESS"


@respx.mock
def test_pull_request_merge_and_wait_polls_until_terminal(client: BitbucketClient) -> None:
    # Arrange
    respx.post(f"{BASE_URL}/repositories/ws/repo/pullrequests/5/merge").mock(
        return_value=Response(202, json={"task_id": "abc"}),
    )
    respx.get(f"{BASE_URL}/repositories/ws/repo/pullrequests/5/merge/task-status/abc").mock(
        side_effect=[
            Response(200, json={"task_status": "PENDING"}),
            Response(200, json={"task_status": "SUCCESS"}),
        ],
    )
    delays: list[float] = []
    # Act
    status = _pull_requests(client).merge_and_wait(5, sleep=delays.append)
    # Assert
    assert status.task_status == "SUCCESS"
    assert delays == [1.0]


@respx.mock
def test_pull_request_unapprove_returns_none(client: BitbucketClient) -> None:
    # Arrange
    route = respx.delete(f"{BASE_URL}/repositories/ws/repo/pullrequests/5/approve").mock(
        return_value=Response(204),
    )
    # Act
    result = _pull_requests(client).unapprove(5)
    # Assert
    assert result is None
    assert route.called


@respx.mock
def test_pull_request_decline_returns_declined_pull_request(client: BitbucketClient) -> None:
    # Arrange
    respx.post(f"{BASE_URL}/repositories/ws/repo/pullrequests/5/decline").mock(
        return_value=Response(200, json={"id": 5, "state": "DECLINED"}),
    )
    # Act
    result = _pull_requests(client).decline(5)
    # Assert
    assert result.state == "DECLINED"


@respx.mock
def test_pull_request_request_changes_returns_participant_account(client: BitbucketClient) -> None:
    # Arrange
    respx.post(f"{BASE_URL}/repositories/ws/repo/pullrequests/5/request-changes").mock(
        return_value=Response(200, json={"uuid": "{abc}"}),
    )
    # Act
    result = _pull_requests(client).request_changes(5)
    # Assert
    assert result.uuid == "{abc}"


@respx.mock
def test_pull_request_unrequest_changes_returns_none(client: BitbucketClient) -> None:
    # Arrange
    route = respx.delete(f"{BASE_URL}/repositories/ws/repo/pullrequests/5/request-changes").mock(
        return_value=Response(204),
    )
    # Act
    result = _pull_requests(client).unrequest_changes(5)
    # Assert
    assert result is None
    assert route.called


_MERGE: Final = f"{BASE_URL}/repositories/ws/repo/pullrequests/5/merge"


@respx.mock
def test_merge_and_wait_returns_success_without_polling_after_200(client: BitbucketClient) -> None:
    # Arrange
    respx.post(_MERGE).mock(return_value=Response(200, json={"id": 5, "state": "MERGED"}))
    poll = respx.get(url__startswith=f"{_MERGE}/task-status/").mock(return_value=Response(200, json={}))
    # Act
    status = _pull_requests(client).merge_and_wait(5, timeout=0)
    # Assert
    assert status.task_status == "SUCCESS"
    assert status.pull_request is not None
    assert status.pull_request.id == 5
    assert not poll.called


@respx.mock
def test_merge_and_wait_polls_the_task_id_from_the_location_header(client: BitbucketClient) -> None:
    # Arrange
    respx.post(_MERGE).mock(return_value=Response(202, headers={"Location": f"{_MERGE}/task-status/abc"}))
    poll = respx.get(f"{_MERGE}/task-status/abc").mock(
        return_value=Response(200, json={"task_status": "SUCCESS", "merge_result": {"id": 5}}),
    )
    # Act
    status = _pull_requests(client).merge_and_wait(5)
    # Assert
    assert poll.called
    assert status.pull_request is not None
    assert status.pull_request.id == 5


@respx.mock
def test_merge_and_wait_raises_without_polling_when_202_has_no_task_id(client: BitbucketClient) -> None:
    # Arrange
    respx.post(_MERGE).mock(return_value=Response(202))
    poll = respx.get(url__startswith=f"{_MERGE}/task-status/").mock(return_value=Response(200, json={}))
    # Act
    with pytest.raises(BitbucketError):
        _pull_requests(client).merge_and_wait(5)
    # Assert
    assert not poll.called
