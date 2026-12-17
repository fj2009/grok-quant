from __future__ import annotations

import copy
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "settings.yaml"


class DotDict(dict):
    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc

    def __setattr__(self, key, value):
        self[key] = _wrap(value)

    def dump(self) -> dict:
        return copy.deepcopy(dict(self))


def _wrap(value):
    if isinstance(value, dict):
        dd = DotDict()
        for k, v in value.items():
            dd[k] = _wrap(v)
        return dd
    if isinstance(value, list):
        return [_wrap(v) for v in value]
    return value


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: str | os.PathLike | None = None) -> DotDict:
    cfg_path = Path(path or os.environ.get("GQ_CONFIG") or DEFAULT_CONFIG)
    data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    cfg = _wrap(data)
    cfg["_path"] = str(cfg_path)
    cfg["_root"] = str(ROOT)
    return cfg


def data_dir(cfg) -> Path:
    path = Path(os.environ.get("GQ_DATA_DIR") or (ROOT / "data"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir(cfg) -> Path:
    path = Path(os.environ.get("GQ_LOG_DIR") or (ROOT / "logs"))
    path.mkdir(parents=True, exist_ok=True)
    return path
