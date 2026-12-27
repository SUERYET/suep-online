from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent


class Settings(BaseSettings):
    """Application settings loaded from defaults or environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="SUEP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "SUEP Online"
    version: str = "0.1.0"
    phase: str = "Phase 4"

    # Dedicated loopback ports to stay isolated from FlClash / system proxies.
    host: str = "127.0.0.1"
    port: int = 18000
    vpn_socks_port: int = 18080
    vpn_server: str = "https://vpn.shiep.edu.cn"

    http_probe_timeout: float = 2.5
    default_jw_base_url: str = "https://jw.shiep.edu.cn"
    default_ids_login_url: str = "https://ids.shiep.edu.cn/authserver/login"

    cors_origins: list[str] = [
        "http://127.0.0.1:15173",
        "http://localhost:15173",
    ]

    @property
    def vpn_binary_path(self) -> Path:
        return BACKEND_ROOT / "bin" / "SHIEP-Pipeline.exe"

    @property
    def frontend_dist_path(self) -> Path:
        return REPO_ROOT / "frontend" / "dist"

    @property
    def data_dir(self) -> Path:
        return REPO_ROOT / "data"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "suep_online.db"


settings = Settings()
