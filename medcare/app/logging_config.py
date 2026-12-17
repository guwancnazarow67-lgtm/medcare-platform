"""Logging: konsol + aylanuvchi fayl (instance/logs/medcare.log). Maxfiy kalitlar loglarga chiqmaydi."""
import logging
import os
from logging.handlers import RotatingFileHandler


class _SecretsFilter(logging.Filter):
    """Log yozuvida API kalit yoki SECRET_KEY uchrasa, ularni *** bilan almashtiradi."""

    def __init__(self, secrets_list):
        super().__init__()
        self._secrets = [s for s in secrets_list if s and len(s) >= 8]

    def filter(self, record):
        if self._secrets:
            msg = record.getMessage()
            for s in self._secrets:
                msg = msg.replace(s, "***")
            record.msg, record.args = msg, ()
        return True


def configure_logging(app):
    level = getattr(logging, str(app.config.get("LOG_LEVEL", "INFO")).upper(), logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    secrets_filter = _SecretsFilter([app.config.get("ANTHROPIC_API_KEY"), app.config.get("SECRET_KEY")])

    handlers = []
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    handlers.append(console)
    if app.config.get("LOG_TO_FILE"):
        try:
            os.makedirs(app.config["LOG_DIR"], exist_ok=True)
            fh = RotatingFileHandler(os.path.join(app.config["LOG_DIR"], "medcare.log"),
                                     maxBytes=1_000_000, backupCount=5, encoding="utf-8")
            fh.setFormatter(fmt)
            handlers.append(fh)
        except OSError:
            pass   # fayl yozib bo'lmasa, faqat konsolga yoziladi

    # Bizning barcha loggerlar "medcare.*" nomi ostida; Flask'ning o'z logger'i (app.logger) ham shu handlerlardan foydalanadi
    for logger in (logging.getLogger("medcare"), app.logger):
        for old in [h for h in logger.handlers if getattr(h, "_medcare", False)]:
            logger.removeHandler(old)          # testlarda create_app ko'p marta chaqirilganda handlerlar ko'paymasin
        logger.setLevel(level)
        for h in handlers:
            h._medcare = True
            h.addFilter(secrets_filter)
            logger.addHandler(h)
        logger.propagate = False
