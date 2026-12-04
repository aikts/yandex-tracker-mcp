import os
from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

_tracer = trace.get_tracer(__name__)


def configure_tracing() -> None:
    """Export traces over OTLP/HTTP when an endpoint has been configured."""
    if not (
        os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
        or os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    ):
        return
    if os.getenv("OTEL_SDK_DISABLED", "").lower() == "true" or not isinstance(
        trace.get_tracer_provider(), trace.ProxyTracerProvider
    ):
        return

    resource = Resource.create(
        {"service.name": os.getenv("OTEL_SERVICE_NAME", "yandex-tracker-mcp")}
    )
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)


@contextmanager
def tracker_request_span(method: str) -> Iterator[trace.Span]:
    # Tracker exceptions can include issue keys, filenames, URLs and response bodies.
    # Keep exception messages and request data out of the exported span.
    with _tracer.start_as_current_span(
        "Tracker API",
        kind=trace.SpanKind.CLIENT,
        attributes={"http.request.method": method},
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        try:
            yield span
        except Exception as exc:
            span.set_attribute("error.type", type(exc).__name__)
            span.set_status(trace.StatusCode.ERROR)
            raise
