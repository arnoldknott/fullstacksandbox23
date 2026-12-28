import logging
from contextlib import asynccontextmanager
from functools import wraps
from inspect import signature

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from fastapi import HTTPException

logger = logging.getLogger(__name__)

# Stable keys shared by every process, ordered resource before identity.
HIERARCHY_LOCKS = {"ResourceHierarchy": 70101, "IdentityHierarchy": 70102}


async def finish_write(session):
    """Nested writes flush; the enclosing transaction owns the commit."""
    if "hierarchy_locks" in session.info:
        await session.flush()
    else:
        await session.commit()


@asynccontextmanager
async def hierarchy_transaction(session, *hierarchies):
    """One commit for all nested writes; locks the given hierarchies, if any."""
    outermost = "hierarchy_locks" not in session.info
    held = session.info.setdefault("hierarchy_locks", set())
    try:
        if hierarchies:
            await session.exec(text("SET LOCAL lock_timeout = '5s'"))
            await session.exec(text("SET LOCAL statement_timeout = '30s'"))
            await session.exec(
                text("SET LOCAL idle_in_transaction_session_timeout = '30s'")
            )
        for key in sorted(HIERARCHY_LOCKS[model.__name__] for model in hierarchies):
            if key not in held:
                if held and key < max(held):
                    raise RuntimeError(
                        "Hierarchy locks must be acquired in global order."
                    )
                await session.exec(
                    text("SELECT pg_advisory_xact_lock(:key)").bindparams(key=key)
                )
                held.add(key)
        yield
        if outermost:
            await session.commit()
    except BaseException as error:
        await session.rollback()
        logger.exception("Hierarchy transaction failed.")
        if isinstance(error, DBAPIError) and getattr(error.orig, "sqlstate", None) in (
            "55P03",
            "57014",
        ):
            raise HTTPException(
                status_code=503, detail="Hierarchy operation timed out."
            ) from error
        raise
    finally:
        if outermost:
            session.info.pop("hierarchy_locks", None)


def hierarchy_write(function):
    """Give shared hierarchy writers one atomic, serialized transaction."""
    parameters = signature(function)

    @wraps(function)
    async def wrapped(self, *args, **kwargs):
        try:
            bound = parameters.bind(self, *args, **kwargs)
        except TypeError as error:
            raise TypeError(f"{function.__qualname__}() {error}") from error
        bound.apply_defaults()
        # Creating an entity without relationships touches no hierarchy, so it needs no lock:
        locks = (self.hierarchy,)
        if function.__name__ == "create" and hasattr(self, "entity_type"):
            if not bound.arguments.get("hierarchies"):
                locks = ()
        async with hierarchy_transaction(self.session, *locks):
            return await function(self, *args, **kwargs)

    return wrapped
