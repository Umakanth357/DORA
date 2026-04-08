"""
fake_apm.py
============================================================
Simulates APM metrics for multiple services.
Pushes to Prometheus Pushgateway every SCRAPE_INTERVAL seconds.

V2: Replace this entire container with a real APM exporter
    (Datadog agent, New Relic agent, OpenTelemetry collector).
    Pushgateway URL stays the same. Prometheus config stays the same.
    Grafana dashboards stay the same.
============================================================
"""

import os
import time
import random
import math
from datetime import datetime
from prometheus_client import CollectorRegistry, Gauge, push_to_gateway

PUSHGATEWAY_URL   = os.environ.get("PUSHGATEWAY_URL", "http://pushgateway:9091")
INTERVAL          = int(os.environ.get("SCRAPE_INTERVAL_SECONDS", 30))
SERVICES          = os.environ.get(
    "SERVICES",
    "payment-service,auth-service,order-service,notification-service"
).split(",")


def simulate_error_rate(service: str, t: float) -> float:
    """
    Generates a realistic error rate with:
    - Base noise
    - Occasional incident spikes (simulates a bad deploy)
    - Different baseline per service
    """
    base = {"payment-service": 0.5, "auth-service": 0.3,
            "order-service": 0.8, "notification-service": 0.2}.get(service, 0.5)

    # Slow oscillation — normal business hours pattern
    wave = 0.2 * math.sin(t / 3600)

    # Random spike every ~2 hours — simulates incident
    spike = 8.0 if (int(t) % 7200 < 120) else 0.0

    # Small random noise
    noise = random.uniform(-0.1, 0.1)

    return max(0.0, base + wave + spike + noise)


def simulate_latency_p99(service: str, t: float) -> float:
    """P99 response latency in milliseconds"""
    base = {"payment-service": 250, "auth-service": 120,
            "order-service": 300, "notification-service": 80}.get(service, 200)
    spike = 2000 if (int(t) % 7200 < 120) else 0.0
    noise = random.uniform(-20, 20)
    return max(10.0, base + spike + noise)


def simulate_uptime(service: str, t: float) -> float:
    """1 = up, 0 = down. Goes down during incident windows."""
    return 0.0 if (int(t) % 7200 < 60) else 1.0


def push_metrics():
    registry = CollectorRegistry()

    error_rate_gauge = Gauge(
        "app_error_rate_percent",
        "Simulated application error rate (%)",
        ["service"],
        registry=registry
    )
    latency_gauge = Gauge(
        "app_latency_p99_ms",
        "Simulated P99 response latency (ms)",
        ["service"],
        registry=registry
    )
    uptime_gauge = Gauge(
        "app_uptime",
        "Service uptime (1=up, 0=down)",
        ["service"],
        registry=registry
    )
    deploy_count_gauge = Gauge(
        "app_deploy_count_total",
        "Cumulative deployment count",
        ["service"],
        registry=registry
    )

    t = time.time()
    for service in SERVICES:
        error_rate_gauge.labels(service=service).set(simulate_error_rate(service, t))
        latency_gauge.labels(service=service).set(simulate_latency_p99(service, t))
        uptime_gauge.labels(service=service).set(simulate_uptime(service, t))

    try:
        push_to_gateway(PUSHGATEWAY_URL, job="fake-apm", registry=registry)
        print(f"[{datetime.utcnow().isoformat()}] Pushed APM metrics for {len(SERVICES)} services")
    except Exception as e:
        print(f"[{datetime.utcnow().isoformat()}] Push failed: {e}")


if __name__ == "__main__":
    print(f"Starting Fake APM Exporter")
    print(f"  Pushgateway : {PUSHGATEWAY_URL}")
    print(f"  Services    : {SERVICES}")
    print(f"  Interval    : {INTERVAL}s")

    # Wait for pushgateway to be ready
    time.sleep(10)

    while True:
        push_metrics()
        time.sleep(INTERVAL)
