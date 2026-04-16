import logging
import os
import sys
from logging.handlers import RotatingFileHandler


def setup_logging(logfile: str, max_bytes: int):
    os.makedirs(os.path.dirname(logfile), exist_ok=True)

    handler = RotatingFileHandler(
        logfile,
        mode="a",
        maxBytes=max_bytes // 2,
        backupCount=1,
        encoding="utf-8"
    )

    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[handler, logging.StreamHandler(sys.stdout)]
    )

    def handle_exception(exc_type, exc_value, exc_traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        logging.getLogger("EXCEPTION").error(
            "Uncaught exception",
            exc_info=(exc_type, exc_value, exc_traceback)
        )

    sys.excepthook = handle_exception
