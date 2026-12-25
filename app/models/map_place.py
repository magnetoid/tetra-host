from uuid import uuid4

from sqlalchemy import Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MapPlace(Base):
    """Where a card is on the map of an environment, for everybody in the team.

    ``card`` is ``service:{id}``, or ``{plugin}.{item}:{name}`` for what a plugin adds.
    """

    __tablename__ = "map_places"
    __table_args__ = (UniqueConstraint("environment_id", "card", name="uq_map_places_environment_card"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    environment_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    card: Mapped[str] = mapped_column(String(200), nullable=False)
    x: Mapped[int] = mapped_column(Integer, nullable=False)
    y: Mapped[int] = mapped_column(Integer, nullable=False)
