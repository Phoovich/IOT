"""Offline stand-in for google.genai.Client: same `client.aio.models.generate_content(...)` call shape."""

import asyncio
import json
from types import SimpleNamespace
from typing import Any

THAI_SUMMARY = (
    "วันนี้คุณตั้งใจอ่านได้ดี แต่มีช่วงง่วง 4 ครั้งและนั่งหลังค่อมเกือบ 40% ของเวลา "
    "ห้องค่อนข้างร้อน ลองเปิดพัดลมหรือย้ายไปที่เย็นกว่า "
    "ครั้งหน้าพักยืดตัวทุก 25 นาทีแล้วนั่งพิงพนักให้หลังตรง"
)


class FakeGemini:
    """Replies like Gemini would. Phone verdicts come from the image fixture name passed in `labels`."""

    def __init__(self, reply: str | None = None, delay_s: float = 0.0, labels: dict[bytes, str] | None = None):
        self.reply, self.delay_s, self.labels = reply, delay_s, labels or {}
        self.calls: list[dict[str, Any]] = []
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=self._generate_content))

    async def _generate_content(self, *, model: str, contents: Any, config: Any) -> SimpleNamespace:
        self.calls.append({"model": model, "contents": contents, "config": config})
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        return SimpleNamespace(text=self.reply if self.reply is not None else self._auto(contents, config))

    def _auto(self, contents: Any, config: Any) -> str:
        if config.response_schema.__name__ == "CoachSummary":
            return json.dumps({"coaching_summary": THAI_SUMMARY}, ensure_ascii=False)
        data = contents[0].inline_data.data
        name = self.labels.get(data, "smartphone")
        obj = "smartphone" if name.startswith("phone") else name.replace("_", " ")
        return json.dumps({"using_phone": obj == "smartphone", "object_seen": obj})
