"""邮件推送服务（M4）

- 渲染：Jinja2 加载 templates/email/digest.html.j2
- 发送：aiosmtplib（支持 STARTTLS / 直连）
- 落库：每个收件人一条 delivery_logs 记录
- 失败策略：单收件人失败不影响其他；记录 error 字段；不抛异常
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

import aiosmtplib
from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.delivery_log import DeliveryLog
from app.models.user_preference import UserPreference
from app.models.user_report import UserReport

logger = logging.getLogger(__name__)


# --------- Jinja2 环境（单例）---------

_TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates" / "email"

_jinja_env = Environment(
    loader=FileSystemLoader(str(_TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "j2"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _valid_email(addr: str) -> bool:
    return bool(addr and _EMAIL_RE.match(addr.strip()))


# --------- 渲染 ---------

def render_digest_html(*, report: UserReport) -> str:
    """根据 UserReport 渲染邮件正文。

    优先使用 report.html_content（report_service 已生成的自包含页），
    否则回退渲染轻量 digest 模板。前者作为附件/链接更合适，后者作为
    正文更紧凑（支持邮件客户端的兼容性）。

    M4 默认行为：邮件正文 = digest.html.j2，便于邮件客户端兼容；
    完整 HTML 由报告页面继续提供（不内嵌附件，减小邮件体积）。
    """
    summary = report.summary or {}
    groups = summary.get("groups") or []
    rss_data = summary.get("rss") or {}
    rss_groups = rss_data.get("groups") or []
    template = _jinja_env.get_template("digest.html.j2")
    return template.render(
        title=report.title or f"TrendRadar 报告 #{report.id}",
        report_id=report.id,
        mode=report.mode,
        item_count=report.item_count,
        generated_at_human=(
            report.generated_at.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
            if report.generated_at else "-"
        ),
        groups=groups,
        rss_groups=rss_groups,
    )


# --------- 发送 ---------

@dataclass
class _SendOutcome:
    target: str
    ok: bool
    error: Optional[str] = None


async def _send_one(
    *, to: str, subject: str, html_body: str, sender: str,
) -> _SendOutcome:
    """单收件人发送，捕获所有异常。"""
    if not _valid_email(to):
        return _SendOutcome(target=to, ok=False, error="invalid_email")

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content("您的邮件客户端不支持 HTML，请打开 TrendRadar 查看完整报告。")
    msg.add_alternative(html_body, subtype="html")

    try:
        await aiosmtplib.send(
            msg,
            hostname=settings.SMTP_HOST,
            port=settings.SMTP_PORT,
            username=settings.SMTP_USER or None,
            password=settings.SMTP_PASSWORD or None,
            start_tls=settings.SMTP_USE_TLS,
            timeout=20,
        )
        return _SendOutcome(target=to, ok=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("smtp send failed to=%s err=%s", to, exc)
        return _SendOutcome(target=to, ok=False, error=str(exc)[:500])


# --------- 主入口：流水线集成 ---------

@dataclass
class DeliverySummary:
    report_id: int
    attempted: int
    succeeded: int
    failed: int
    skipped: int
    log_ids: List[int]
    detail: Optional[str] = None


async def _resolve_recipients(
    db: AsyncSession, *, user_id: int, override: Optional[Sequence[str]],
) -> List[str]:
    """优先用 override，否则读 user_preferences.delivery_emails。"""
    if override is not None:
        return [a.strip() for a in override if a and a.strip()]
    pref = (await db.execute(
        select(UserPreference).where(UserPreference.user_id == user_id)
    )).scalars().first()
    if pref is None:
        return []
    return [a.strip() for a in (pref.delivery_emails or []) if a and a.strip()]


def _build_subject(report: UserReport) -> str:
    base = report.title or f"TrendRadar 报告 #{report.id}"
    if report.item_count:
        return f"[TrendRadar] {base} · 命中 {report.item_count}"
    return f"[TrendRadar] {base}"


async def deliver_report(
    db: AsyncSession,
    *,
    report: UserReport,
    recipients: Optional[Sequence[str]] = None,
) -> DeliverySummary:
    """对一个 UserReport 执行邮件推送，返回汇总。

    - recipients 为 None 时从 user_preferences 读取
    - 空收件人时返回 attempted=0、skipped=1，且记一条 status=skipped 日志
    - 不抛异常（邮件错误不能阻断流水线）
    """
    targets = await _resolve_recipients(
        db, user_id=report.user_id, override=recipients,
    )

    if not targets:
        log = DeliveryLog(
            user_id=report.user_id,
            report_id=report.id,
            channel="email",
            target="",
            status="skipped",
            error="no_recipients",
        )
        db.add(log)
        await db.commit()
        await db.refresh(log)
        return DeliverySummary(
            report_id=report.id,
            attempted=0,
            succeeded=0,
            failed=0,
            skipped=1,
            log_ids=[log.id],
            detail="no_recipients",
        )

    subject = _build_subject(report)
    html_body = render_digest_html(report=report)
    sender = settings.SMTP_FROM

    log_ids: List[int] = []
    succeeded = 0
    failed = 0
    for to in targets:
        outcome = await _send_one(
           to=to, subject=subject, html_body=html_body, sender=sender,
        )
        log = DeliveryLog(
            user_id=report.user_id,
            report_id=report.id,
            channel="email",
            target=to,
            status="success" if outcome.ok else "failed",
            error=outcome.error,
        )
        db.add(log)
        await db.flush()
        log_ids.append(log.id)
        if outcome.ok:
            succeeded += 1
        else:
            failed += 1

    await db.commit()

    logger.info(
        "deliver_report user_id=%s report_id=%s ok=%d fail=%d",
        report.user_id, report.id, succeeded, failed,
    )
    return DeliverySummary(
        report_id=report.id,
        attempted=len(targets),
        succeeded=succeeded,
        failed=failed,
        skipped=0,
        log_ids=log_ids,
    )


# --------- 工具：判断窗口 ---------

def is_within_delivery_window(
    *, now: Optional[datetime] = None, start: str = "00:00", end: str = "23:59",
) -> bool:
    """检查当前时刻是否在 [start, end] 窗口内（HH:MM）。

    - 同侧（start <= end）：常规区间
    - 跨夜（start > end）：例如 22:00→06:00
    """
    n = (now or datetime.now(timezone.utc).astimezone()).strftime("%H:%M")
    s, e = (start or "00:00"), (end or "23:59")
    if s <= e:
        return s <= n <= e
    return n >= s or n <= e