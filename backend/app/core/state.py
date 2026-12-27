from typing import Any

from sqlalchemy.engine import Engine

from app.core.auth import AuthManager
from app.core.config import settings
from app.core.credentials import CredentialStore
from app.core.db import init_db
from app.core.events import EventBus, event_bus
from app.core.vpn import VpnManager
from app.modules.course_selector.eams_client import EamsClient
from app.modules.course_selector.engine import CourseSelectorEngine


class AppState:
    """Container for runtime singletons, easily overridden in tests."""

    def __init__(self) -> None:
        self.event_bus: EventBus = event_bus
        self.vpn_manager: VpnManager = VpnManager(
            binary_path=settings.vpn_binary_path,
            event_bus=self.event_bus,
            default_server=settings.vpn_server,
            default_port=settings.vpn_socks_port,
        )
        self.auth_manager: AuthManager = AuthManager(event_bus=self.event_bus)
        self.credential_store: CredentialStore = CredentialStore(
            settings.data_dir / "credentials.dpapi.json"
        )
        self.eams_client: EamsClient = EamsClient()
        self.selector_engine: CourseSelectorEngine = CourseSelectorEngine(
            event_bus=self.event_bus,
            eams_client=self.eams_client,
        )
        self.db_engine: Engine | None = None
        self.last_probe: dict[str, Any] | None = None

    def ensure_db(self) -> Engine:
        if self.db_engine is None:
            self.db_engine = init_db()
        return self.db_engine


app_state = AppState()
