"""Background enrichment: a Valkey worker runtime and the jobs registered on it.

See openspec/changes/add-background-enrichment. The runtime (`runtime.py`) is
generic; jobs register stream consumers and interval schedules in `worker.py`.
"""
