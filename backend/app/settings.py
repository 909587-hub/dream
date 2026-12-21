"""应用配置：加载 .env 与 config/models.json。

- .env 中的键会写入 os.environ（不覆盖已有值），与旧版 Node 实现的行为一致，
  这样任意 provider 的 apiKeyEnv（如 ARK_API_KEY）都能通过环境变量直接解析。
- 路径全部相对仓库根目录解析。
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


def load_env_file(path: Path) -> None:
    """把 .env 里的 KEY=VALUE 写入 os.environ（已有变量不覆盖）。"""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        eq = line.find("=")
        if eq < 0:
            continue
        key = line[:eq].strip()
        val = line[eq + 1 :].strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key and key not in os.environ:
            os.environ[key] = val


load_env_file(ROOT / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = "127.0.0.1"
    api_port: int = 8001
    config_path: Path = ROOT / "config" / "models.json"
    # 模型管理写入密钥的目标文件
    env_path: Path = ROOT / ".env"
    data_dir: Path = ROOT / "data"
    frontend_dist: Path = ROOT / "frontend" / "dist"
    log_level: str = "INFO"
    # 每个 IP 每分钟允许启动的步骤任务数；0 = 关闭限流
    rate_limit_per_minute: int = 60

    @property
    def database_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def database_url(self) -> str:
        return f"sqlite+aiosqlite:///{self.database_path}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
