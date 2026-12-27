"""按功能分组读取 TOML 配置。"""

import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parents[3] / "configs/settings.toml"


@dataclass(frozen=True)
class ProjectConfig:
    root: Path


@dataclass(frozen=True)
class IngestionConfig:
    papers_dir: Path
    registry_path: Path

    def __post_init__(self) -> None:
        target = self.registry_path
        if target.suffix not in {".json", ".cnf"} or target.is_symlink():
            raise ValueError("登记文件必须是非符号链接的 .json 或 .cnf 路径")
        if target.resolve().is_relative_to(self.papers_dir.resolve()):
            raise ValueError("登记文件必须位于外部文献库之外")


@dataclass(frozen=True)
class AppConfig:
    project: ProjectConfig
    ingestion: IngestionConfig


def load_config(path: Path = DEFAULT_CONFIG) -> AppConfig:
    path = path.resolve()
    with path.open("rb") as stream:
        data = tomllib.load(stream)

    def read_path(section: str, key: str, base: Path) -> Path:
        group = data.get(section)
        value = group.get(key) if isinstance(group, dict) else None
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{section}.{key} 必须为非空路径")
        return base / Path(value).expanduser()

    project = ProjectConfig(read_path("project", "root", path.parent).resolve())
    ingestion = IngestionConfig(
        papers_dir=read_path("ingestion", "papers_dir", project.root).resolve(),
        registry_path=read_path("ingestion", "registry_path", project.root),
    )
    return AppConfig(project, ingestion)
