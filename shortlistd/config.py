from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict

import yaml


def find_repo_root() -> Path:
    env_root = os.getenv("SHORTLISTD_ROOT")
    if env_root:
        return Path(env_root).resolve()
    return Path(__file__).resolve().parent.parent


def load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip("\"'")
        if key and key not in os.environ:
            os.environ[key] = val


@dataclass
class AppConfig:
    root: Path
    profile_dir: Path
    data_dir: Path
    output_dir: Path
    using_example_profile: bool
    master_resume: Dict[str, Any]
    targeting: Dict[str, Any]
    qa_bank: Dict[str, Any]
    sources: Dict[str, Any]


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def load_config(root: Path | None = None) -> AppConfig:
    repo_root = (root or find_repo_root()).resolve()
    load_dotenv(repo_root / ".env")

    profile_dir = repo_root / "profile"
    example_dir = repo_root / "profile.example"
    using_example = not (profile_dir / "master_resume.yaml").exists()
    active_dir = example_dir if using_example else profile_dir

    data_dir = repo_root / "data"
    output_dir = repo_root / "output"
    data_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    return AppConfig(
        root=repo_root,
        profile_dir=active_dir,
        data_dir=data_dir,
        output_dir=output_dir,
        using_example_profile=using_example,
        master_resume=_load_yaml(active_dir / "master_resume.yaml"),
        targeting=_load_yaml(active_dir / "targeting.yaml"),
        qa_bank=_load_yaml(active_dir / "qa_bank.yaml"),
        sources=_load_yaml(active_dir / "sources.yaml"),
    )
