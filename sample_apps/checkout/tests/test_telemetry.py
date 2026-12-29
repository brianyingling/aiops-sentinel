from opentelemetry.trace import SpanKind, StatusCode

IDENTITY_KEYS = ("service.name", "service.version", "deployment.environment")


def identity(resource) -> dict:
    return {key: resource.attributes.get(key) for key in IDENTITY_KEYS}


def expected_identity(service) -> dict:
    return {
        "service.name": service.settings.service_name,
        "service.version": "0.1.0",
        "deployment.environment": "staging",
    }


def server_span(service):
    (span,) = [s for s in service.spans.get_finished_spans() if s.kind is SpanKind.SERVER]
    return span


def test_checkout_succeeds(stack):
    response = stack.client.post("/checkout", json={"sku": "sku-1", "quantity": 2})
    assert response.status_code == 200
    assert response.json()["status"] == "confirmed"


def test_one_trace_spans_both_services(stack):
    stack.client.post("/checkout", json={})

    checkout_server = server_span(stack.checkout)
    (checkout_client,) = [s for s in stack.checkout.spans.get_finished_spans() if s.kind is SpanKind.CLIENT]
    inventory_server = server_span(stack.inventory)

    assert checkout_server.name == "POST /checkout"
    assert inventory_server.name == "POST /reserve"
    trace_id = checkout_server.context.trace_id
    assert checkout_client.context.trace_id == trace_id
    assert inventory_server.context.trace_id == trace_id
    # inventory's server span is a child of checkout's outgoing call: the context crossed HTTP.
    assert checkout_client.parent.span_id == checkout_server.context.span_id
    assert inventory_server.parent.span_id == checkout_client.context.span_id


def test_every_signal_carries_the_service_identity(stack):
    stack.client.post("/checkout", json={})

    for service in (stack.checkout, stack.inventory):
        expected = expected_identity(service)
        spans = service.spans.get_finished_spans()
        assert spans and all(identity(s.resource) == expected for s in spans)

        metrics = service.metrics.get_metrics_data()
        assert metrics.resource_metrics
        assert all(identity(rm.resource) == expected for rm in metrics.resource_metrics)

        logs = service.logs.get_finished_logs()
        assert logs and all(identity(record.resource) == expected for record in logs)

        lines = service.json_lines()
        assert lines and all({k: line[k] for k in IDENTITY_KEYS} == expected for line in lines)


def test_http_request_metrics(stack):
    stack.client.post("/checkout", json={})

    for service, route in ((stack.checkout, "/checkout"), (stack.inventory, "/reserve")):
        (point,) = service.metric_points("http.server.request.duration")
        assert point.count == 1
        assert point.attributes["http.route"] == route
        assert point.attributes["http.response.status_code"] == 200

    (client_point,) = stack.checkout.metric_points("http.client.request.duration")
    assert client_point.count == 1


def test_process_cpu_and_memory_metrics(stack):
    for service in (stack.checkout, stack.inventory):
        data = service.metrics.get_metrics_data()
        process_metrics = {
            metric.name: (rm.resource, metric)
            for rm in data.resource_metrics
            for sm in rm.scope_metrics
            for metric in sm.metrics
            if metric.name.startswith("process.")
        }
        assert set(process_metrics) == {"process.cpu.time", "process.memory.usage", "process.memory.virtual"}
        # Each service reports through its own provider, so the series carry its identity.
        assert all(identity(resource) == expected_identity(service) for resource, _ in process_metrics.values())

        cpu = service.metric_points("process.cpu.time")
        assert {p.attributes["cpu.mode"] for p in cpu} == {"user", "system"}
        assert all(p.value >= 0 for p in cpu)
        (rss,) = service.metric_points("process.memory.usage")
        assert rss.value > 0


def test_checkout_counter_by_outcome(stack):
    stack.client.post("/checkout", json={})
    stack.client.post("/checkout", json={})
    stack.client.post("/chaos", json={"error_rate": 1})
    stack.client.post("/checkout", json={})

    counts = {
        p.attributes["outcome"] + "/" + p.attributes["reason"]: p.value
        for p in stack.checkout.metric_points("checkout.orders")
    }
    assert counts == {"confirmed/none": 2, "failed/injected": 1}


def test_logs_carry_the_trace_context(stack):
    stack.client.post("/checkout", json={})
    checkout_trace = format(server_span(stack.checkout).context.trace_id, "032x")

    for service, message in ((stack.checkout, "checkout confirmed"), (stack.inventory, "stock reserved")):
        span = server_span(service)
        (line,) = [line for line in service.json_lines() if line["message"] == message]
        assert line["trace_id"] == checkout_trace
        assert line["span_id"] == format(span.context.span_id, "016x")
        assert line["level"] == "INFO" and line["sku"] == "sku-123"

        (record,) = [r.log_record for r in service.logs.get_finished_logs() if r.log_record.body == message]
        assert record.trace_id == span.context.trace_id
        assert record.span_id == span.context.span_id


def test_logs_outside_a_request_have_no_trace_context(stack):
    (started,) = [line for line in stack.checkout.json_lines() if line["message"] == "service started"]
    assert "trace_id" not in started and started["role"] == "checkout"


def test_health_and_chaos_routes_are_not_traced(stack):
    assert stack.client.get("/healthz").json() == {"status": "ok", "service": "checkout-api"}
    stack.client.get("/chaos")
    assert stack.checkout.spans.get_finished_spans() == ()
    assert stack.checkout.metric_points("http.server.request.duration") == []


def test_server_span_is_an_error_on_5xx(stack):
    stack.client.post("/chaos", json={"error_rate": 1})
    assert stack.client.post("/checkout", json={}).status_code == 500
    span = server_span(stack.checkout)
    assert span.status.status_code is StatusCode.ERROR
    assert span.attributes["app.error.code"] == "injected_failure"
