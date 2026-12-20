"""Notifications: Pushbullet and IFTTT, called directly over HTTP

To add a service: add its setting to NOTIFICATION_KEYS in config.py and a
function here, and call it from send_notifications. Notification requests
always verify TLS certificates, whatever verify_ssl says for the media server.
"""

from exorcist.config import is_set
from exorcist.log import LOGGER

PUSHBULLET_URL = "https://api.pushbullet.com/v2/pushes"


def _send_ifttt(http, webhook, message):
    return http.request("post", webhook, json={"value1": message})


def _send_pushbullet(http, key, message):
    return http.request(
        "post",
        PUSHBULLET_URL,
        headers={"Access-Token": key},
        json={"type": "note", "title": "Plexorcist", "body": message},
    )


def send_notifications(http, config, message):
    """Send message to every configured service

    Returns:
        int: How many services failed
    """

    services = [
        (_send_ifttt, config.ifttt_webhook),
        (_send_pushbullet, config.pushbullet_key),
    ]
    failures = 0
    for send, setting in services:
        if not is_set(setting):
            continue
        if send(http, setting, message) is None:
            failures += 1
        else:
            LOGGER.info(config.message("notification"))
    return failures
