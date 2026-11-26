import logging
from logging.handlers import RotatingFileHandler

from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from openciv3.runtime import services


@gdclass
class LogManager(Node):
    _handler: RotatingFileHandler

    def _ready(self) -> None:
        path = services().writable / "log.txt"
        self._handler = RotatingFileHandler(path, maxBytes=50 * 1024 * 1024,
                                           backupCount=1, encoding="utf-8")
        self._handler.setFormatter(logging.Formatter("[%(levelname)s] %(asctime)s %(name)s: %(message)s"))
        logging.getLogger().addHandler(self._handler)
        logging.getLogger().setLevel(logging.INFO)

    def _exit_tree(self) -> None:
        logging.getLogger().removeHandler(self._handler)
        self._handler.close()
