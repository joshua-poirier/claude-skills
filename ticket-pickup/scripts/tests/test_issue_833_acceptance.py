from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pickup_runner
import pytest


def test_ac2_sweep_stays_best_effort_when_note_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_note(*_a: Any, **_k: Any) -> None:
        raise OSError("note unavailable")

    def failing_shelve(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("shelve failed")

    monkeypatch.setattr(pickup_runner, "_note", failing_note)
    monkeypatch.setattr(pickup_runner, "_shelve_scratch", failing_shelve)
    ctx: Any = SimpleNamespace(cwd=tmp_path, run_dir=tmp_path / "run")

    pickup_runner._sweep_scratch(ctx, "acceptance", [])  # pyright: ignore[reportPrivateUsage]
