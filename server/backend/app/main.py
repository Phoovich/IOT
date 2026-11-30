import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket
from fastapi.staticfiles import StaticFiles

from . import influx_io, live, mqtt_ingest
from .api import router
from .config import SETTINGS
from .fusion import Fusion
from .phone import PhoneTracker, PhoneVerifier
from .state import StateStore, attach

log = logging.getLogger(__name__)


async def _phone_loop(phone: PhoneTracker) -> None:
    while True:
        try:
            phone.tick()
        except Exception:  # noqa: BLE001 - keep PHONE_PAUSED and its events going
            log.exception("phone tick failed")
        await asyncio.sleep(SETTINGS.live_period_s)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # M6: the session and its baseline come back from SQLite after a restart; a first start makes a new session.
    store = StateStore(SETTINGS.sqlite_path)
    saved = store.ensure_session(mqtt_ingest.new_session_id)
    app.state.store, app.state.session_id = store, saved.session_id

    def session_id() -> str:
        return app.state.session_id  # read per point, so End Session (D3) can switch it

    writer = influx_io.default_writer()
    ingest = mqtt_ingest.Ingest(writer, session_id=session_id)
    client = mqtt_ingest.build_client(ingest)
    mqtt_ingest.start(client)
    fusion = Fusion(ingest, writer, client, session_id=session_id)
    attach(store, fusion)  # before start(): a stored baseline means no 5 s auto-calibration
    fusion.start()
    phone = PhoneTracker(ingest, writer, session_id=session_id)
    app.state.mqtt, app.state.ingest, app.state.fusion = client, ingest, fusion
    app.state.phone, app.state.frames = phone, live.FrameStore()
    app.state.verifier = PhoneVerifier(client, phone)
    phone_task = asyncio.create_task(_phone_loop(phone))
    log.info("ingest + fusion + live started, session_id=%s (%s) baseline=%s demo=%s", saved.session_id,
             SETTINGS.sqlite_path, "stored" if saved.baseline else "none yet", SETTINGS.demo_mode)
    try:
        yield
    finally:
        phone_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await phone_task
        fusion.stop()  # publishes fan OFF while MQTT is still connected
        mqtt_ingest.stop(client)
        influx_io.close_default_writer()
        store.close()


app = FastAPI(title="FocusDesk", lifespan=lifespan)
app.include_router(router)


@app.websocket("/ws/live")
async def ws_live(ws: WebSocket) -> None:
    """One live.snapshot() JSON message every SETTINGS.live_period_s (0.5 s) until the client goes away."""
    await ws.accept()
    try:
        while True:
            await ws.send_json(live.snapshot(ws.app.state, SETTINGS.stale_after_s))
            await asyncio.sleep(SETTINGS.live_period_s)
    except Exception as exc:  # noqa: BLE001 - WebSocketDisconnect, or a send on a closed socket
        log.debug("ws/live closed: %r", exc)


if Path(SETTINGS.web_dir).is_dir():
    app.mount("/", StaticFiles(directory=SETTINGS.web_dir, html=True), name="web")
