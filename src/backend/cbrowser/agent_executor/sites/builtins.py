"""Built-in site adapters (t0381 domestic content; later tasks extend)."""

from __future__ import annotations

from .bilibili import BILIBILI_ADAPTER
from .douyin import DOUYIN_ADAPTER
from .registry import SiteAdapter
from .zhihu import ZHIHU_ADAPTER

BUILTIN_ADAPTERS: tuple[SiteAdapter, ...] = (
    DOUYIN_ADAPTER,
    BILIBILI_ADAPTER,
    ZHIHU_ADAPTER,
)

__all__ = ["BUILTIN_ADAPTERS"]
