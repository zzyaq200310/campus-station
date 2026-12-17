"""Application logging; each server process owns its rotating log file."""
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path


def configure_logging(app):
    directory = Path(app.config["LOG_DIRECTORY"])
    directory.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    file_handler = RotatingFileHandler(
        directory / f"campus-{os.getpid()}.log", encoding="utf-8",
        maxBytes=app.config["LOG_MAX_BYTES"], backupCount=app.config["LOG_BACKUP_COUNT"])
    console = logging.StreamHandler()
    logger = app.logger
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    logger.propagate = False
    logger.setLevel(app.config["LOG_LEVEL"])
    for handler in (file_handler, console):
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    logger.info("Application logging initialized pid=%s", os.getpid())
