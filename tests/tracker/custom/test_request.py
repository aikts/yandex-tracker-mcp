"""The funnel every Tracker request goes through.

`TrackerClient._request` is the one place that builds the headers, translates a
timeout, turns a non-2xx into `TrackerAPIError` and maps the statuses that have
a meaning of their own onto a domain error. It used to be sixty copies of those
lines, one per method, and the copies drifted: `TrackerAPITimeout` reached the
caller from `boards_list` alone, every other method answered a timeout with an
empty message. These tests cover the funnel itself - that the sixty callers
still behave is what the rest of the suite says.
"""

import aiohttp
import pytest
from aiohttp import ClientTimeout, FormData
from aioresponses import aioresponses
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.trace import SpanKind, StatusCode

from mcp_tracker import telemetry
from mcp_tracker.tracker.custom.client import TrackerClient
from mcp_tracker.tracker.custom.errors import (
    IssueNotFound,
    IssueVersionConflict,
    TrackerAPIConnectionError,
    TrackerAPIError,
    TrackerAPITimeout,
)
from tests.aioresponses_utils import RequestCapture

URL = "https://api.tracker.yandex.net/v3/thing"
PATH = "v3/thing"

VERBS = ["GET", "POST", "PATCH", "DELETE"]

# The statuses `conflict=` covers: 409 from an issue update with a stale
# `version`, 412 from a component update with one.
CONFLICT_STATUSES = [409, 412]


@pytest.mark.parametrize("http_status", [200, 422])
async def test_tracker_trace_is_a_child_and_omits_request_data(
    tracker_client: TrackerClient, monkeypatch: pytest.MonkeyPatch, http_status: int
) -> None:
    monkeypatch.delenv("OTEL_SDK_DISABLED", raising=False)
    provider = TracerProvider(sampler=ALWAYS_ON, shutdown_on_exit=False)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer(__name__)
    monkeypatch.setattr(telemetry, "_tracer", tracer)

    try:
        with (
            tracer.start_as_current_span("tools/call") as parent,
            aioresponses() as mock,
        ):
            mock.get(
                f"{URL}?token=private", status=http_status, body="private response"
            )
            try:
                await tracker_client._read(
                    "GET", PATH, auth=None, params={"token": "private"}
                )
            except TrackerAPIError:
                assert http_status == 422

        child, _ = exporter.get_finished_spans()
        assert child.kind is SpanKind.CLIENT
        assert child.parent == parent.get_span_context()
        expected = {
            "http.request.method": "GET",
            "http.response.status_code": http_status,
        }
        if http_status == 422:
            assert child.status.status_code is StatusCode.ERROR
            expected["error.type"] = "TrackerAPIError"
        assert child.attributes == expected
        assert not child.events
    finally:
        provider.shutdown()


class TestRequestForwarding:
    @pytest.mark.parametrize("verb", VERBS)
    async def test_sends_the_verb_url_and_auth_headers(
        self, tracker_client: TrackerClient, verb: str
    ) -> None:
        capture = RequestCapture(payload={"ok": True})

        with aioresponses() as m:
            m.add(URL, method=verb, callback=capture.callback)

            async with tracker_client._request(verb, PATH, auth=None) as response:
                assert response.status == 200

        capture.assert_called_once()
        assert capture.last_request.url.path == "/v3/thing"
        capture.last_request.assert_headers(
            {"Authorization": "OAuth test-token", "X-Org-ID": "test-org"}
        )

    async def test_forwards_params_and_json_body(
        self, tracker_client: TrackerClient
    ) -> None:
        capture = RequestCapture(payload={"ok": True})

        with aioresponses() as m:
            m.post(f"{URL}?perPage=25", callback=capture.callback)

            async with tracker_client._request(
                "POST",
                PATH,
                auth=None,
                params={"perPage": 25},
                json={"query": "Queue: TEST"},
            ) as response:
                assert response.status == 200

        capture.last_request.assert_param("perPage", 25)
        capture.last_request.assert_json_body({"query": "Queue: TEST"})

    async def test_forwards_a_multipart_body(
        self, tracker_client: TrackerClient
    ) -> None:
        capture = RequestCapture(status=201, payload={"ok": True})
        form = FormData()
        form.add_field("file", b"bytes", filename="a.txt")

        with aioresponses() as m:
            m.post(URL, callback=capture.callback)

            async with tracker_client._request(
                "POST", PATH, auth=None, data=form
            ) as response:
                assert response.status == 201

        parts = await capture.last_request.get_multipart_parts()
        assert [(p.name, p.filename, p.content) for p in parts] == [
            ("file", "a.txt", b"bytes")
        ]


class TestRequestTimeout:
    async def test_a_request_gets_the_client_budget_by_default(
        self, tracker_client: TrackerClient
    ) -> None:
        capture = RequestCapture(payload={"ok": True})

        with aioresponses() as m:
            m.get(URL, callback=capture.callback)

            async with tracker_client._request("GET", PATH, auth=None):
                pass

        assert capture.last_request.timeout == ClientTimeout(
            total=tracker_client._timeout
        )

    async def test_a_request_can_carry_its_own_budget(
        self, tracker_client: TrackerClient
    ) -> None:
        capture = RequestCapture(payload={"ok": True})

        with aioresponses() as m:
            m.post(URL, callback=capture.callback)

            async with tracker_client._request("POST", PATH, auth=None, timeout=123):
                pass

        assert capture.last_request.timeout == ClientTimeout(total=123)

    async def test_a_timeout_names_the_budget_and_setting_it_ran_under(
        self, tracker_client: TrackerClient
    ) -> None:
        with aioresponses() as m:
            m.post(URL, exception=TimeoutError())

            with pytest.raises(TrackerAPITimeout) as exc_info:
                async with tracker_client._request(
                    "POST",
                    PATH,
                    auth=None,
                    timeout=123,
                    timeout_setting="TRACKER_ATTACHMENT_UPLOAD_TIMEOUT",
                ):
                    pass  # pragma: no cover - the request never gets this far

        error = exc_info.value
        assert error.timeout == 123
        assert "123s" in str(error)
        assert "TRACKER_ATTACHMENT_UPLOAD_TIMEOUT" in str(error)
        assert "TRACKER_API_TIMEOUT" not in str(error)

    async def test_a_timeout_names_the_request_and_the_knob(
        self, tracker_client: TrackerClient
    ) -> None:
        with aioresponses() as m:
            m.get(URL, exception=TimeoutError())

            with pytest.raises(TrackerAPITimeout) as exc_info:
                async with tracker_client._request("GET", PATH, auth=None):
                    pass  # pragma: no cover - the request never gets this far

        error = exc_info.value
        assert error.method == "GET"
        assert error.url == PATH
        assert error.timeout == tracker_client._timeout
        message = str(error)
        assert message, "a timeout must not reach the caller as an empty message"
        assert PATH in message
        assert "TRACKER_API_TIMEOUT" in message

    async def test_a_timeout_reading_the_body_is_translated_too(
        self, tracker_client: TrackerClient
    ) -> None:
        """The body is read inside the caller's `async with`.

        A response that starts arriving and then stalls raises from
        `response.read()`, which is the caller's block rather than the request
        itself; `@asynccontextmanager` throws that back in at the `yield`, where
        the same handler catches it.
        """
        with aioresponses() as m:
            m.get(URL, payload={"ok": True})

            with pytest.raises(TrackerAPITimeout) as exc_info:
                async with tracker_client._request("GET", PATH, auth=None):
                    raise TimeoutError()

        assert str(exc_info.value)
        assert exc_info.value.url == PATH


class TestRequestConnectionFailure:
    """A request that never gets an answer.

    aiohttp reports DNS, a refused connection or a dropped body as a
    `ClientError`, which is not a `ToolError`: untranslated, the model would
    see a bare `Error executing tool <name>` with no host and no reason.
    """

    @pytest.mark.parametrize(
        "cause",
        [
            aiohttp.ClientConnectionError("Cannot connect to host"),
            aiohttp.ClientPayloadError("Response payload is not completed"),
        ],
        ids=["connection", "payload"],
    )
    async def test_a_transport_failure_names_the_request_and_the_reason(
        self, tracker_client: TrackerClient, cause: aiohttp.ClientError
    ) -> None:
        with aioresponses() as m:
            m.get(URL, exception=cause)

            with pytest.raises(TrackerAPIConnectionError) as exc_info:
                async with tracker_client._request("GET", PATH, auth=None):
                    pass  # pragma: no cover - the request never gets this far

        error = exc_info.value
        assert error.method == "GET"
        assert error.url == PATH
        assert error.cause is cause
        assert PATH in str(error)
        assert str(cause) in str(error)

    async def test_an_aiohttp_timeout_is_still_a_timeout(
        self, tracker_client: TrackerClient
    ) -> None:
        """aiohttp's own timeouts subclass `ClientError` *and* `TimeoutError`;
        the time budget is the more useful thing to report."""
        with aioresponses() as m:
            m.get(URL, exception=aiohttp.ServerTimeoutError())

            with pytest.raises(TrackerAPITimeout):
                async with tracker_client._request("GET", PATH, auth=None):
                    pass  # pragma: no cover - the request never gets this far


class TestRequestStatusMapping:
    async def test_404_raises_the_given_error(
        self, tracker_client: TrackerClient
    ) -> None:
        with aioresponses() as m:
            m.get(URL, status=404, payload={"errorMessages": ["Не найдено."]})

            with pytest.raises(IssueNotFound) as exc_info:
                async with tracker_client._request(
                    "GET", PATH, auth=None, not_found=IssueNotFound("TEST-1")
                ):
                    pass  # pragma: no cover - the status is raised before this

        assert exc_info.value.issue_id == "TEST-1"

    async def test_404_without_a_mapping_carries_the_api_explanation(
        self, tracker_client: TrackerClient
    ) -> None:
        with aioresponses() as m:
            m.get(URL, status=404, payload={"errorMessages": ["Не найдено."]})

            with pytest.raises(TrackerAPIError) as exc_info:
                async with tracker_client._request("GET", PATH, auth=None):
                    pass  # pragma: no cover - the status is raised before this

        assert exc_info.value.status == 404
        assert "Не найдено." in str(exc_info.value)

    @pytest.mark.parametrize("status", CONFLICT_STATUSES)
    async def test_a_conflict_status_raises_the_given_error(
        self, tracker_client: TrackerClient, status: int
    ) -> None:
        with aioresponses() as m:
            m.patch(URL, status=status, payload={"errorMessages": ["Конфликт версий."]})

            with pytest.raises(IssueVersionConflict) as exc_info:
                async with tracker_client._request(
                    "PATCH",
                    PATH,
                    auth=None,
                    conflict=IssueVersionConflict("TEST-1", 3),
                ):
                    pass  # pragma: no cover - the status is raised before this

        assert "TEST-1" in str(exc_info.value)

    @pytest.mark.parametrize("status", CONFLICT_STATUSES)
    async def test_a_conflict_status_without_a_mapping_is_an_api_error(
        self, tracker_client: TrackerClient, status: int
    ) -> None:
        with aioresponses() as m:
            m.patch(URL, status=status, payload={"errorMessages": ["Конфликт версий."]})

            with pytest.raises(TrackerAPIError) as exc_info:
                async with tracker_client._request("PATCH", PATH, auth=None):
                    pass  # pragma: no cover - the status is raised before this

        assert exc_info.value.status == status

    @pytest.mark.parametrize("status", [400, 403, 422, 500])
    async def test_any_other_failure_is_an_api_error(
        self, tracker_client: TrackerClient, status: int
    ) -> None:
        with aioresponses() as m:
            m.get(URL, status=status, payload={"errorMessages": ["Нет доступа."]})

            with pytest.raises(TrackerAPIError) as exc_info:
                async with tracker_client._request(
                    "GET", PATH, auth=None, not_found=IssueNotFound("TEST-1")
                ):
                    pass  # pragma: no cover - the status is raised before this

        assert exc_info.value.status == status
        assert "Нет доступа." in str(exc_info.value)


class TestAllowStatuses:
    """`user_get` answers a 404 with `None`, so it asks for the status itself."""

    async def test_an_allowed_status_reaches_the_caller(
        self, tracker_client: TrackerClient
    ) -> None:
        with aioresponses() as m:
            m.get(URL, status=404, payload={"errorMessages": ["Не найдено."]})

            async with tracker_client._request(
                "GET",
                PATH,
                auth=None,
                not_found=IssueNotFound("TEST-1"),
                allow_statuses=(404,),
            ) as response:
                assert response.status == 404

    async def test_it_allows_only_the_status_it_names(
        self, tracker_client: TrackerClient
    ) -> None:
        with aioresponses() as m:
            m.get(URL, status=500, payload={"errorMessages": ["Ошибка."]})

            with pytest.raises(TrackerAPIError):
                async with tracker_client._request(
                    "GET", PATH, auth=None, allow_statuses=(404,)
                ):
                    pass  # pragma: no cover - the status is raised before this


class TestRead:
    async def test_returns_the_body(self, tracker_client: TrackerClient) -> None:
        with aioresponses() as m:
            m.get(URL, payload={"key": "TEST-1"})

            body = await tracker_client._read("GET", PATH, auth=None)

        assert body == b'{"key": "TEST-1"}'

    async def test_it_maps_a_status_like_request_does(
        self, tracker_client: TrackerClient
    ) -> None:
        with aioresponses() as m:
            m.delete(URL, status=404, payload={"errorMessages": ["Не найдено."]})

            with pytest.raises(IssueNotFound):
                await tracker_client._read(
                    "DELETE", PATH, auth=None, not_found=IssueNotFound("TEST-1")
                )

    async def test_it_translates_a_timeout_like_request_does(
        self, tracker_client: TrackerClient
    ) -> None:
        with aioresponses() as m:
            m.get(URL, exception=TimeoutError())

            with pytest.raises(TrackerAPITimeout):
                await tracker_client._read("GET", PATH, auth=None)
