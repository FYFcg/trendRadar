"""数据清洗与格式标准化服务

对采集到的情报做统一处理：
1. 标题清洗：去除 HTML 标签、多余空白、特殊字符
2. 时间标准化：统一为 UTC ISO 8601 格式
3. 作者标准化：统一格式，缺失时填充来源名
4. 来源标准化：统一 platform_id / feed_id → source_id 映射
5. URL 标准化：去除跟踪参数，统一 scheme

所有清洗后的数据写入统一的 normalized_items 表，
供后续去重和报告生成使用。
"""
from __future__ import annotations

import logging
import re
import html as html_lib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional
from urllib.parse import urlparse, urlunparse, parse_qs, urlencode

logger = logging.getLogger(__name__)


# 需要从 URL 中移除的跟踪参数
TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "ref", "referrer", "source", "fsrc", "mc", "recruiter",
    "spm", "from", "is_from", "share_token",
}


@dataclass
class NormalizedItem:
    """标准化后的情报条目"""
    source_id: str              # 统一来源 ID（如 "hackernews", "arxiv-cs-ai"）
    source_type: str            # "platform" 或 "rss"
    source_name: str            # 来源显示名
    title: str                  # 清洗后的标题
    title_clean: str            # 进一步清洗的标题（用于去重比较，去除标点和大小写差异）
    url: str                    # 标准化后的 URL
    url_canonical: str          # 去除跟踪参数的规范 URL（用于去重）
    published_at: Optional[datetime]  # 标准化后的发布时间（UTC）
    author: str                 # 标准化后的作者
    summary: Optional[str]      # 清洗后的摘要
    rank: int = 0               # 排名（仅热榜）
    extra: Optional[dict] = None


def clean_title(raw: str) -> str:
    """清洗标题：去除 HTML 标签、多余空白、特殊字符"""
    if not raw:
        return ""

    # 解码 HTML 实体
    text = html_lib.unescape(raw)

    # 去除 HTML 标签
    text = re.sub(r'<[^>]+>', '', text)

    # 去除零宽字符
    text = re.sub(r'[\u200b\u200c\u200d\ufeff]', '', text)

    # 合并连续空白为单个空格
    text = re.sub(r'\s+', ' ', text)

    # 去除首尾空白
    text = text.strip()

    return text


def normalize_title_for_dedup(title: str) -> str:
    """生成用于去重比较的标准化标题。

    规则：
    1. 转小写
    2. 去除标点符号
    3. 去除多余空白
    """
    if not title:
        return ""

    text = title.lower()

    # 去除标点（保留中文、英文、数字、空格）
    text = re.sub(r'[^\w\s\u4e00-\u9fff]', '', text)

    # 合并空白
    text = re.sub(r'\s+', ' ', text).strip()

    return text


def normalize_url(raw_url: str) -> tuple[str, str]:
    """标准化 URL，返回 (normalized_url, canonical_url)。

    - normalized_url: 保留原始参数但统一 scheme
    - canonical_url: 去除跟踪参数，用于去重比较
    """
    if not raw_url:
        return "", ""

    try:
        parsed = urlparse(raw_url)
    except Exception:
        return raw_url, raw_url

    # 统一 scheme 为 https（http → https）
    scheme = parsed.scheme or "https"
    if scheme == "http":
        scheme = "https"

    # 统一 host 为小写
    host = (parsed.hostname or "").lower()

    # 去除端口（80/443 为默认端口）
    port = parsed.port
    if port in (80, 443, None):
        netloc = host
    else:
        netloc = f"{host}:{port}"

    # 路径标准化：去除末尾斜杠（根路径除外）
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    # 构建标准化 URL
    normalized = urlunparse((scheme, netloc, path, parsed.params, parsed.query, ""))

    # 构建规范 URL（去除跟踪参数）
    if parsed.query:
        params = parse_qs(parsed.query, keep_blank_values=True)
        # 过滤跟踪参数
        clean_params = {
            k: v for k, v in params.items()
            if k.lower() not in TRACKING_PARAMS
        }
        clean_query = urlencode(clean_params, doseq=True)
    else:
        clean_query = ""

    canonical = urlunparse((scheme, netloc, path, parsed.params, clean_query, ""))

    return normalized, canonical


def normalize_datetime(
    raw: Optional[str | datetime],
    default: Optional[datetime] = None,
) -> Optional[datetime]:
    """标准化时间为 UTC datetime。

    支持输入：
    - datetime 对象（直接转为 UTC）
    - ISO 8601 字符串
    - None（返回 default 或 None）
    """
    if raw is None:
        return default

    if isinstance(raw, datetime):
        if raw.tzinfo is None:
            # 无时区信息，假设为 UTC
            return raw.replace(tzinfo=timezone.utc)
        # 转为 UTC
        return raw.astimezone(timezone.utc)

    if isinstance(raw, str):
        raw = raw.strip()
        if not raw:
            return default

        # 尝试 ISO 8601
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except (ValueError, TypeError):
            pass

    return default


def normalize_author(raw: Optional[str], source_name: str = "") -> str:
    """标准化作者字段。

    规则：
    - 缺失时使用来源名
    - 清洗 HTML 标签和多余空白
    """
    if not raw or not raw.strip():
        return source_name

    author = clean_title(raw)  # 复用标题清洗逻辑

    # 如果清洗后为空，回退到来源名
    if not author:
        return source_name

    return author


def clean_summary(raw: Optional[str], max_length: int = 500) -> Optional[str]:
    """清洗摘要"""
    if not raw:
        return None

    text = html_lib.unescape(raw)
    text = re.sub(r'<[^>]+>', '', text)
    text = re.sub(r'\s+', ' ', text).strip()

    if not text:
        return None

    if len(text) > max_length:
        text = text[:max_length] + "..."

    return text


def normalize_platform_item(
    platform_id: str,
    platform_name: str,
    title: str,
    url: str,
    rank: int,
    fetched_at: datetime,
    extra: Optional[dict] = None,
) -> NormalizedItem:
    """标准化热榜平台条目"""
    cleaned_title = clean_title(title)
    title_clean = normalize_title_for_dedup(cleaned_title)
    normalized_url, canonical_url = normalize_url(url)
    published_at = normalize_datetime(fetched_at)
    author = normalize_author(None, platform_name)

    return NormalizedItem(
        source_id=platform_id,
        source_type="platform",
        source_name=platform_name,
        title=cleaned_title,
        title_clean=title_clean,
        url=normalized_url,
        url_canonical=canonical_url,
        published_at=published_at,
        author=author,
        summary=None,
        rank=rank,
        extra=extra,
    )


def normalize_rss_item(
    feed_id: str,
    feed_name: str,
    title: str,
    url: str,
    guid: str,
    published_at: Optional[datetime],
    author: Optional[str],
    summary: Optional[str],
    fetched_at: datetime,
) -> NormalizedItem:
    """标准化 RSS 条目"""
    cleaned_title = clean_title(title)
    title_clean = normalize_title_for_dedup(cleaned_title)
    normalized_url, canonical_url = normalize_url(url)
    norm_published = normalize_datetime(published_at, default=fetched_at)
    norm_author = normalize_author(author, feed_name)
    cleaned_summary = clean_summary(summary)

    return NormalizedItem(
        source_id=feed_id,
        source_type="rss",
        source_name=feed_name,
        title=cleaned_title,
        title_clean=title_clean,
        url=normalized_url,
        url_canonical=canonical_url,
        published_at=norm_published,
        author=norm_author,
        summary=cleaned_summary,
        rank=0,
        extra={"guid": guid},
    )