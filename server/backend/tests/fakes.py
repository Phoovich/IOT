"""Offline stand-ins: FakeGemini for google.genai.Client, FakeWriter for app.influx_io.InfluxWriter."""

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


class FakeWriter:
    """Records write_point calls; builds the real Point so schema/type errors still surface. `fail` makes it raise."""

    def __init__(self, fail: Exception | None = None):
        self.points: list[tuple[str, dict[str, Any], str, dict[str, str] | None]] = []
        self.lines: list[str] = []
        self.fail = fail

    def write_point(self, measurement: str, fields: dict[str, Any], session_id: str,
                    tags: dict[str, str] | None = None) -> None:
        from app.influx_io import to_point

        if self.fail:
            raise self.fail
        self.lines.append(to_point(measurement, fields, session_id, tags, time_ns=0).to_line_protocol())
        self.points.append((measurement, fields, session_id, tags))
