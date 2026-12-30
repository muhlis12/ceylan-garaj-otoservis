from django.conf import settings
from django.db.utils import OperationalError

from .models import NotificationLog
from .providers import get_sms_provider, get_whatsapp_provider
from typing import Optional



def _try_create_log(**kwargs):
    """Create NotificationLog if table exists; if not, return None."""
    try:
        return NotificationLog.objects.create(**kwargs)
    except OperationalError:
        return None


def _try_update_log(log: NotificationLog | None, **fields):
    if not log:
        return
    try:
        for k, v in fields.items():
            setattr(log, k, v)
        log.save(update_fields=list(fields.keys()))
    except OperationalError:
        # table missing; ignore
        return


def send_sms(branch_id: int, to_e164: str, message: str):
    """Send SMS and (if possible) store a NotificationLog."""
    log = _try_create_log(
        branch_id=branch_id,
        channel=NotificationLog.CHANNEL_SMS,
        to=to_e164,
        message=message,
        provider=getattr(settings, "NOTIFY_SMS_PROVIDER", "generic"),
    )

    res = get_sms_provider().send_text(to_e164, message)
    if res.ok:
        _try_update_log(log, status=NotificationLog.STATUS_SENT, provider_message_id=res.message_id, error="")
    else:
        _try_update_log(log, status=NotificationLog.STATUS_FAILED, error=res.error)

    return log


def send_whatsapp(branch_id: int, to: str = "", message: str = "", template_key: Optional[str] = None):
    provider = get_whatsapp_provider()
    log = _try_create_log(branch_id=branch_id, channel=NotificationLog.CHANNEL_WHATSAPP,
                          to=to, message=message, provider=getattr(settings, "NOTIFY_WHATSAPP_PROVIDER", "meta_cloud"))
    res = provider.send_text(to, message)
    if res.ok:
        _try_update_log(log, status=NotificationLog.STATUS_SENT, provider_message_id=res.message_id, error="")
    else:
        _try_update_log(log, status=NotificationLog.STATUS_FAILED, error=res.error)
    return log
