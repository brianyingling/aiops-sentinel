from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session


class BaseService:
    def __init__(self, db: Session):
        self.db = db

    def _paginate(self, stmt: Select, limit: int, offset: int) -> tuple[list[Any], int]:
        """Return one page of `stmt` plus the total row count. `stmt` must have a stable order_by."""
        total = self.db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
        items = list(self.db.scalars(stmt.limit(limit).offset(offset)))
        return items, total or 0

    def _paginate_rows(self, stmt: Select, limit: int, offset: int) -> tuple[list[Any], int]:
        """Like _paginate, for statements selecting several columns: items are row tuples."""
        total = self.db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
        items = [tuple(row) for row in self.db.execute(stmt.limit(limit).offset(offset))]
        return items, total or 0
