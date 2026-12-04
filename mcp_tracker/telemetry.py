import os

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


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
