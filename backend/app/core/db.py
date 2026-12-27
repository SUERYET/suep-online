from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlmodel import Field, Session, SQLModel, create_engine, select

from app.core.config import settings


class AppSetting(SQLModel, table=True):
    """Non-sensitive key-value application preferences stored in SQLite."""

    __tablename__ = "app_settings"

    key: str = Field(primary_key=True)
    value: str = ""
    updated_at: str = ""


DEFAULT_APP_SETTINGS: dict[str, str] = {
    "webhook_url": "",
    "webhook_enabled": "false",
    "default_interval_ms": "1200",
    "default_jitter_ms": "300",
}


class EndpointProfile(SQLModel, table=True):
    """Configurable campus network / EAMS endpoint profile."""

    __tablename__ = "endpoint_profiles"

    id: int | None = Field(default=None, primary_key=True)
    key: str = Field(index=True, unique=True)
    name: str
    jw_base_url: str
    ids_login_url: str = ""
    default_profile_id: str = ""
    use_vpn: bool = True
    is_mock: bool = False
    is_active: bool = False
    is_builtin: bool = False


BUILTIN_PROFILES: tuple[dict[str, Any], ...] = (
    {
        "key": "campus_default",
        "name": "校园网 / 内置 VPN（默认）",
        "jw_base_url": settings.default_jw_base_url,
        "ids_login_url": settings.default_ids_login_url,
        "default_profile_id": "",
        "use_vpn": True,
        "is_mock": False,
        "is_active": True,
        "is_builtin": True,
    },
    {
        "key": "public_selection",
        "name": "选课期公网直连通道",
        "jw_base_url": settings.default_jw_base_url,
        "ids_login_url": settings.default_ids_login_url,
        "default_profile_id": "",
        "use_vpn": False,
        "is_mock": False,
        "is_active": False,
        "is_builtin": True,
    },
    {
        "key": "local_mock",
        "name": "本地 Mock 教务通道（Phase 2）",
        "jw_base_url": f"http://{settings.host}:{settings.port}/api/mock/eams",
        "ids_login_url": "",
        "default_profile_id": "202601",
        "use_vpn": False,
        "is_mock": True,
        "is_active": False,
        "is_builtin": True,
    },
)


def create_db_engine(db_path: Path | None = None) -> Engine:
    target = db_path or settings.db_path
    target.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(
        f"sqlite:///{target}",
        echo=False,
        connect_args={"check_same_thread": False},
    )


def init_db(db_path: Path | None = None, engine: Engine | None = None) -> Engine:
    """Create database tables and idempotently seed built-in endpoint profiles."""
    # Ensure module models are registered with SQLModel.metadata before create_all.
    import app.modules.course_selector.models  # noqa: F401

    target_engine = engine or create_db_engine(db_path)
    SQLModel.metadata.create_all(target_engine)

    # Idempotent migration for existing SQLite databases created before group_name.
    with target_engine.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(wishlist_items)")).fetchall()}
        if "group_name" not in cols:
            conn.execute(
                text("ALTER TABLE wishlist_items ADD COLUMN group_name TEXT NOT NULL DEFAULT ''")
            )

    with Session(target_engine) as session:
        existing_keys = set(session.exec(select(EndpointProfile.key)).all())
        for spec in BUILTIN_PROFILES:
            if spec["key"] not in existing_keys:
                session.add(EndpointProfile(**spec))
        session.commit()

        # Backfill default_profile_id for existing local_mock records created in Phase 1.
        mock_profile = session.exec(
            select(EndpointProfile).where(EndpointProfile.key == "local_mock")
        ).first()
        if mock_profile is not None and not mock_profile.default_profile_id:
            mock_profile.default_profile_id = "202601"
            session.add(mock_profile)
            session.commit()

        # Ensure at least one profile is active.
        active = session.exec(
            select(EndpointProfile).where(EndpointProfile.is_active == True)
        ).first()
        if active is None:
            fallback = session.exec(
                select(EndpointProfile).where(EndpointProfile.key == "campus_default")
            ).first()
            if fallback is not None:
                fallback.is_active = True
                session.add(fallback)
                session.commit()

    return target_engine


def list_profiles(engine: Engine) -> list[EndpointProfile]:
    with Session(engine) as session:
        return list(
            session.exec(select(EndpointProfile).order_by(EndpointProfile.id)).all()
        )


def get_profile(engine: Engine, profile_id: int) -> EndpointProfile | None:
    with Session(engine) as session:
        return session.get(EndpointProfile, profile_id)


def get_active_profile(engine: Engine) -> EndpointProfile:
    with Session(engine) as session:
        active = session.exec(
            select(EndpointProfile).where(EndpointProfile.is_active == True)
        ).first()
        if active is not None:
            return active
        first = session.exec(select(EndpointProfile).order_by(EndpointProfile.id)).first()
        if first is None:
            raise LookupError("No endpoint profiles found in database")
        first.is_active = True
        session.add(first)
        session.commit()
        session.refresh(first)
        return first


def activate_profile(engine: Engine, profile_id: int) -> EndpointProfile:
    with Session(engine) as session:
        target = session.get(EndpointProfile, profile_id)
        if target is None:
            raise LookupError(f"Profile {profile_id} not found")

        all_profiles = session.exec(select(EndpointProfile)).all()
        for profile in all_profiles:
            profile.is_active = profile.id == profile_id
            session.add(profile)

        session.commit()
        session.refresh(target)
        return target


def create_profile(engine: Engine, payload: dict[str, Any]) -> EndpointProfile:
    key = str(payload.get("key") or "").strip()
    name = str(payload.get("name") or "").strip()
    jw_base_url = str(payload.get("jw_base_url") or "").strip().rstrip("/")
    if not key or not name or not jw_base_url:
        raise ValueError("key, name, and jw_base_url are required")

    with Session(engine) as session:
        dup = session.exec(
            select(EndpointProfile).where(EndpointProfile.key == key)
        ).first()
        if dup is not None:
            raise ValueError(f"Profile key '{key}' already exists")

        profile = EndpointProfile(
            key=key,
            name=name,
            jw_base_url=jw_base_url,
            ids_login_url=str(payload.get("ids_login_url") or "").strip(),
            default_profile_id=str(payload.get("default_profile_id") or "").strip(),
            use_vpn=bool(payload.get("use_vpn", True)),
            is_mock=bool(payload.get("is_mock", False)),
            is_active=False,
            is_builtin=False,
        )
        session.add(profile)
        session.commit()
        session.refresh(profile)
        return profile


def update_profile(
    engine: Engine,
    profile_id: int,
    payload: dict[str, Any],
) -> EndpointProfile:
    with Session(engine) as session:
        profile = session.get(EndpointProfile, profile_id)
        if profile is None:
            raise LookupError(f"Profile {profile_id} not found")

        if "name" in payload and payload["name"] is not None:
            name = str(payload["name"]).strip()
            if not name:
                raise ValueError("name cannot be empty")
            profile.name = name

        if "jw_base_url" in payload and payload["jw_base_url"] is not None:
            url = str(payload["jw_base_url"]).strip().rstrip("/")
            if not url:
                raise ValueError("jw_base_url cannot be empty")
            profile.jw_base_url = url

        if "ids_login_url" in payload and payload["ids_login_url"] is not None:
            profile.ids_login_url = str(payload["ids_login_url"]).strip()

        if "default_profile_id" in payload and payload["default_profile_id"] is not None:
            profile.default_profile_id = str(payload["default_profile_id"]).strip()

        if "use_vpn" in payload and payload["use_vpn"] is not None:
            profile.use_vpn = bool(payload["use_vpn"])

        if "is_mock" in payload and payload["is_mock"] is not None and not profile.is_builtin:
            profile.is_mock = bool(payload["is_mock"])

        session.add(profile)
        session.commit()
        session.refresh(profile)
        return profile


def delete_profile(engine: Engine, profile_id: int) -> None:
    with Session(engine) as session:
        profile = session.get(EndpointProfile, profile_id)
        if profile is None:
            raise LookupError(f"Profile {profile_id} not found")
        if profile.is_builtin:
            raise ValueError("内置通道不允许删除")
        if profile.is_active:
            raise ValueError("不能删除当前激活中的通道，请先切换到其他通道")
        session.delete(profile)
        session.commit()


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def get_app_settings(engine: Engine) -> dict[str, Any]:
    """Read typed non-sensitive settings with sensible defaults."""
    raw = dict(DEFAULT_APP_SETTINGS)
    with Session(engine) as session:
        for row in session.exec(select(AppSetting)).all():
            raw[row.key] = row.value

    try:
        interval_ms = max(1000, int(raw.get("default_interval_ms", "1200")))
    except ValueError:
        interval_ms = 1200

    try:
        jitter_ms = min(5000, max(0, int(raw.get("default_jitter_ms", "300"))))
    except ValueError:
        jitter_ms = 300

    return {
        "webhook_url": raw.get("webhook_url", ""),
        "webhook_enabled": raw.get("webhook_enabled", "false").lower() == "true",
        "default_interval_ms": interval_ms,
        "default_jitter_ms": jitter_ms,
    }


def update_app_settings(engine: Engine, patch: dict[str, Any]) -> dict[str, Any]:
    """Persist validated non-sensitive app settings."""
    updates: dict[str, str] = {}

    if "webhook_url" in patch and patch["webhook_url"] is not None:
        url = str(patch["webhook_url"]).strip()
        if url and not url.startswith(("http://", "https://")):
            raise ValueError("Webhook 地址必须以 http:// 或 https:// 开头")
        updates["webhook_url"] = url

    if "webhook_enabled" in patch and patch["webhook_enabled"] is not None:
        updates["webhook_enabled"] = "true" if patch["webhook_enabled"] else "false"

    if "default_interval_ms" in patch and patch["default_interval_ms"] is not None:
        val = int(patch["default_interval_ms"])
        if val < 1000 or val > 60000:
            raise ValueError("默认轮询间隔需在 1000–60000ms 之间")
        updates["default_interval_ms"] = str(val)

    if "default_jitter_ms" in patch and patch["default_jitter_ms"] is not None:
        val = int(patch["default_jitter_ms"])
        if val < 0 or val > 5000:
            raise ValueError("默认随机抖动需在 0–5000ms 之间")
        updates["default_jitter_ms"] = str(val)

    if updates:
        now = _now_iso()
        with Session(engine) as session:
            for key, value in updates.items():
                existing = session.get(AppSetting, key)
                if existing is None:
                    session.add(AppSetting(key=key, value=value, updated_at=now))
                else:
                    existing.value = value
                    existing.updated_at = now
                    session.add(existing)
            session.commit()

    return get_app_settings(engine)
