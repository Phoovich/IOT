import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket
from fastapi.staticfiles import StaticFiles

from . import influx_io, mqtt_ingest
from .api import router
from .config import SETTINGS

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    session_id = mqtt_ingest.new_session_id()  # TODO(M6): load/persist via app.state
    ingest = mqtt_ingest.Ingest(influx_io.default_writer(), session_id=lambda: session_id)
    client = mqtt_ingest.build_client(ingest)
    mqtt_ingest.start(client)
    app.state.ingest = ingest
    log.info("ingest started, session_id=%s", session_id)
    try:
        yield
    finally:
        mqtt_ingest.stop(client)
        influx_io.close_default_writer()


app = FastAPI(title="FocusDesk", lifespan=lifespan)
app.include_router(router)


@app.websocket("/ws/live")
async def ws_live(ws: WebSocket) -> None:
    await ws.accept()
    await ws.close(code=1013)  # TODO(M7): stream live state at >=1 msg/s


if Path(SETTINGS.web_dir).is_dir():
    app.mount("/", StaticFiles(directory=SETTINGS.web_dir, html=True), name="web")
