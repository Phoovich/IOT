"""REST routes (M7). Each returns 501 until its step lands."""

from fastapi import APIRouter, HTTPException, UploadFile

router = APIRouter(prefix="/api")


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/upload-frame")
async def upload_frame(file: UploadFile) -> dict[str, str]:
    raise HTTPException(501, "M7")


@router.get("/latest-frame.jpg")
def latest_frame() -> None:
    raise HTTPException(501, "M7")


@router.post("/verify-phone")
async def verify_phone(file: UploadFile) -> dict[str, str]:
    raise HTTPException(501, "M7")


@router.post("/calibrate")
def calibrate() -> dict[str, str]:
    raise HTTPException(501, "M6")


@router.get("/state")
def get_state() -> dict[str, str]:
    raise HTTPException(501, "M6")


@router.post("/end-session")
def end_session() -> dict[str, str]:
    raise HTTPException(501, "D3")


@router.get("/history")
def history(window: str = "1h") -> dict[str, str]:
    if window not in {"1h", "24h", "7d"}:
        raise HTTPException(400, "window must be 1h, 24h or 7d")
    raise HTTPException(501, "M7")
