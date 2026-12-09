"""The app: the API, and the React app's built files (any other path gets index.html, for the app's own routes).

Run locally:  .venv/bin/uvicorn app.main:create_app --factory --port 8015   (from backend/)
"""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import api, db
from .reconciler import Reconciler
from .settings import Settings
from .states import State

log = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    settings.check()
    settings.connect_databricks()
    engine = db.connect(settings.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """While the app runs: every RECONCILE_EVERY seconds, look at the requests waiting on something outside the
        app (an open pull request: merged? closed?), and abandon requests idle too long."""
        builder = getattr(app.state, "builder", None)
        reconciler = Reconciler(engine, {State.PR_OPEN: builder.review_outcome} if builder else {},
                                after=builder.reviewed if builder else None)

        async def every():
            while True:
                await asyncio.sleep(settings.reconcile_every)
                try:
                    await asyncio.to_thread(reconciler.run_once)
                except Exception:   # noqa: BLE001, a failed pass is tried again next time
                    log.exception("Reconciling failed")
        task = asyncio.create_task(every()) if settings.reconcile_every > 0 else None
        yield
        if task:
            task.cancel()

    app = FastAPI(title="Data Product Builder", version="5.0.0", lifespan=lifespan)
    app.state.engine, app.state.settings = engine, settings
    app.include_router(api.router(settings, engine))
    if settings.github_repo:   # the agent and the build steps need the repo with the dbt projects
        from . import chat
        from .builder import Builder
        app.state.builder = Builder(settings, engine)
        app.include_router(chat.router(app.state.builder, api.user_for(settings), settings.serving_endpoint))

    dist = settings.frontend_dist
    if (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            wanted = (dist / path).resolve()
            if path and wanted.is_file() and dist.resolve() in wanted.parents:
                return FileResponse(wanted)
            return FileResponse(dist / "index.html")
    return app

