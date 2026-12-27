from typing import Any

import aiohttp

from app.core.http_client import create_aiohttp_session


def build_webhook_payload(webhook_url: str, title: str, content: str) -> dict[str, Any]:
    """Build payload adapted to Feishu, DingTalk, ServerChan, or generic webhooks."""
    lower = webhook_url.lower()
    if "feishu.cn" in lower or "larksuite.com" in lower:
        return {
            "msg_type": "text",
            "content": {"text": f"{title}\n{content}"},
        }
    if "dingtalk.com" in lower:
        return {
            "msgtype": "text",
            "text": {"content": f"{title}\n{content}"},
        }
    if "ftqq.com" in lower or "pushdeer" in lower:
        return {
            "title": title,
            "desp": content,
        }
    return {
        "title": title,
        "message": content,
        "source": "SUEP Online",
    }


async def send_webhook_notification(
    webhook_url: str,
    title: str,
    content: str,
    timeout_sec: float = 5.0,
) -> tuple[bool, str]:
    """Send a notification webhook without ever crashing the caller."""
    url = webhook_url.strip()
    if not url:
        return False, "未配置 Webhook 地址"
    if not url.startswith(("http://", "https://")):
        return False, "Webhook 地址必须以 http:// 或 https:// 开头"

    payload = build_webhook_payload(url, title, content)
    try:
        async with (
            create_aiohttp_session(proxy_url=None, timeout_sec=timeout_sec) as session,
            session.post(url, json=payload, allow_redirects=True) as resp,
        ):
            if 200 <= resp.status < 300:
                return True, f"通知发送成功（HTTP {resp.status}）"
            text = (await resp.text(errors="replace")).strip()[:160]
            return False, f"通知返回异常 HTTP {resp.status}: {text or '无正文'}"
    except (TimeoutError, aiohttp.ClientError, OSError) as exc:
        return False, f"通知发送失败：{exc}"
