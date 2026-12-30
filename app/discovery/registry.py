"""Extensible source registry. Adapters are constructed per-client so tests
can inject a SafeHttpClient backed by httpx.MockTransport."""
from __future__ import annotations

from dataclasses import dataclass

from .cbse import CBSEAdapter
from .cisce import CISCEAdapter
from .gseb import GSEBAdapter
from .nta import NTAAdapter

ADAPTER_CLASSES = [CBSEAdapter, GSEBAdapter, CISCEAdapter, NTAAdapter]


def build_adapters(http_client, settings):
    return [cls(http_client, settings) for cls in ADAPTER_CLASSES]


def source_catalog():
    out = []
    for cls in ADAPTER_CLASSES:
        c = cls.config
        out.append({
            "name": c.name, "domain": c.domain, "website_url": c.website_url,
            "board": c.board, "supported_classes": c.supported_classes,
            "document_types": c.document_types, "enabled": c.enabled,
            "allowed_domains": c.allowed_domains,
            "min_delay_seconds": c.min_delay_seconds,
        })
    return out
