from __future__ import annotations

import os
from dataclasses import dataclass

_DIR_PATH = os.path.dirname(os.path.abspath(__file__))


@dataclass
class Workflow:
    filename: str

    def lp_wf(self) -> str:
        return os.path.join(_DIR_PATH, self.filename)
