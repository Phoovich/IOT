# FocusDesk

Smart study desk for 2110575 IoT Systems and Digital Solutions (2026/1). It detects drowsiness, slouching, and phone use, and switches a fan.

- Build plan (agent checklist): [docs/plan.md](docs/plan.md)
- Plan report for the team: [docs/report/focusdesk_plan.pdf](docs/report/focusdesk_plan.pdf)
- Original design: [docs/idea_b_v2_focusdesk.md](docs/idea_b_v2_focusdesk.md)
- Parts list: [docs/FocusDesk_Parts_List.xlsx](docs/FocusDesk_Parts_List.xlsx)

| folder | runs on | stack |
|---|---|---|
| `firmware/` | ESP32-S3-N16R8 | PlatformIO, Arduino |
| `gateway/` | Raspberry Pi 5 (`ssh cedt-pi`) | Python 3.13, MediaPipe, YOLOv8n NCNN |
| `server/` | laptop (Docker) | Mosquitto, FastAPI, InfluxDB v2, SQLite |
| `server/web/` | browser | HTML, Tailwind, Chart.js |
| `eval/` | laptop | Python, scikit-learn |

Due 2026-12-02 09:00: slides and video on myCourseVille.

## Quick start

```sh
cp .env.example .env                        # fill in GEMINI_API_KEY, INFLUX_TOKEN, ...
cp firmware/src/node/secrets.example.h firmware/src/node/secrets.h
cd server && docker compose --env-file ../.env up -d
cd firmware && pio run -e node -t upload && pio device monitor
cd firmware && pio test -e native           # fan safety guard tests
cd server/backend && pytest                 # backend tests
```

No ESP32 or Pi publishing yet? `server/backend/scripts/fake_publisher.py` plays both devices with the §1.3 sample payloads (`--set desk_env.seated_int=0` etc. for M5 scenarios). From `server/`:

```sh
docker compose --env-file ../.env run --rm --no-deps -v "$PWD/backend:/app" backend python scripts/fake_publisher.py --host mosquitto
```
