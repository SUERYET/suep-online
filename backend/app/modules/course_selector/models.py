from datetime import UTC, datetime

from sqlalchemy.engine import Engine
from sqlmodel import Field, Session, SQLModel, select


class CourseCache(SQLModel, table=True):
    """Locally cached course entries scoped by active endpoint profile."""

    __tablename__ = "course_cache"

    id: int | None = Field(default=None, primary_key=True)
    profile_key: str = Field(index=True)
    election_profile_id: str = Field(index=True)
    course_id: str = Field(index=True)
    course_no: str = ""
    name: str
    credits: float = 0.0
    course_type: str = ""
    teacher: str = ""
    std_count: int | None = None
    limit_count: int | None = None
    schedule_json: str = "[]"
    schedule_text: str = ""
    updated_at: str = ""


class WishlistItem(SQLModel, table=True):
    """Single-student course selection queue item scoped by endpoint profile."""

    __tablename__ = "wishlist_items"

    id: int | None = Field(default=None, primary_key=True)
    profile_key: str = Field(index=True)
    election_profile_id: str
    course_id: str
    course_name: str
    teacher: str = ""
    credits: float = 0.0
    schedule_json: str = "[]"
    schedule_text: str = ""
    priority: int = 0
    group_name: str = ""
    status: str = "pending"
    last_message: str = ""
    updated_at: str = ""


class SelectionRun(SQLModel, table=True):
    """Historical record of each course selection engine run."""

    __tablename__ = "selection_runs"

    id: int | None = Field(default=None, primary_key=True)
    profile_key: str = Field(index=True)
    mode: str
    state: str
    interval_ms: int = 1200
    jitter_ms: int = 300
    attempts: int = 0
    succeeded_count: int = 0
    failed_count: int = 0
    last_error: str = ""
    started_at: str = ""
    ended_at: str = ""


def recover_interrupted_state(engine: Engine) -> dict[str, int]:
    """Recover wishlist items and runs left in-flight after an unclean shutdown."""
    now = datetime.now(UTC).isoformat()
    recovered_items = 0
    interrupted_runs = 0

    with Session(engine) as session:
        stuck_items = session.exec(
            select(WishlistItem).where(WishlistItem.status == "running")
        ).all()
        for item in stuck_items:
            item.status = "pending"
            item.last_message = "上次程序异常退出，已自动恢复待抢队列"
            item.updated_at = now
            session.add(item)
            recovered_items += 1

        stuck_runs = session.exec(
            select(SelectionRun).where(
                SelectionRun.state.in_(("running", "waiting_schedule"))
            )
        ).all()
        for run in stuck_runs:
            run.state = "interrupted"
            run.ended_at = now
            if not run.last_error:
                run.last_error = "程序重启前任务未正常结束"
            session.add(run)
            interrupted_runs += 1

        if recovered_items or interrupted_runs:
            session.commit()

    return {
        "recovered_items": recovered_items,
        "interrupted_runs": interrupted_runs,
    }
