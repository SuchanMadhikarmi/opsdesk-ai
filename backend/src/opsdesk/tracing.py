import re

from agents import Span, Trace, TracingProcessor, add_trace_processor

from .db import write_log

_TICKET_RE = re.compile(r"ticket[-_](\d+)")


def _ticket_from_name(name: str | None) -> int | None:
    if not name:
        return None
    m = _TICKET_RE.search(name)
    return int(m.group(1)) if m else None


def _span_label(span: Span) -> str:
    data = span.span_data
    label = getattr(data, "type", "span") if data else "span"
    for attr in ("name", "server"):
        value = getattr(data, attr, None) if data else None
        if value:
            label += f" {value}"
    if span.error:
        label += f" ERROR {span.error}"
    return label


class LogTracer(TracingProcessor):
    """Write agent trace/span lifecycle events into the local logs table."""

    def __init__(self) -> None:
        self._tickets: dict[str, int | None] = {}

    def _resolve(self, trace_or_span: Trace | Span) -> int | None:
        trace_id = trace_or_span.trace_id
        if isinstance(trace_or_span, Trace):
            ticket = _ticket_from_name(trace_or_span.name)
            self._tickets[trace_id] = ticket
            return ticket
        if trace_id not in self._tickets:
            self._tickets[trace_id] = _ticket_from_name(getattr(trace_or_span, "name", None))
        return self._tickets[trace_id]

    def on_trace_start(self, trace: Trace) -> None:
        ticket = self._resolve(trace)
        if ticket is not None:
            write_log(ticket, "trace", "trace_start", trace.name)

    def on_trace_end(self, trace: Trace) -> None:
        ticket = self._resolve(trace)
        if ticket is not None:
            write_log(ticket, "trace", "trace_end", trace.name)
        self._tickets.pop(trace.trace_id, None)

    def on_span_start(self, span: Span) -> None:
        ticket = self._resolve(span)
        if ticket is not None:
            write_log(ticket, "span", "span_start", _span_label(span))

    def on_span_end(self, span: Span) -> None:
        ticket = self._resolve(span)
        if ticket is not None:
            write_log(ticket, "span", "span_end", _span_label(span))

    def force_flush(self) -> None:
        pass

    def shutdown(self) -> None:
        pass


def install_log_tracer() -> LogTracer:
    tracer = LogTracer()
    add_trace_processor(tracer)
    return tracer
