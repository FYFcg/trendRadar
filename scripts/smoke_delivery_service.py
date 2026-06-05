"""M4 端到端 smoke：启动 dummy SMTP，触发流水线，验证 delivery_logs 落库。

运行：
    DYLD_LIBRARY_PATH=/opt/homebrew/opt/expat/lib \
        .venv/bin/python scripts/smoke_delivery_service.py
"""
from __future__ import annotations

import asyncio
import logging
import sys
from email import message_from_bytes

from aiosmtpd.controller import Controller

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("smoke_delivery")


class _CapturingHandler:
    """收到 SMTP 数据时直接 ack 并存到列表里。"""

    def __init__(self) -> None:
        self.messages: list[dict] = []

    async def handle_DATA(self, server, session, envelope) -> str:  # noqa: N802
        msg = message_from_bytes(envelope.content)
        self.messages.append({
            "from": envelope.mail_from,
            "to": list(envelope.rcpt_tos),
            "subject": msg["Subject"],
            "size": len(envelope.content),
        })
        log.info("📨 captured: from=%s to=%s subject=%r size=%d",
                 envelope.mail_from, envelope.rcpt_tos, msg["Subject"], len(envelope.content))
        return "250 OK"


async def _run() -> int:
    # 1. 启动本地 SMTP
    handler = _CapturingHandler()
    controller = Controller(handler, hostname="127.0.0.1", port=1025)
    controller.start()
    log.info("dummy SMTP started @ 127.0.0.1:1025")

    try:
        # 2. 准备依赖（settings 已通过 .env 默认指向 localhost:1025）
        from app.core.config import settings
        settings.SMTP_HOST = "127.0.0.1"
        settings.SMTP_PORT = 1025
        settings.SMTP_USE_TLS = False
        settings.SMTP_USER = ""
        settings.SMTP_PASSWORD = ""
        settings.SMTP_FROM = "trendradar@local.dev"

        from sqlalchemy import select, update

        from app.db.session import get_session_factory
        from app.models.user_preference import UserPreference
        from app.models.user_report import UserReport
        from app.models.delivery_log import DeliveryLog
        from app.services.delivery_service import deliver_report

        session_factory = get_session_factory()

        # 3. 取最新一份 user_report
        async with session_factory() as db:
            r = (await db.execute(
                select(UserReport).order_by(UserReport.id.desc()).limit(1)
            )).scalars().first()
            if r is None:
                log.error("没有可用的 UserReport，请先跑过 M3 流水线")
                return 1
            log.info("using report id=%s user_id=%s items=%d", r.id, r.user_id, r.item_count)

            # 临时改写偏好为 mock 收件人
            await db.execute(
                update(UserPreference)
                .where(UserPreference.user_id == r.user_id)
                .values(delivery_emails=["dev1@trendradar.local", "dev2@trendradar.local"])
            )
            await db.commit()

        # 4. 触发推送
        async with session_factory() as db:
            r = (await db.execute(
                select(UserReport).where(UserReport.id == r.id)
            )).scalars().first()
            summary = await deliver_report(db, report=r)
            log.info("deliver result: attempted=%d ok=%d fail=%d skipped=%d log_ids=%s",
                     summary.attempted, summary.succeeded, summary.failed,
                     summary.skipped, summary.log_ids)

        # 5. 校验落库
        async with session_factory() as db:
            logs = (await db.execute(
                select(DeliveryLog)
                .where(DeliveryLog.id.in_(summary.log_ids))
                .order_by(DeliveryLog.id)
            )).scalars().all()
            for dl in logs:
                log.info("DB log: id=%s target=%s status=%s err=%s",
                         dl.id, dl.target, dl.status, dl.error)

        # 6. 校验本地 SMTP 收到数量
        log.info("captured at SMTP: %d messages", len(handler.messages))

        # 断言
        assert summary.attempted == 2, f"expected 2 attempts, got {summary.attempted}"
        assert summary.succeeded == 2, f"expected 2 success, got {summary.succeeded}"
        assert len(handler.messages) == 2, f"smtp captured {len(handler.messages)}"
        log.info("✅ smoke 通过")
        return 0
    finally:
        controller.stop()


if __name__ == "__main__":
    sys.exit(asyncio.run(_run()))