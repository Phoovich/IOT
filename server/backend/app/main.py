from pathlib import Path

from fastapi import FastAPI, WebSocket
from fastapi.staticfiles import StaticFiles

from .api import router
from .config import SETTINGS

app = FastAPI(title="FocusDesk")
app.include_router(router)


@app.websocket("/ws/live")
async def ws_live(ws: WebSocket) -> None:
    await ws.accept()
    await ws.close(code=1013)  # TODO(M7): stream live state at >=1 msg/s


if Path(SETTINGS.web_dir).is_dir():
    app.mount("/", StaticFiles(directory=SETTINGS.web_dir, html=True), name="web")
