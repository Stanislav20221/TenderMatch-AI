from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import text
from sqlalchemy.orm import Session


@contextmanager
def exact_search_without_vector_index(session: Session) -> Iterator[None]:
    """Discourage PostgreSQL index paths around an exact vector search.

    Call inside an active transaction. Planner flags alone do not guarantee
    that PostgreSQL avoids HNSW for ORDER BY/LIMIT queries; exact matching also
    materializes the SQL-filtered candidates before computing cosine distance.
    """
    session.execute(text("SET LOCAL enable_indexscan = off"))
    session.execute(text("SET LOCAL enable_bitmapscan = off"))
    yield
