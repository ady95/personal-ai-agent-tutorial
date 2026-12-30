"""모델 고르기: 일마다 정해 둔 모델을 쓰고, 안 되면 위의 모델로 넘긴다."""

import json
from pathlib import Path

from agent.cost import NAMES
from agent.store import ROOT

MODELS = ROOT.parent / "models.json"


class Router:
    def __init__(self, base: str, jobs: dict[str, str] | None = None, up: dict[str, str] | None = None):
        self.base, self.jobs, self.up = base, jobs or {}, up or {}
        self.missing: set[str] = set()  # 이 서버에 없는 모델

    @classmethod
    def load(cls, base: str, path: Path = MODELS) -> "Router":
        """파일이 없으면 모든 일에 기본 모델을 쓴다."""
        rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        return cls(base, rows.get("일"), rows.get("위로"))

    def chain(self, job: str) -> list[str]:
        """이 일에 차례로 써 볼 모델. 표에 없는 일은 기본 모델부터 쓰고, 기본 모델은 언제나 들어 있다."""
        models, model = [], self.jobs.get(NAMES.get(job, job), self.base)
        while model and model not in models:
            models.append(model)
            model = self.up.get(model)
        models += [self.base] if self.base not in models else []
        return [model for model in models if model not in self.missing] or [self.base]
