"""Deterministic detection (roadmap Step 5).

Rules are pure functions over time series: given the query results and the evaluation time, they
return findings. Nothing here does I/O, reads the clock or calls a model, so the same code runs
live (the detection worker, which fetches the series from Prometheus) and against recorded
fixtures (the labeled test set). Plan: docs/architecture/step-5-deterministic-detection.md.
"""
