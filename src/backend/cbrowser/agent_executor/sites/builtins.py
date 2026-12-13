"""Built-in site adapters (t0381 domestic content, t0382 ecommerce)."""

from __future__ import annotations

from .bilibili import BILIBILI_ADAPTER
from .douyin import DOUYIN_ADAPTER
from .jd import JD_ADAPTER
from .registry import SiteAdapter
from .taobao import TAOBAO_ADAPTER
from .xianyu import XIANYU_ADAPTER
from .zhihu import ZHIHU_ADAPTER

BUILTIN_ADAPTERS: tuple[SiteAdapter, ...] = (
    DOUYIN_ADAPTER,
    BILIBILI_ADAPTER,
    ZHIHU_ADAPTER,
    XIANYU_ADAPTER,
    TAOBAO_ADAPTER,
    JD_ADAPTER,
)

__all__ = ["BUILTIN_ADAPTERS"]
