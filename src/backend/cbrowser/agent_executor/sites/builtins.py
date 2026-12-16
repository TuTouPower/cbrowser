"""Built-in site adapters (t0381 content, t0382 ecommerce, t0383 overseas)."""

from __future__ import annotations

from .bilibili import BILIBILI_ADAPTER
from .claude import CLAUDE_ADAPTER
from .douyin import DOUYIN_ADAPTER
from .flower import FLOWER_ADAPTER
from .flow import FLOW_ADAPTER
from .gemini import GEMINI_ADAPTER
from .jd import JD_ADAPTER
from .linux_do import LINUX_DO_ADAPTER
from .reddit import REDDIT_ADAPTER
from .registry import SiteAdapter
from .taobao import TAOBAO_ADAPTER
from .twitter import TWITTER_ADAPTER
from .vcc import VCC_ADAPTER
from .v2ex import V2EX_ADAPTER
from .xianyu import XIANYU_ADAPTER
from .youtube import YOUTUBE_ADAPTER
from .zhihu import ZHIHU_ADAPTER

BUILTIN_ADAPTERS: tuple[SiteAdapter, ...] = (
    DOUYIN_ADAPTER,
    BILIBILI_ADAPTER,
    ZHIHU_ADAPTER,
    XIANYU_ADAPTER,
    TAOBAO_ADAPTER,
    JD_ADAPTER,
    TWITTER_ADAPTER,
    YOUTUBE_ADAPTER,
    VCC_ADAPTER,
    FLOWER_ADAPTER,
    FLOW_ADAPTER,
    GEMINI_ADAPTER,
    CLAUDE_ADAPTER,
    LINUX_DO_ADAPTER,
    V2EX_ADAPTER,
    REDDIT_ADAPTER,
)

__all__ = ["BUILTIN_ADAPTERS"]
