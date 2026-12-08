"""Synthetic API payloads and builders for collector and transform tests.

Everything here is fictional (Contoso). Never put real tenant data, names or IDs
in this package. ``graph.py`` builds Microsoft Graph responses — paged, empty,
throttled, unavailable, partial ``$batch`` and delta — and a fake Graph
(``FakeGraph``) that serves them through ``httpx.MockTransport``.
"""
