"""Shared neutral helpers used across cbrowser control plane, exporter, and CLI.

Modules here (`atomic_write`, `endpoints`, `error_response`) must stay
lightweight and avoid importing service runtime modules.
"""

from __future__ import annotations
