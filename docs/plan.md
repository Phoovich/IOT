# FocusDesk build plan (agent-facing)

Audience: a Claude agent executing this box by box. Humans read `docs/report/focusdesk_plan.pdf`. All paths below are relative to the repo root.
Status: skeleton created (S2, 2026-11-25). Do not start build steps (H1 onward) until the operator says go.
Repo: github.com/Phoovich/IOT (private), branch `main`. Each open step below links its GitHub issue; team split in pinned issue #36. Close the issue when the step's check passes.
Deadline: 2026-12-02 09:00 (myCourseVille). Plan written 2026-11-25. 7 days.

## 0. Rules (read first)

- Sources: `docs/idea_b_v2_focusdesk.md` (design, "md") and `docs/FocusDesk_Parts_List.xlsx` (inventory, "xlsx").
- md vs xlsx conflict → xlsx wins. Every override is listed in §2. Do not reintroduce md parts the xlsx replaced.
- `KY-015` / DHT11 is out of stock. Never use it. No DHT library anywhere.
- xlsx yellow rows (`FFFFFF00`) = not owned yet, can buy later: row 10 `KY-015` (dropped), row 12 fan, row 19 A3 foam board.
- A part in neither list (`KY-032`, power bank) = not owned. Treat as `NEEDS-PURCHASE`.
- Exception: `KY-001` DS18B20 is not in the xlsx but the operator confirmed they own one (2026-11-25). Treat it as owned.
- Every step tagged `NEEDS-PURCHASE` has a `FALLBACK` that uses owned parts only. Build the fallback first if the part has not arrived; never block on a purchase.
- One step = one change + one pass check. Do not start a step until all its `deps` are checked.
- `[HUMAN]` = needs hands on hardware. The agent prepares code/commands, the operator runs them and pastes output; the agent judges pass/fail from that output.
- Measured numbers go through the `benchmark-checklist` skill before they enter the report.
- Grading source: `docs/IoT_Project_Metric_2026_1_07_11_2026-1047532-17943832258827.pdf` (25 pts). §0.1 maps every criterion to the steps that earn it. A step that earns a criterion with zero slack is marked `NO-SLACK`.

## 0.1 Rubric → steps

| # | criterion (pts) | earned by | slack |
|---|---|---|---|
| 1 | ≥5 sensor types (1) | MPU6050 H2, KY-018 H3, KY-003 H4, HC-SR04 H6, KY-001 H7 | NO-SLACK: exactly 5; losing any one loses the point |
| 2 | ≥1 I2C (1) | MPU6050 H1, H2 | ok |
| 3 | ≥2 sensors on Sensor Node (1) | ESP32: H2, H3, H4 (3) | 1 spare |
| 4 | ≥2 sensors on Gateway (1) | RPi: H6, H7 (2) | NO-SLACK: HC-SR04 + KY-001; camera is counted under #6 |
| 5 | ≥1 actuator (1) | KY-019 + fan H5 | fallback load weakens the demo; buy the fan |
| 6 | camera / video stream (1) | H8 | ok |
| 7.1 | OpenCV / pretrained model (1) | C1, C2 (MediaPipe), C3 (YOLO11n, X13) | ok |
| 7.2 | AI service (1) | C5 Gemini | ok |
| 8 | image output changes behavior (1) | M5 drowsy → fan, M7 phone → session pause | ok |
| 9.1 | quantitative: fps + accuracy (1) | E1, E2, E3 accuracy; E4 fps | ok |
| 9.2 | qualitative: success + failure cases (1) | E5 failures + success clips from E2/E3 | ok |
| 10 | MQTT ≥3 topics for different sources + purpose of each (3) | §1.3, M2, M3, M4; purpose stated per topic in P1 slides | ok |
| 11 | server consumes queue (1) | M1, M4, M5 | ok |
| 12 | time-series DB, store + retrieve (1) | M4 write, D2 / `/api/history` read | ok |
| 13 | dashboard real-time + historical (2) | D1, D2 | ok |
| 14.1–14.5 | slides: objectives + 2–3 SDGs, architecture, I/O, strengths/limits, commercial comparison (5) | P1, P2 | slides due 2026-12-02 09:00 |
| 15 | ~5 min video, content + quality (2) | V1, V2 | due 2026-12-02 09:00 |

## 1. Pinned design (source of truth for code)

### 1.1 Nodes

| id | board | location | power |
|---|---|---|---|
| MCU-03 | ESP32-S3-N16R8 dev board (actual hardware; md and xlsx say ESP32 DevKit V1) | desk, next to chair | 5 V USB, plug into the native `USB` USB-C port (the `COM` port's CH343 bridge times out on esptool writes on macOS; `Serial` runs over native USB CDC) |
| MCU-01 | Raspberry Pi 5 8GB (actual hardware; md and xlsx say Pi 4) | desk base, camera stand | 5 V/3 A USB-C (Pi 5 then caps USB at 600 mA total; webcam fits) |
| HOST | laptop | same hotspot | wall |
| FAN-RAIL | separate 5 V/2 A USB charger | desk | wall; GND tied to ESP32 GND |

### 1.2 Pin map

| part | board | pins | notes |
|---|---|---|---|
| MPU6050 / GY-521 | ESP32-S3 | SDA=GPIO21, SCL=GPIO47, VCC=3V3 pin, GND | I2C 0x68, `Wire.setClock(50000)`, `Wire.setTimeOut(50)`, 4-core twisted cable ≤0.8 m to chair-back clip pod; measures backrest tilt + fidget motion only (slouch comes from §1.4b) |
| KY-018 LDR | ESP32-S3 | module − → 3V3, S → GPIO4 (ADC1_CH3), middle pin not connected; external 10 kΩ from GPIO4 to GND | 12-bit; brighter → higher `ldr_raw`. Our unit's on-board middle↔S resistor looks open (inferred in H3: S sat at the − rail, the middle pin at 0 V, readings stuck at 0/4095; the multimeter showed S↔− is the LDR), hence the external 10 kΩ. Since S↔− is the LDR, wiring a KY-018 by its printed labels (− to GND) would put the LDR on the GND side, so bright would read lower and `light_ok_int` would invert (inferred, not seen on a working module). The LDR goes to 3V3, the resistor to GND. |
| KY-003 Hall | ESP32-S3 | S=GPIO18, VCC=3.3V | under phone dock; magnet on phone case; active-LOW, 300 ms debounce |
| KY-019 relay | ESP32-S3 | S=GPIO5, VCC=5V from FAN-RAIL, GND common | COM–NO switches fan + |
| HC-SR04 | RPi | VCC=5V(pin2), Trig=BCM23, Echo=BCM24 via 1 kΩ (series) / 1 kΩ + 220 Ω in series (to GND; no 1.8 kΩ on hand) | Echo node = 2.75 V; 30 ms timeout; on top of 28 cm stand |
| KY-001 DS18B20 (owned, not in xlsx) | RPi | DQ=BCM4, VCC=3.3V | `dtoverlay=w1-gpio-pi5,gpiopin=4` (Pi 5 overlay, present in `/boot/firmware/overlays`); read `/sys/bus/w1/devices/28-*/temperature` every 3 s in a thread |
| CAM-01 | RPi | CSI: Raspberry Pi Camera Module 3 (imx708), the camera the team has | 640×480, tilted +15°; read through `picamera2` (`CAMERA_SOURCE=picam`, the default on the Pi), because on a Pi 5 `cv2.VideoCapture(0)` opens the raw CSI node and reads no frames |

### 1.3 MQTT (Mosquitto on HOST:1883)

| # | topic | pub | sub | QoS/retain | rate | payload |
|---|---|---|---|---|---|---|
| 1 | `desk/node/posture_light` | ESP32 | backend | 0 | 1 s | `{"chair_tilt_deg":4.2,"motion_rms":0.031,"ldr_raw":3120,"light_ok_int":1}` |
| 2 | `desk/node/dock` | ESP32 | RPi, backend | 1, retained | on change | `{"phone_docked_int":0}` |
| 3 | `desk/gw/desk_env` | RPi | backend, ESP32 | 0 | 2 s | `{"dist_cm":54.2,"seated_int":1,"too_close_int":0,"temp_c":31.1}` |
| 4 | `desk/vision/state` | RPi | backend | 0 | ~1 s | `{"ear":0.18,"head_pitch_deg":11.5,"perclos":0.36,"drowsy_int":1,"phone_conf":0.47,"yolo_active_int":1,"fps":7.4}` |
| 5 | `desk/ai/verify` | backend | RPi, logger | 1 | on event | `{"using_phone_int":1,"object_seen":"smartphone","latency_ms":1420}` |
| 6 | `desk/node/status` | ESP32 LWT | backend | 1, retained | — | `"online"`/`"offline"` |
| 7 | `desk/gw/status` | RPi LWT | backend, ESP32 | 1, retained | — | `"online"`/`"offline"` |
| C1 | `desk/fan/cmd` | backend | ESP32 | 1 | on change + every 5 s refresh | `{"fan_on_int":1,"reason":"DROWSY"}` |
| C3 | `desk/vision/calibrate` | backend | RPi | 1, not retained | on Calibrate (`/api/calibrate`) | `{"session_id":"sess_20261130_052010"}` |

Keepalive 15 s on both clients.

With no face in the frame, topic 4 sends `"ear":null,"head_pitch_deg":null` (like `temp_c` when the DS18B20 fails). InfluxDB gets no point for a null field, and fusion treats a null as no reading.

### 1.4 Fan rule (two layers)

Backend `decide_fan(state) -> (on: bool, reason)` (pure function in `server/backend/app/fusion.py`, first match wins):
- `seated_int==0` → OFF, `AWAY`
- any input (topics 1, 3, 4) older than 15 s or never received, or any LWT `offline` → OFF, `STALE`
- `drowsy_int==1 and light_ok_int==1` → ON, `DROWSY`, hold ≥60 s (demo: 10 s) after the last drowsy reading; `AWAY` or `STALE` ends the hold
- `temp_c > 30` → ON, `HEAT`; stays ON until `temp_c < 29.5` (hysteresis, so DS18B20 noise at 30 °C does not flap the relay). The latch follows `temp_c` only, so a `DROWSY` or `AWAY` spell does not reset it: drowsiness that ends at 29.7 °C after a hot spell gives `HEAT`, not OFF
- else OFF

`HEAD_DROP_DROWSY` is decided on the Pi and folded into `drowsy_int` (C2), so the backend trusts `drowsy_int` and does not rebuild head drop from `head_pitch_deg` and `ear` (a second detector with its own EAR baseline would disagree with C2, for example when reading with the head down). Fusion ticks every 1 s, publishes C1 on change and every 5 s, skips publishing while MQTT is down (paho would replay queued commands late), and publishes OFF when the backend stops.

ESP32 local guard (runs even if backend dies), relay HIGH only if all hold:
- last `desk/fan/cmd.fan_on_int==1` and received <15 s ago
- last `desk/gw/desk_env.seated_int==1` and received <15 s ago
- `desk/gw/status != "offline"` and MQTT connected
Else relay LOW. Boot state LOW.

### 1.4b Slouch rule (option A, operator chose 2026-11-25; nothing clipped to the user)

Forward slouch moves the chest toward the stand and tilts the head down. Backend `decide_slouch(state, baseline) -> slouch_int` (pure function):
- baseline from `/api/calibrate` (5 s, user sitting upright): `dist_baseline_cm` (median `dist_cm`), `pitch_neutral` (head), `chair_tilt_neutral` (median `chair_tilt_deg`), plus `ear_baseline` (kept with the baseline for M6 `/api/state`). With no stored baseline (a new session before its first Calibrate) the backend takes one from the first unbroken 5 s of seated readings, by the same rule; every baseline is stored in SQLite (M6) and restored after a restart
- candidate when `seated_int==1` and `dist_baseline_cm - dist_cm >= SLOUCH_DIST_CM` (12, tune in M5) and `head_pitch_deg - pitch_neutral >= SLOUCH_HEAD_DEG` (10). A no-face second (`head_pitch_deg` null) is not a candidate and breaks the calibration stretch, so no-face seconds never set `pitch_neutral`
- `slouch_int=1` after the candidate holds 60 s (demo 5 s); resets when it breaks for 3 s
- `dist_delta_cm = dist_baseline_cm - dist_cm` is logged every tick

MPU6050 jobs (chair-back pod): `chair_tilt_deg` (backrest lean, if the chair tilts) and `motion_rms` (fidget level: std dev of accel magnitude |a| within each 1 s window; subtracting the window mean, not 1 g, cancels the sensor's static calibration error). Absolute tilt depends on the chair and the clip angle, so the backend reports `chair_lean_deg = |chair_tilt_neutral| - |chair_tilt_deg|` (0 = upright for this session, positive = leaning back; the absolute values make it work whether the X arrow points up or down). The baseline is per session, not per chair: re-clipping changes the angle even on the same chair, and Calibrate runs at every session start anyway. The ESP32 stays chair-agnostic and sends raw tilt. `chair_lean_deg` and `motion_rms` are logged, shown on the dashboard, and fed to the Gemini session coach. Neither drives the fan.

### 1.5 InfluxDB v2 (bucket `focusdesk_telemetry`, tag `session_id` on every point)

| measurement | fields (type) | from topic |
|---|---|---|
| `posture_light` | chair_tilt_deg f, motion_rms f, ldr_raw i, light_ok_int i | 1 |
| `posture_state` | slouch_int i, dist_delta_cm f, chair_lean_deg f | backend (§1.4b) |
| `desk_env` | dist_cm f, seated_int i, too_close_int i, phone_docked_int i, temp_c f | 3 (+ 2 for phone_docked_int) |
| `vision_state` | ear f, head_pitch_deg f, perclos f, drowsy_int i, phone_conf f, yolo_active_int i, fps f | 4 |
| `actuator_events` | fan_on_int i, phone_distraction_int i; tag `trigger_source` | backend |

Type rule: a field keeps one type forever. Cast in the writer, never in callers. `_int` fields → `toFloat()` before `union()` in Flux.

### 1.6 Repo layout (created in S2)

```
README.md, CLAUDE.md        entry points; CLAUDE.md points agents here
docs/                       plan.md (this file), idea_b_v2_focusdesk.md, FocusDesk_Parts_List.xlsx, rubric PDF, report/ (Typst + diagrams)
firmware/                   platformio.ini (envs: node, i2c_scanner, native)
firmware/src/node/          main.cpp, config.h, topics.h, mpu.h
firmware/src/i2c_scanner/   main.cpp
firmware/lib/fan_guard/     fan_guard.h, fan_guard.cpp   (pure local-guard logic, no Arduino deps)
firmware/test/test_fan_guard/  test_main.cpp             (Unity, runs on env native)
gateway/                    main.py, config.py, topics.py, sensors.py, vision.py, mqtt_io.py, requirements.txt, systemd/focusdesk.service, pytest.ini, tests/test_vision.py, models/ (gitignored; vision.py downloads face_landmarker.task and C4's blaze_face_short_range.tflite; C3's yolo11n_ncnn_model/ is copied in)
server/docker-compose.yml   mosquitto, influxdb, backend
server/mosquitto/mosquitto.conf
server/backend/             Dockerfile, requirements.txt, app/{main.py,config.py,topics.py,models.py,mqtt_ingest.py,fusion.py,slouch.py,influx_io.py,state.py,gemini.py,api.py}, tests/{test_fusion.py,test_slouch.py}
server/web/                 index.html, app.js
tools/                      seed_influx.py, mqtt_rate.py
eval/                       cew_eval.py, clips_eval.py, phone_eval.py, fps_bench.py, labels/, results/
video/shotlist.md
slides/                     deck source + focusdesk.pdf (P1)
.env.example                GEMINI_API_KEY=, INFLUX_TOKEN=, MQTT_HOST=
```

Topic names live in one place per language (`firmware/src/node/topics.h`, `gateway/topics.py`, `server/backend/app/topics.py`); keep the three identical to §1.3.

### 1.7 Tech stack

Operator-fixed: PlatformIO for ESP32. Everything else is a recommendation; swap only with a reason written here.

| layer | pick | why / note |
|---|---|---|
| ESP32 build | PlatformIO (`platform = espressif32`, `board = esp32-s3-devkitc-1`, 16 MB flash, `qio_opi` PSRAM, `framework = arduino`), VS Code extension or `pio` CLI | operator choice; one `platformio.ini` with envs `node`, `i2c_scanner`, `native` |
| ESP32 libs | `knolleary/PubSubClient` (MQTT + LWT), `bblanchon/ArduinoJson@^7`, `Wire.h` raw register reads for MPU6050 | the MPU6050 reads are 2 registers; a driver lib adds nothing. Set `MQTT_MAX_PACKET_SIZE` ≥ 512 |
| ESP32 tests | `pio test -e native` (Unity) on `lib/fan_guard` | the fan guard is the one safety rule; test it on the laptop without hardware |
| RPi OS | already installed: Raspberry Pi OS on Debian 13 trixie, aarch64; SSH alias `cedt-pi`, user `asanee` | keep as is; do not reflash |
| RPi Python | Python 3.13 (system) in `python3 -m venv --system-site-packages .venv`; mediapipe has an aarch64 `py3-none` wheel (checked 2026-11-25) | system site-packages gives `picamera2` if RPi Cam V2 is used |
| RPi libs | `mediapipe>=1.2,<2` (pulls `opencv-contrib-python`; add no other OpenCV package, they all install `cv2` and overwrite each other), `ncnn` (python) for YOLO inference, `gpiozero` + `lgpio` (already importable system-wide; never `RPi.GPIO`, which does not work on Pi 5) (HC-SR04 on gpiozero pins with a 30 ms per-ping echo timeout, H6), `paho-mqtt>=2`, `httpx` | gpiozero on lgpio is Bookworm's default GPIO stack; each HC-SR04 ping waits at most 30 ms for its echo, so the loop never hangs (gpiozero's `DistanceSensor` does not bound its wait, see H6). MediaPipe 1.x (checked 1.2.3, 2026-11-25) has no legacy `solutions.face_mesh`: C1 uses the Tasks `FaceLandmarker` (VIDEO mode for live/clips, IMAGE mode for E1) with `face_landmarker.task` float16 v1, MD5-checked on download. If `import cv2` fails on the Pi with a missing `libGL.so.1`, `sudo apt install libgl1` |
| YOLO export | `ultralytics` on the laptop only: `yolo export model=yolo11n.pt format=ncnn imgsz=320` (X13), copy the folder to `gateway/models/` on the RPi | keeps torch off the Pi |
| RPi service | systemd unit `focusdesk.service`, `Restart=always` | survives reboot (M3 check) |
| broker | `eclipse-mosquitto:2` with a `mosquitto.conf` listener 1883, `allow_anonymous true` (LAN demo only) | md choice; note the trade-off in the report |
| time-series DB | `influxdb:2.7`, `DOCKER_INFLUXDB_INIT_*` env creates org, bucket `focusdesk_telemetry`, token | md choice; Flux queries |
| backend | Python 3.12, `fastapi`, `uvicorn[standard]`, `paho-mqtt>=2` (loop in a thread), `influxdb-client`, `google-genai` (Gemini SDK), `pydantic` v2 to parse every MQTT payload at the boundary, stdlib `sqlite3` | pydantic models are the only place payload shape is checked |
| backend tests | `pytest` on `fusion.decide_fan` | pure function, table-driven |
| dashboard | static `index.html` served by FastAPI `StaticFiles`; Tailwind CDN, `chart.js@4`, `chartjs-plugin-annotation` (fan/phone/slouch bands), native `WebSocket` | no build step, nothing to install |
| AI | Gemini `gemini-3.6-flash` (env `GEMINI_MODEL`) with `response_schema`, thinking level LOW, 5 s timeout | md chose `gemini-2.5-flash`; on 2026-11-25 (C5) the API returned 404 "no longer available to new users" for it, and `gemini-3.8-flash`/`3.7-flash` returned 503 overloaded; `3.6-flash` answered in 0.9–2.4 s |
| laptop tooling | `uv` for eval scripts (`uv run --with mediapipe,opencv-python,pandas,scikit-learn`), MQTT Explorer, Docker Desktop | |
| eval | `pandas`, `scikit-learn` metrics (`precision_recall_fscore_support`, `confusion_matrix`) | |
| video | OBS Studio (screen + webcam), any editor; `ffprobe` for the duration check | |
| report | Typst (`docs/report/focusdesk_plan.typ`), Mermaid → Excalidraw diagrams | |

## 2. Changes to the md design (xlsx wins)

| # | md says | plan uses (xlsx) | consequence |
|---|---|---|---|
| X1 | MPU6050 in wireless collar pod, 5 cm I2C, 100 kHz, power bank | chair-back clip pod, 4-core twisted cable ≤0.8 m, 50 kHz; ESP32 on desk via USB | a fixed backrest does not move when the user hunches forward, so forward slouch comes from HC-SR04 distance drop + camera head pitch (§1.4b, option A); MPU6050 measures backrest tilt + fidget motion; cable can snag when user stands (route along chair leg, strain-relief tape) |
| X2 | phone dock = KY-032 IR on RPi BCM17, no magnet | KY-003 Hall on ESP32 GPIO18 + magnet on phone case | YOLO gate crosses MQTT (topic 2, retained); +~50–300 ms latency; RPi must subscribe |
| X3 | KY-019 relay on RPi BCM25; local override on RPi | KY-019 on ESP32 GPIO5 | seated state reaches relay over MQTT; ESP32 local guard §1.4 replaces RPi local override; FAN-RAIL GND tied to ESP32, not RPi |
| X4 | DHT11 → KY-001 DS18B20 on RPi BCM4 | xlsx has DHT11 (yellow, out of stock); KY-001 not in xlsx but owned (operator, 2026-11-25) | md design kept as is: DS18B20 on RPi BCM4 via kernel `w1-gpio`; no fallback needed |
| X5 | 5 sensors: MPU6050, KY-018, HC-SR04, KY-032, KY-001 | MPU6050, KY-018, KY-003, HC-SR04, KY-001 | still 5 sensor types; node has 3, RPi has 2 + camera (md had 3 on RPi); meets rubric #1 and #4 with zero slack (§0.1) |
| X6 | eval: 60 clips (20 drowsy/20 normal/20 reading-down), 60–80 phone frames | 160 clips (4 members × (20 drowsy + 20 normal)), 200 phone frames | reading-down hard negatives not in xlsx; kept as required E2b because they are the only proof of head-pitch compensation (Q3 resolved: keep) |
| X7 | team of 6 | xlsx eval assumes 4 members | clip quotas follow xlsx (4) |
| X8 | budget 160–500 THB | have-now spend 50 THB (jumpers); +fan 60–100, A3 foam 40 → 150–190 THB total | see §3 |
| X9 | MQTT: 6 data/LWT + 2 cmd, `phone_docked_int` inside desk_env | adds topic 2 `desk/node/dock`; ESP32 subscribes to topics 3, 7, C1 | backend maps topic 2 into `desk_env.phone_docked_int`, so DB/dashboard schema is unchanged |
| X10 | software list: DHT11 library | removed; kernel `w1-gpio` overlay reads KY-001 | no extra Python dependency |
| X11 | RPi 4 4GB | Raspberry Pi 5 8GB (the board the team has) | faster CPU, so E4 FPS should beat the xlsx guess (~15/~6); 1-Wire uses `w1-gpio-pi5`; `RPi.GPIO` unusable; 3 A supply limits USB to 600 mA |
| X12 | ESP32 DevKit V1 (GPIO 21/22/25/34) | ESP32-S3-N16R8 (the board the team has) | S3 has no GPIO 22/25/34 and its octal PSRAM uses GPIO 26–37, so SCL→47, LDR→4 (ADC1), relay→5; Hall stays 18, SDA stays 21 |
| X13 | YOLOv8n | YOLO11n, same NCNN export and imgsz 320 (operator, 2026-11-29; not an xlsx override) | on the C3 laptop runs, YOLOv8n scored a phone in hand at a median of 0.47–0.54 (Gemini's 0.30–0.60 band) at both imgsz 320 and 640, while YOLO11n scored 0.77; same output layout. Cost is not the same: on the laptop, lifted fps was 24.6 with YOLO11n against 27.0–27.4 with YOLOv8n (camera-capped near 30), so measure the Pi cost in E4 before quoting a number; README, report source and diagram sources use the new name, the report PDF and diagram PNGs need a re-export |
| X14 | privacy crop: crop the YOLO box + 15% and blur the face (from MediaPipe) | same crop; every face box (FaceLandmarker plus FaceDetector on the frame and the crop area, each grown 25%) filled with one flat colour, also where it overlaps the phone (C4, 2026-11-29) | on a public sample image a blur still let BlazeFace find faces in 2 of 16 crops and a flat fill in 0; a phone held in front of the face is covered too, so Gemini cannot confirm that frame and it stays YOLO-only |
| X15 | HC-SR04 Echo divider 1 kΩ (series) / 1.8 kΩ (to GND) = 3.21 V | 1 kΩ (series) / 1 kΩ + 220 Ω in series (to GND) = 2.75 V (H6, 2026-11-30; not an xlsx override) | no 1.8 kΩ on hand; 2.75 V is still under 3.3 V and BCM24 reads the echo (H6 evidence); the map, the report source (its X13) and the wiring diagram sources use the new values; the report PDF and `02_wiring.png` need a re-export |
| X16 | KY-018 module as-is (its on-board 10 kΩ divider, AO, 3.3 V) | module − → 3V3, S → GPIO4, middle pin open, external 10 kΩ from GPIO4 to GND (H3, 2026-12-01; not an xlsx override) | our unit's on-board resistor looks open (inferred from voltages and readings, see H3 lessons), and since S↔− is the LDR, wiring by the printed labels would invert brightness; §1.2 has the hookup; the report source and wiring diagram sources still show the stock hookup and need an update |
| X17 | cmd topic C2 `desk/vision/light_gate`: backend relays `light_ok_int` to the RPi (md Edge AI → MQTT, "receives the light state via desk/vision/light_gate") | C2 dropped (operator, 2026-12-01; not an xlsx override) | nothing published or read it; the light gate is applied in backend fusion from `posture_light.light_ok_int` (§1.4). Do not use the md's Edge AI → MQTT light-state narrative in slides or the report. The report PDF still shows C2 and needs a re-export |

Unchanged from md: camera +15° on 28 cm stand, HC-SR04 on stand top with an Echo divider (values changed, X15), MediaPipe EAR + solvePnP head pitch + 5 s calibration, IR→Hall-gated YOLO NCNN imgsz=320 (model changed, X13), privacy crop + face redaction (a flat fill, X14) → Gemini (model changed to `gemini-3.6-flash`, §1.7), FastAPI + SQLite + InfluxDB v2 + Tailwind/Chart.js dashboard, Flux `toFloat()` before `union()`.

## 3. Purchase list

| item | xlsx row | THB | blocks | FALLBACK (owned parts only) | status (2026-12-01) |
|---|---|---|---|---|---|
| 5 V USB brushless fan | 12 (yellow) | 60–100 | H5 live check, demo shot 2 | relay switches FAN-RAIL into any home USB gadget (USB lamp/LED stick); minimum: relay click + module LED + dashboard fan state | in hand (H5) |
| A3 foam board | 19 (yellow) | 40 | H9 base, dock, stand | cardboard box panels + tape | fallback chosen: cardboard |
| (dropped) KY-015 DHT11 | 10 (yellow) | — | — | never use | dropped |

Buy on day 1. Owned-parts fallback paths must stay buildable regardless.

## 4. Steps

Format: `- [ ] ID title` / deps / files / do / check (pass predicate). Tags: `NEEDS-PURCHASE`, `[HUMAN]`.

### Phase S — setup (day 1)

- [x] S1 Inventory confirm `[HUMAN]` — issue #1 (done 2026-12-01)
  - deps: none · files: none (ticking the xlsx is optional)
  - do: operator confirms in chat that every non-yellow xlsx part is physically in hand, or names the missing ones
  - check: operator's confirmation recorded here with the date. Any missing part → add to §3 with a fallback before continuing.
  - evidence: operator confirmed in chat on 2026-12-01 that every non-yellow xlsx part is in hand
- [x] S2 Repo skeleton (done 2026-11-25)
  - deps: none · files: tree in §1.6, `.gitignore` (`.env`, `eval/data/`, `*.pt`, `*_ncnn_model/`), `.env.example`
  - check: `git check-ignore .env` exits 0; `pio run -e i2c_scanner -e node` and `pio test -e native` pass; `python -m compileall gateway server eval tools` passes; `docker compose -f server/docker-compose.yml config` passes
- [x] S3 Network (done 2026-11-25)
  - deps: none · files: `.env` (`MQTT_HOST`), `firmware/src/node/secrets.h` (SSID, broker IP)
  - state: iPhone hotspot SSID `Phoovich` (172.20.10.0/28). Pi 5 = `cedt-pi`, host `pi-6733205721`, 172.20.10.2. Laptop = 172.20.10.4 (broker). DHCP can change these: recheck with `ipconfig getifaddr en0` and `ssh cedt-pi hostname -I` at the start of each session.
  - ESP32 needs 2.4 GHz: iPhone Settings → Personal Hotspot → Maximize Compatibility is ON (operator, 2026-11-25).
  - evidence: `ping -c 5 172.20.10.2` 0% loss; `ssh cedt-pi uname -m` → `aarch64`; `vcgencmd get_throttled` → `0x0`; no camera attached yet (H8)
- [x] S4 Buy §3 items `NEEDS-PURCHASE` `[HUMAN]` — issue #2 (done 2026-12-01)
  - check: items in hand or fallback chosen per item, recorded in this file under §3
  - evidence: §3 status column (operator, 2026-12-01): USB fan in hand (used in H5); A3 foam board not bought, cardboard fallback chosen for H9

### Phase H — hardware (days 1–2)

- [x] H1 I2C scan over 0.8 m cable (done 2026-11-25)
  - deps: S2 · files: `firmware/platformio.ini`, `firmware/src/i2c_scanner/main.cpp`
  - pre-check: `pio run -e i2c_scanner` exits 0
  - do: ESP32 + MPU6050 via 4-core twisted cable (SDA/SCL on one pair each with GND), 50 kHz
  - check: serial prints `0x68` in 10/10 scans, no other address
  - evidence: `idle: SDA(GPIO21)=1 SCL(GPIO47)=1`; `scan: 0x68 (29 ms)` in 18/18 scans via native USB (`tools/serial_capture.py`)
  - lessons: board 5V pin is dead when powered from the native USB port, so GY-521 VCC goes to 3V3 (LED on). Open the port with DTR/RTS low or the chip stays in reset.
  - open: confirm the run used the ≤0.8 m 4-core cable; if it used short jumpers, rerun the scanner once the chair cable is fitted (H2)
- [x] H2 Chair tilt + fidget (chair pod) — issue #3 (done 2026-11-25)
  - deps: H1 · files: `firmware/src/node/main.cpp`, `firmware/src/node/mpu.h`
  - do: wake 0x6B←0x00; burst read 0x3B ×6; `chair_tilt_deg = atan2(ax, sqrt(ay²+az²))·180/π`; `motion_rms` = std dev of |a| over each 1 s window; mount on chair back with clip, GY-521 X arrow pointing straight up the backrest (upright reads ~90°, leaning back lowers it; X sideways would measure side roll instead). No per-chair setup: the same firmware works on any chair mounted this way.
  - check: pod tilted 20° on the bench (phone inclinometer) → reading within ±3°; empty chair 30 s → `chair_tilt_deg` drifts ≤1° (operator cut this from 10 min on 2026-11-25: chair lean is display-only and re-baselined every session, so slow clip slip is low risk); sitting still vs fidgeting 30 s each → mean `motion_rms` differs ≥3×; I2C error counter = 0
  - evidence: 20° prop → mean 20.00° (flat 1.32°, Δ 18.7°, spread 0.48°); empty chair 30 s → drift 0.07°, 0 disturbed windows; still 30 s → motion_rms 0.0022 vs fidget 30 s → 0.0808 (37× mean, 15× median); 0 I2C errors over 30k+ samples on the long cable (closes H1's open cable check)
  - watch: during fidgeting the pod rotated (tilt down to −5°); tape or tighten the clip before the demo
- [x] H3 KY-018 — issue #4 (done 2026-12-01)
  - deps: S2 · files: `firmware/src/node/main.cpp`, `firmware/src/node/config.h`, `tools/ldr_stats.py`
  - check: covered vs desk-lamp `ldr_raw` differ by >1000 counts; choose `LIGHT_OK_MIN` and write it to `firmware/src/node/config.h`
  - commands: flash from `firmware/` with `pio run -e node -t upload`, then from the repo root `~/.platformio/penv/bin/python tools/ldr_stats.py` (that Python has pyserial; close `pio device monitor` first). The firmware prints `mpu tilt=… rms=… n=… err=… ldr_raw=N light_ok=N wifi=N mqtt=N` about once a second, where `ldr_raw` is the mean of that window's reads (one per 20 ms) and `light_ok` is `ldr_raw >= LIGHT_OK_MIN`; it keeps printing without the MPU6050 or the broker (if WiFi is up but the broker does not answer, each MQTT retry can stall the loop up to 2 s). The tool asks you to cover the LDR fully, then to uncover it in normal room light with the desk lamp off, then to point the desk lamp at it, and keeps the `ldr_raw=` lines that arrive from 1.5 s to 11.5 s after each Enter (`--seconds N` changes the 10 s; the 1.5 s skips the node's window that straddles Enter). A background thread drains the port from open, so lines written while a prompt waits never count toward a phase; `lines=` should be about the capture seconds. It prints count/median/min/max per phase and ends in one line with `-> PASS` or `-> FAIL` (exit 0 / 2). PASS needs lamp median − covered median > 1000 and room min − covered max ≥ 50 counts, so ADC noise cannot put a covered reading on the threshold. Only on PASS it prints a suggested `LIGHT_OK_MIN` = (covered max + room min) // 2 + 1, so every covered reading reads `light_ok=0` and every room reading `light_ok=1`. If covered reads higher than lamp, the divider runs backwards: the LDR must go to 3V3 and the 10 kΩ to GND (§1.2). Exit 1 is an error, not a verdict: no `/dev/cu.usbmodem*` port, or no `ldr_raw=` line in a phase.
  - evidence (2026-12-01, ESP32-S3 on native USB `/dev/cu.usbmodem101`, main firmware, wiring as in §1.2): captured with `tools/serial_capture.py`, a fresh port per phase, because `ldr_stats.py` at 158a87b counted stale lines (fixed since). Covered n=11 median 1569 min 1505 max 1627; room light n=11 median 3120 min 3110 max 3149; desk lamp n=13 median 3413 min 3376 max 3461. Lamp − covered median = 1844 (> 1000); room min − covered max = 1483 (≥ 50). `LIGHT_OK_MIN` = (1627 + 3110) // 2 + 1 = 2369, written to `config.h`.
  - lessons: (1) Our module's on-board middle↔S resistor looks open. This is inferred, not a direct resistance reading of that resistor: S sat at the − rail, the middle pin read 0 V, readings were stuck at 0/4095, and the multimeter showed S↔− is the LDR. An external 10 kΩ from GPIO4 to GND replaces it. Check those voltages before trusting a KY-018. (2) Because S↔− is the LDR, a KY-018 wired by its printed labels (− to GND) would put the LDR on the GND side, so bright would read lower and `light_ok_int` would invert. This is inferred from the S↔− reading, not seen on a working module. The LDR goes to 3V3 and the resistor to GND. (3) Observed: `ldr_stats.py` at 158a87b got `lines=32` in a 10 s phase after a 2 min prompt, despite `reset_input_buffer()`. The likely cause is lines queued on the ESP32 side while the host was not reading, which a host-side reset cannot drop; a bench tool must keep draining the port or reopen it per phase.
- [x] H4 KY-003 Hall dock — issue #5 (done 2026-12-01)
  - deps: S2, H9 (or fallback cardboard dock) · files: `firmware/src/node/main.cpp`
  - do: magnet taped to phone case back; sensor under dock surface
  - check: 20 dock/lift cycles → serial shows exactly 20 `docked=1` and 20 `docked=0` transitions, no chatter (debounce 300 ms)
  - evidence (2026-12-01, ESP32-S3 on native USB `/dev/cu.usbmodem1101`, node firmware from M2 already on the board (not reflashed), laptop broker with the Compose stack; KY-003 S → GPIO18, middle `+` → 3V3, `−` → GND as in §1.2; magnet on the back of the phone case, sensor under a piece of cardboard as the fallback dock, H9 not built): the operator was asked to dock and lift the phone 20 times, holding ~2 s per position (host-stamped time between transitions: median 1.26 s, mean 1.74 s), then to move it away and keep still. Serial captured 150 s with a timestamped variant of `tools/serial_capture.py` (host seconds since port open), `mosquitto_sub -v -t desk/node/dock` on the laptop at the same time. Opening the port reset the ESP32 (one `rst:0x15` at t=0), `mqtt connected` at 2.04 s, `mqtt=1` and `err=0` on every later status line. Serial: 20 `docked=1` and 20 `docked=0`, strictly alternating 1,0,…,1,0; first at 17.00 s, last at 85.00 s; no `docked=` line in the 64 s from 85.00 s to the last line at 149.00 s. Host gaps between transitions 0.00–7.66 s; the shortest (59.00→59.13 s, and two lines both stamped 61.86 s) come from USB batching, since the host stamps lines per USB read; device-side the 300 ms debounce sets the floor (from the code, not measured). MQTT: 42 messages on `desk/node/dock`, 22 × `{"phone_docked_int":0}` and 20 × `{"phone_docked_int":1}`: two leading `0`s, then 20 × (`1`, `0`) in the same order as serial. The two leading `0`s fit the retained message delivered on subscribe and the node's publish on (re)connect after the port-open reset (inferred: the subscriber log has no timestamps). Closes M2's open dock-change line.
  - lessons: (1) The first two runs used a piece of iron, not a magnet. A Hall sensor needs a real magnet; check one by whether it lifts a paperclip. (2) The module's LED lights on detection by itself, without the ESP32. When the LED followed the magnet but serial showed no `docked=` change, the S wire to GPIO18 was wrong or loose; fixing the wire fixed it. (3) The A3144 on this module worked at 3.3 V although its datasheet minimum is 4.5 V (observed on this unit only). (4) The sensor responds to one magnet pole only (the A3144 is unipolar); if nothing happens, flip the magnet.
- [x] H5 KY-019 + fan rail `NEEDS-PURCHASE`(fan) — issue #6 (done 2026-12-01)
  - deps: S2 · files: `firmware/src/node/main.cpp`, `firmware/src/relay_test/main.cpp` (env `relay_test`)
  - do: module VCC+GND from FAN-RAIL, GND tied to ESP32 GND, S←GPIO5, fan + through COM–NO
  - check: GPIO5 HIGH → fan spins and COM–NO continuity; LOW → stops; 50 toggles at 1 Hz → ESP32 never resets (no boot banner in serial)
  - FALLBACK: USB gadget or no load; pass = relay click + module LED on HIGH, off on LOW, 50 toggles no reset
  - commands (from `firmware/`): `pio run -e relay_test -t upload`; `pio device monitor -b 115200`. The test holds GPIO5 HIGH for 15 s, then toggles it 50 times at 1 Hz.
  - fan: the USB fan has its own soft power button that resets whenever power is cut (no fan that starts on power-up was found), so the button has to be pressed after each relay ON. `relay_test` holds HIGH 15 s for that; in the full system a DROWSY fan stays ON ≥60 s (demo 10 s) and HEAT until <29.5 °C, so there is time to press it. The 50 toggles are judged by the click and the module LED, since the fan stops at the first LOW and does not restart.
  - evidence (2026-12-01, YD-ESP32-S3 N16R8, relay powered from the charger rail, flashed from a second computer because the laptop disk was full): operator confirmed fan spins during the 15 s hold after its button is pressed; 50 clicks with the module LED on for HIGH and off for LOW; one `BOOT` line only (no reset); with the relay off and the button pressed the fan stays off (fan on NO; first wiring had it on NC, found with the no-code test and moved). Serial log not pasted.
- [x] H6 HC-SR04 + divider `[HUMAN]` `NO-SLACK` (rubric #1, #4) — issue #7 (done 2026-11-30)
  - deps: S3 · files: `gateway/sensors.py`, `gateway/config.py`, `gateway/tests/test_sensors.py`
  - do: before wiring to BCM24, check the divider by eye: 1 kΩ (brown black red) from Echo to the node, 1 kΩ + 220 Ω (red red brown) from the node to GND, every leg pushed fully in. The node should sit at 5 × 1.22 / 2.22 ≈ 2.75 V. No multimeter was on hand, so the measured-voltage check was dropped (2026-11-30); the 1 kΩ in series limits the current into BCM24 to about 1 mA if a leg is loose
  - check: targets at 15/30/60/80 cm read within ±3 cm (median of 5); 1000 reads with no target → every call returns `None` in ≤35 ms, loop never hangs
  - targets (2026-11-30): 30 and 60 sit either side of `too_close_cm` (40), 60 is a seated distance, and 80 is the farthest the bench allows. The 90 cm `seated_max_cm` line is not a distance anyone sits at; H9 checks it with the real chair (empty chair → >90 or `None`). Replaces md's 30/60/100.
  - commands (from `gateway/`): `python sensors.py distance 15 30 60 80` (asks for each target in turn, then prints its 5 raw reads and their median); `python sensors.py empty` (1000 reads with nothing within 2 m, `--reads N` to change, N ≥ 1; prints how many reads pinged, the None count, the slowest call and the wall time, and fails unless every read pinged, so an Echo line stuck high cannot pass). Each ends in one line with `-> PASS` or `-> FAIL` (exit 0 / 2) and prints text only. On the laptop, `pytest` runs the same paths on gpiozero `MockFactory` pins with a fake HC-SR04.
  - design: `DistanceReader.read_cm()` sends one ping per call (10 µs trigger on BCM23) and times the echo on BCM24 from the pin's own edge ticks (lgpio alert timestamps on the Pi), so a busy vision thread cannot skew the width. It returns `None` when the echo is still high at the call (the last ping's no-target pulse has not ended; it neither pings nor waits), when no falling edge comes within 30 ms, when a fall has no rise, or at 2 m or more. Speed of sound 346 m/s (25 °C; at 31 °C a read is about 1% short). `read_cm()` never sleeps between pings: `median_cm(5)` starts each ping at least 60 ms after the last (the HC-SR04 cycle) and returns the median of the valid reads, or `None` unless a strict majority (3 of 5) is valid. One caller thread only: M3's desk_env thread. Not gpiozero's `DistanceSensor`: in 2.0.1 `max_distance` only scales the value and each ping waits a fixed 100 ms; the first `.distance` blocks until 9 pings have echoed (forever with no echo, or 0.0 = 0 cm with `partial=True`); and no-echo pings are dropped, so a dead echo keeps reporting the last distance.
  - evidence (2026-11-30, Pi 5 `pi-6733205721`, gpiozero 2.0.1 / lgpio 0.2.2.0, divider 1 kΩ / 1 kΩ + 220 Ω checked by eye, no multimeter): `python3 sensors.py distance 15 30 60 80` with the sensor held clear of the desk → `target 15 cm: reads 16.3 16.3 16.3 16.3 16.3 -> median 16.3`, `target 30 cm: reads 29.4 29.4 30.0 29.4 29.4 -> median 29.4`, `target 60 cm: reads 60.2 59.8 59.8 59.8 59.9 -> median 59.8`, `target 80 cm: reads 81.1 81.6 81.1 81.1 81.1 -> median 81.1`, `4/4 targets -> PASS` (worst error 1.3 cm). `python3 sensors.py empty` with the sensor held clear of the desk → `reads=1000 pinged=1000 none=1000 values=0 slowest_call_ms=30.2 wall_s=60.0 -> PASS`. Every read pinged, so this module's no-echo pulse ends within the 60 ms ping gap. Pointed along the desk, the same run read 44.8–45.2 cm 1000 times: the beam cone catches the desk or nearby objects, which matters for where the sensor sits on the stand (H9).
- [x] H7 KY-001 temperature `NO-SLACK` (rubric #1, #4) — issue #8 (done 2026-12-01)
  - deps: S3 · files: `/boot/firmware/config.txt` (`dtoverlay=w1-gpio-pi5,gpiopin=4`, then reboot), `gateway/sensors.py`, `gateway/tests/test_sensors.py`
  - check: `ls /sys/bus/w1/devices/28-*` exists; `sensors.py temp --reads 5` gives 5 of 5 readings at a plausible room temperature; 3 s poll thread does not change camera FPS by >1
  - change (2026-12-01): the plan also asked for a reading within ±1 °C of a reference thermometer. That comparison was dropped: no thermometer was on hand, and the 0 °C ice-bath stand-in needed a waterproof bag that was not available either. Phoovich agreed. Rubric #1 and #4 need the sensor to work, which the other two checks show
  - wiring: KY-001 `S` → pin 7 (BCM4), middle `+` → pin 1 (3.3 V), `−` → pin 9 (GND), with female-female jumpers straight onto the header. No breadboard and no external pull-up: the bus finds the sensor without one
  - commands (from `gateway/`): `python sensors.py temp --reads 5` (prints each reading; exit 2 on a missed read); `python sensors.py temp-fps` (one camera session: a 15 s warm-up window, then alternating 15 s windows with `main.py`'s own `temp_loop` thread off and on until 120 s are measured; alternating keeps the Pi's warm-up and throttling out of the difference; ends in one line with `-> PASS` or `-> FAIL`, exit 0 / 2, or 1 with no DS18B20 reading). On the laptop, `pytest` runs both with a fake w1 tree and, for `temp-fps`, a fake camera and clock.
  - evidence (2026-12-01, Pi 5 `pi-6733205721`, Camera Module 3): `ls /sys/bus/w1/devices/` → `28-5f0133943d76  w1_bus_master1`; `cat /sys/bus/w1/devices/28-*/temperature` → `25687` (25.687 °C). `python sensors.py temp --reads 5` → `28.562 28.500 28.250 28.062 27.937`, exit 0: 5 of 5 readings, falling because the sensor was still cooling after it was handled during wiring. `python sensors.py temp-fps` → `source=picam windows=4 off+4 on fps_off=30.02 fps_on=30.01 delta=-0.00 last_temp_c=25.437 -> PASS`. Every window ran 29.98–30.05 fps, the camera's 30 fps, so the vision loop kept every frame with the poll thread on. `~/IOT` on the Pi is not a git checkout, so this branch's `gateway/*.py` went over by scp (md5 `sensors.py` 4440b87b…, `main.py` cfc7e0e1…) after a backup to `~/gateway-backup-h7`
- [x] H8 Camera — issue #9 (done 2026-11-30)
  - deps: S3 · files: `gateway/vision.py` (the `picam` source, added in C1 #44)
  - check: the camera gives 640×480 frames at ≥25 fps raw for 10 s (no inference). The plan said OpenCV; for the CSI camera that means `picamera2`, see CAM-01 in §1.2
  - evidence: `rpicam-hello --list-cameras` → `0 : imx708 [4608x2592 10-bit RGGB]`. `picamera2` video configuration 640×480 `RGB888`, `FrameRate` 30, `capture_array()` in a loop for 10 s → `640x480x3, 30.0 fps over 10 s, mean pixel 158` (a lit image, not black) PASS. `cv2.VideoCapture(0)` on the same camera → `no frames read`. `vcgencmd get_throttled` → `0x0`
  - open: the +15° tilt on the 28 cm stand comes with H9
- [ ] H9 Desk structure (cardboard fallback, S4) `[HUMAN]` — issue #10
  - deps: none · files: none
  - do: base, 28 cm stand with camera +15° and HC-SR04 on top, phone dock over KY-003, chair cable route
  - check: seated user with laptop open in front → `dist_cm` <90; empty chair → >90 (with H6); face fully in frame from the seat
  - FALLBACK: cardboard; same check

### Phase C — CV/AI on RPi (days 2–4)

- [x] C1 MediaPipe EAR — issue #11 (done 2026-11-30)
  - deps: H8 · files: `gateway/vision.py`
  - check: ≥12 fps with YOLO off over 60 s; for one user, mean EAR open − mean EAR closed ≥ 0.08
  - commands (from `gateway/`): `python vision.py fps --seconds 60`; `python vision.py ear` (eyes open 10 s, close at the beep for 10 s). The fps half counts only on the Pi. The camera source is `CAMERA_SOURCE`: `picam` (the CSI Camera Module 3 through `picamera2`, default on the Pi), `0` (webcam, default elsewhere) or a video file.
  - evidence (EAR half, 2026-11-29, laptop webcam 640×480, one user): `python vision.py ear --show` → eyes open n=300/300 face frames, mean EAR 0.268 (sd 0.023); eyes closed n=300/300, mean 0.030 (sd 0.021); diff 0.237 (≥0.08) PASS. `pytest` 7 passed. The 12 EAR landmark indices match MediaPipe's own eye contours (`FaceLandmarksConnections`): p2/p6 and p3/p5 sit at the same position on the upper/lower lid.
  - evidence (fps half, 2026-11-30, Pi 5 `cedt-pi`, Camera Module 3, one user seated): `python vision.py fps --seconds 60` → `source=picam size=640x480 frames=1803 seconds=60.0 fps_mean=30.0 fps_std_1s=0.3 fps_min_1s=29 face_found=59.2% -> PASS`; `get_throttled` 0x0, 48.8 °C. 30 fps is the camera's frame rate, so the pipeline keeps up with every frame; a 10 s run with a face in 95% of frames also gave 30.1 fps. `--source 0` (`cv2.VideoCapture`) reads no frames from the CSI camera, hence the `picam` source.
  - open: face_found was 59% with the camera on the desk instead of the 28 cm stand at +15°; recheck framing once H9 is built.
- [x] C2 Head pitch + calibration + PERCLOS (done 2026-11-29) — issue #12
  - deps: C1 · files: `gateway/vision.py`; topic C3 in `gateway/topics.py` and `server/backend/app/topics.py`
  - do: solvePnP 6 landmarks; 5 s calibration → `EAR_open`, `pitch_neutral`; eyes closed when EAR < 0.25× `EAR_open` (pitch <15°; md said 0.75×, changed 2026-11-30) or < 0.15× (≥15°); `HEAD_DROP_DROWSY` (>35° for 3 s + low EAR); PERCLOS window 15 s (demo 10 s); `drowsy_int`=1 when PERCLOS > 0.30 (md line 239) or `HEAD_DROP_DROWSY`
  - check: on 3 recorded clips (eyes closed / reading down / looking straight) → `drowsy_int` = 1 / 0 / 0
  - commands (from `gateway/`): `python vision.py record closed|reading|straight` (7 s looking straight for calibration, then 25 s of the action; clips go to gitignored `eval/data/c2/` and are never committed; the prompts print to the terminal and beep, so it runs over SSH on the headless Pi, and `--show` adds a preview window on the laptop); `python vision.py drowsy` (checks the 15 s and the demo window; `--sweep` also prints other ratios and windows)
  - changes from md (operator, 2026-11-29, from the clips below): reading band 0.55× → 0.15×, because reading down gave EAR 0.26× `EAR_open` (p10 0.20×) and closed eyes 0.05×, so 0.55× called 87% of reading frames closed. Demo window 3 s → 10 s, because the reading clip read PERCLOS 0.60 in 3 s (the eyes drop before the head passes 15°), 0.36 in 5 s, 0.23 in 8 s and 0.18 in 10 s.
  - changes from md (operator, 2026-11-30, from the Pi camera run below): straight band 0.75× → 0.25×. Looking at a phone or the desk lowers the lids while the head stays under 15°, and 0.75× called those frames closed, so drowsy fired almost all the time on the Pi during the C3 and C4 checks.
  - design: `head_pitch_deg` is raw solvePnP pitch, positive = chin down; the backend subtracts its own `pitch_neutral` (§1.4b). Above 32° the 0.15× band still applies. Calibration needs 5 s of face frames with no face gap over 1 s. PERCLOS skips no-face frames, reads 0.0 until one full window has passed since calibration or since a frame gap over 1 s, and is not trusted while most window frames have no face. Landmarks that make solvePnP fail count as a no-face frame. A clip counts as `drowsy_int`=1 if any frame is 1. A clip that never calibrates, or ends less than one window after calibration, is invalid. The gateway calibrates on the first 5 s of face frames after start, and again after every `VisionPipeline.recalibrate()`, which drops the old `EAR_open` and `pitch_neutral`. M3 (#18) calls it on any message on topic C3 `desk/vision/calibrate` and ignores the payload. The backend sends C3 on Calibrate (`/api/calibrate`, M6 #21 and D3 #25), so the gateway and the backend take their baselines from the same upright 5 s and a new user never inherits the last user's.
  - evidence (2026-11-29, laptop webcam 640×480, one user, three 32 s clips at 15 fps): `python vision.py drowsy` → `window 15s = 1/0/0, window 10s = 1/0/0 (want 1/0/0) -> PASS`. Per clip, closed / reading / straight (same clips and settings, from the `--sweep` run): face 100% in each; `EAR_open` 0.234 / 0.260 / 0.227; pitch minus neutral, median −2.7° / +20.0° / −1.0°; EAR/`EAR_open` median 0.05 / 0.26 / 1.02; max PERCLOS 1.00 / 0.12 / 0.16 (15 s window) and 1.00 / 0.18 / 0.19 (10 s); the closed clip turns drowsy at 20.0 s with the 15 s window. After the review fixes (frame-gap and calibration-gap rules, invalid short clips, solvePnP errors) the same command on the same clips still gives `1/0/0` for both windows -> PASS. `pytest` 47 passed, and 50 after the 2026-11-30 review fixes (`recalibrate()`, `record` without `--show`, topic C3), which do not change how clips are scored.
  - evidence (Pi camera, 2026-11-30, Pi 5 with the CSI Camera Module 3 640×480 on the stand, one user, one sitting, 10 s demo window): a temporary script ran `VisionPipeline` through timed phases, recalibrating at the start, and logged every frame's EAR, pitch and closed decision (numbers only; frames streamed to a LAN page, never saved). Calibration `EAR_open` 0.315, `pitch_neutral` −1.9°. Face found in 100% of frames in every phase. With 0.75×, per phase straight / phone / desk / closed eyes: EAR/`EAR_open` median 0.98 / 0.81 / 0.38 / 0.12 (p10 0.96 / 0.59 / 0.30 / 0.09), pitch minus neutral median −2.4° / −4.4° / +16.0° / −1.9°, frames called closed 1% / 43% / 31% / 75%, max PERCLOS 0.02 / 0.59 / 0.66 / 0.90, drowsy frames 0% / 44% / 89% / 50%. The same frames replayed through `DrowsinessTracker` with other straight ratios (drowsy frames phone / desk, max PERCLOS desk, closed eyes drowsy after): 0.50× 0% / 39%, 0.40× 0% / 0% (0.28), 0.30× 0% / 0% (0.08), 0.25× 0% / 0% (0.03), closed eyes drowsy 6.0–6.1 s into their phase for every ratio; the eyes closed 2.5 s into it, so drowsy came 3.5–3.6 s after they closed. The closed phase reads 75% and not 100% because the eyes stayed open for its first seconds. With the 15 s window, same frames: at 0.25× phone and desk are 0% drowsy (max PERCLOS 0.01 / 0.02) and closed eyes turn drowsy 5.1 s after they close (max PERCLOS 0.59); at 0.75× phone is 25% and desk 100%. Head drop was not exercised: pitch minus neutral peaked at +19.1° (desk), under the 35° it needs.
  - evidence (Pi camera after the change, 2026-11-30, second sitting, same user and script, `main` `8daba4a` with 0.25× on the Pi, 10 s window): drowsy frames straight / phone / desk / closed eyes 0% / 0% / 0% / 38%, max PERCLOS 0.00 / 0.00 / 0.01 / 0.75; EAR/`EAR_open` median 1.00 / 0.58 / 0.40 / 0.11 (p10 0.99 / 0.46 / 0.33 / 0.07), pitch minus neutral median +0.2° / +9.8° / +13.9° / +1.0°. This sitting looked at the phone harder than the first (0.58× against 0.81×); the same frames replayed at 0.75× give phone 53% and desk 100% drowsy. The eyes closed 4.0 s into their phase and drowsy fired 3.5 s later (5.0 s with the 15 s window, by replay).
  - open:
    - The thresholds come from one user: the laptop clips (2026-11-29) and two Pi sittings (2026-11-30). E2 and E2b (#27, #28) measure them across members and reading-down clips.
    - The C2 clips (`eval/data/c2/`, gitignored) are not on the machine that made the 0.25× change, so `python vision.py drowsy` has not been rerun with it. By the clip numbers above, `1/0/0` should hold: the closed clip's EAR is 0.05× `EAR_open` (max PERCLOS 1.00), far under 0.25×, and a lower ratio only removes closed calls, so the reading and straight clips stay 0. Rerun it where the clips are.
    - With synthetic landmark noise (1–2 px), solvePnP sometimes flips to the mirror pose at 50° or more past neutral, which restarts the 3 s head-drop timer; PERCLOS still fires after one window. Check the noise on the Pi camera before changing the solver.
- [x] C3 Hall-gated YOLO11n (YOLOv8n until X13) — issue #13 (done 2026-11-30)
  - deps: C1, H4 (stub the gate with a keyboard toggle until M3) · files: `gateway/vision.py`
  - do: export `yolo11n` (X13; md and the issue say `yolov8n`) to NCNN imgsz=320 on laptop, copy to RPi; class 67; run only while `phone_docked_int==0`
  - check: phone in hand → conf>0.60 in ≥8/10 frames; fps logged both states (feeds E4)
  - commands: export on the laptop in any scratch folder, `uv run --with ultralytics --with ncnn --with pnnx yolo export model=yolo11n.pt format=ncnn imgsz=320`, then copy `yolo11n_ncnn_model/` to `gateway/models/` (gitignored) on the laptop and on the Pi. Check from `gateway/`: `python vision.py phone` (add `--show` for a preview window on the laptop, or `--web` on the headless Pi: it serves a LAN page on port 8080, `http://<pi>.local:8080/`, with the live annotated camera, `phone_conf`, fps, progress toward each minimum and Dock/Lift/Finish buttons that do what Enter and `q` do; frames are streamed, never saved, and the result line ends `| web preview on`). The phone starts docked; Enter toggles docked/lifted (the Hall stub until M3), `q` + Enter ends. Each state needs ≥10 s and ≥10 lifted frames; the 10 check frames come from the middles of 10 equal slices of the lifted frames, so lift once and hold steady. The input size is read from the export's `metadata.yaml`, and the result line names the model. Frames are never saved.
  - design: the gate is `VisionPipeline.phone_docked` (M3 sets it from `desk/node/dock`). The Pi runs the export with the `ncnn` Python runtime, never ultralytics. `phone_conf` is the top class-67 score in the frame with no floor and no NMS (only the best box is needed); each class score is its own sigmoid, so a candidate counts even when another class scores higher on it. The backend applies 0.30 / 0.60. `phone_conf`=0.0 and `yolo_active_int`=0 while docked. The model loads on the first lifted frame, so the C1/C2 commands do not need it.
  - changes from md (operator, 2026-11-29, from the runs below): YOLOv8n → YOLO11n, same imgsz 320; a little slower on the laptop (lifted fps 24.6 against 27.0–27.4), Pi cost still to measure (E4). YOLOv8n held a phone in hand at 0.30–0.60 (Gemini's band, not a confirm) at both 320 and 640; YOLO11n held it above 0.60.
  - evidence (laptop half, 2026-11-29, laptop webcam 640×480, one user, phone held at chest height with its back to the camera; numbers from `python vision.py phone --show`, which prints text only):

    | run | model, imgsz | light | lifted conf median | check frames >0.60 | fps docked / lifted |
    |---|---|---|---|---|---|
    | 1 | v8n, 320 | room | 0.09 (first pose, before the chest-height pose) | 3/10 FAIL | 28.9 / 27.0 |
    | 2 | v8n, 320 | room | 0.47 | 2/10 FAIL | 30.0 / 27.4 |
    | 3 | v8n, 640 | room | 0.47 | 1/10 FAIL | 29.4 / 12.7 |
    | 4 | 11n, 320 | brighter | 0.77 (p10 0.58, >0.60 in 88% of lifted frames) | 10/10 PASS | 29.4 / 24.6 |
    | 5 | v8n, 320 | same as 4 | 0.54 | 5/10 FAIL | 29.3 / 27.4 |

    Run 4 check frames: `0.83 0.87 0.73 0.61 0.70 0.78 0.73 0.78 0.84 0.65 -> >0.60 in 10/10 -> PASS`. Run 5 is the control for run 4's brighter light: light raised v8n from 0.47 to 0.54, the model change raised it to 0.77. The laptop webcam caps docked fps at about 30, so laptop fps says little about the YOLO cost; E4 numbers come from the Pi only. The ncnn decode in `vision.py` matches the ultralytics predictor on its `bus.jpg` sample to 4 decimals and to the pixel (person 0.8111, bus 0.8461 for YOLO11n at 320; also checked for v8n at 320 and 640). `pytest` 68 passed (after the code-review fixes).
  - evidence (Pi half, 2026-11-30, Pi 5 with the CSI Camera Module 3 at 640×480 (`picam`), one user; `python vision.py phone --web` over SSH, with the page open on another device, so lifted fps includes the page's JPEG encoding on another thread; logs on the Pi in `~/c3-web-run{1,3,4}.log`):

    | run | what happened | lifted conf median | check frames >0.60 | fps docked / lifted |
    |---|---|---|---|---|
    | 1 | camera aimed at the ceiling at the start; conf jumped between 0.00 and 0.79 | 0.29 | 1/10 FAIL | 30.0 / 24.6 |
    | 2 | no Lift press reached the check (a tab left open from run 1 had stopped polling; fixed) | – | no result | 30.0 / – |
    | 3 | Lift before the phone was in frame and the phone lowered before Finish; about 18 s steady at 0.65–0.84 between | 0.62 | 6/10 FAIL | 30.0 / 24.5 |
    | 4 | pose held before Lift, Finish pressed while still holding | 0.91 (p10 0.01, >0.60 in 87%) | 9/10 PASS | 30.0 / 23.9 |

    Run 4: `check frames: 0.00 0.91 0.93 0.93 0.94 0.91 0.92 0.91 0.93 0.86 -> >0.60 in 9/10 -> PASS`. Docked fps is the camera's 30 fps cap (`PicamCapture` asks for 30), not the pipeline's limit. Lifted fps 23.9–24.6 is with the web page on; E4 measures it again without `--web`. Before the Pi run, `cmd_phone` gave `picam` frames timestamp 0 and MediaPipe's VIDEO mode would reject the second frame; it now uses `is_camera()`. On the Pi, the test that runs the real export passes.
  - open:
    - The pass held a pose found while watching the page. Runs 1 and 3 show that a phone partly out of frame scores 0.00, so the camera aim on the stand matters; recheck it when the stand is final (M3 #18, E3 #29).
    - The pass needed a bright room. In dim light conf drops toward the Gemini band; record it as an E5 case (dark room).
    - README, `docs/report/focusdesk_plan.typ` and the `.mmd`/`.excalidraw` sources of diagrams 01 and 04 say YOLO11n. `docs/report/focusdesk_plan.pdf`, `01_architecture.png` and `04_data_flow.png` still say YOLOv8n until someone re-exports them (Typst with TH Sarabun New, Excalidraw); P1 slides must use the new name.
- [x] C4 Privacy crop + face blur (done 2026-11-29; the face is filled, not blurred, X14) — issue #14
  - deps: C2, C3 · files: `gateway/vision.py`
  - check: 20 saved crops → MediaPipe face detection finds 0 faces in 20/20
  - commands (from `gateway/`): `python vision.py crops` (add `--show` for a preview). YOLO stays on. After 3 s, hold the phone next to your face, close to the camera. Each frame with `phone_conf` ≥ 0.30, at most one every 0.5 s, gives one crop in gitignored `eval/data/c4/`, until 20. Then the command reads the 20 files back and counts faces with its own MediaPipe FaceDetector (`blaze_face_short_range.tflite`, float16 v1, MD5-checked on download, min score 0.3, below MediaPipe's 0.5 default). A crop the gate refuses is not saved and is counted as refused. Each run first deletes the `crop_*.jpg` files of the earlier run, and a file that cannot be read back counts as a crop with a face. As a control, it also counts faces in the same crops before redaction, in memory only. The run is invalid with fewer than 10 control faces, because then it never tested the redaction. It prints text only.
  - design: `VisionPipeline.privacy_crop()` returns the JPEG (quality 90) that M7 sends to `/api/verify-phone`, from the frame last passed to `process()`, or None while YOLO is off. The crop is the phone box plus 15% of its size per side. The faces to redact are the FaceLandmarker box of that frame (or of the last face frame within 1 s, for a phone that hides the face), plus every face the FaceDetector finds in the whole frame or in the crop area. Every face box grows by 25% per side to cover hair and ears, and is filled with one flat colour (X14). The redaction finds faces from score 0.2, lower than the check's 0.3, because a face can score 0.29 on the raw crop and 0.31 on its JPEG. Last comes a gate: the detector runs on the decoded JPEG, which is what Gemini gets; a face it still finds is filled and the crop is checked again, up to 2 more times, and if a face is still there, `privacy_crop()` returns None and nothing is sent. M7 decides when to send (the 0.30 to 0.60 band, every 1.5 s).
  - changes from md (2026-11-29, from a test on ultralytics' public `zidane.jpg` sample with 16 fake phone boxes around the faces, 12 of whose crops had a face): md says blur the face. A Gaussian blur with a kernel of half or all of the face size still let BlazeFace find a face in 2 of 16 crops, and pixelation in 1. A flat fill left 0. Keeping the phone box sharp where it overlaps a face let faces through in 7 to 10 of 16 crops, so the fill also covers the phone there. Running the detector on the crop area as well as the whole frame was needed: on the whole frame it missed a second, smaller face that it found in the crop.
  - evidence (2026-11-29, laptop webcam 640×480, one user, bright room, phone held beside the face close to the camera; `python vision.py crops --show`, text output only, the crops never opened by the agent):
    - Run 1, before the gate and with redaction from score 0.3: `saved 20/20 | unredacted crops with a face: 10/20 | saved crops with a face: 2/20 -> FAIL`.
    - Run 2, with the gate and redaction from 0.2: `C4 crops: ... redact_min_conf=0.2 check_min_conf=0.3 | saved 20/20 | unredacted crops with a face (in memory, never saved): 10/20 | refused, a face left after redaction, not sent: 0 | saved crops with a face: 0/20 (faces per crop: 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0) -> PASS (want 0/20)`.
    - The gate uses the same BlazeFace model as the check, so the gate's job is to make 0/20 hold for every crop that is sent. The control (10 of 20 crops had a face before redaction) and run 1 (18 of 20 clean before the gate existed) show what the redaction does on its own. On the public sample, the full path sends 0 of 16 crops with a face and refuses none. `pytest` 92 passed (after the code-review fixes, which did not change the redaction).
  - evidence (Pi camera, 2026-11-30, Pi 5 with the CSI Camera Module 3 640×480 on the stand, one user, phone held next to the face; `python vision.py crops --web --prep 30 --timeout 300` over SSH with the page open on another device; the crops stayed on the Pi): `C4 crops: host=pi-6733205721 model=yolo11n_ncnn_model imgsz=320 redact_min_conf=0.2 check_min_conf=0.3 | saved 20/20 | unredacted crops with a face (in memory, never saved): 12/20 | refused, a face left after redaction, not sent: 0 | saved crops with a face: 0/20 (faces per crop, ? = unreadable: 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0) -> PASS (want 0/20) | web preview on`. phone_conf of the 20 crops ranged 0.31–0.77. Before this run, `cmd_crops` gave `picam` frames timestamp 0, which MediaPipe's VIDEO mode rejects; #47 fixed it with `is_camera()`. On the Pi, `pytest` runs the real BlazeFace and YOLO11n tests and passes them.
  - open:
    - M7 (#22): build the pipeline with `face_detector=FaceDetector()` (and `phone=PhoneDetector()`), so a missing model fails at startup. After `process()`, call `pipe.privacy_crop()` when 0.30 ≤ `phone_conf` ≤ 0.60, at most every 1.5 s, and send nothing when it returns None.
    - A phone held in front of the face is covered by the fill, so Gemini cannot confirm that frame (YOLO-only). Record it as an E5 case.
    - A face that both FaceLandmarker and BlazeFace miss stays visible, and the check, which also uses BlazeFace, would miss it too.
    - One user, bright room, on the laptop webcam and on the Pi camera. Dim light and other members are E5 and E3 cases.
- [x] C5 Gemini verify + coach — issue #15 (done 2026-11-25)
  - deps: S2 (API key in `.env`) · files: `server/backend/app/gemini.py`
  - do: `gemini-3.6-flash` (md said `gemini-2.5-flash`; swapped in C5, see §1.7), JSON schema `{using_phone:bool, object_seen:str}`; coach prompt from session stats JSON (drowsy count, slouch %, mean `motion_rms`, mean temp); 5 s timeout
  - check: 10 sample crops → 10/10 parse against schema, p95 latency <5 s; coach fixture → non-empty Thai `coaching_summary`
  - evidence: `server/backend/scripts/gemini_check.py` live on `gemini-3.6-flash` (model swap, see §1.7): 10/10 synthetic crops (`tests/fixtures/crops/`, 5 phones + calculator, eraser, notebook, pencil case, ruler) parse as `desk/ai/verify` payloads, all 10 verdicts correct, latency min 1134 / p95 3186 ms; coach fixture `tests/fixtures/coach_session.json` → Thai `coaching_summary` in 1680 ms; offline `pytest tests/test_gemini.py` 11 passed (fake client)
  - API: `gemini.ai_verify(jpeg) -> AiVerify` (payload #5), `gemini.verify_phone(jpeg) -> PhoneVerdict`, `gemini.coach(stats) -> CoachSummary`; errors (no key, timeout, 429, bad JSON) raise, caller picks the fallback
  - note for M7: free-tier key = 5 requests/min per model; throttle `/api/verify-phone` (≥12 s between calls) or the YOLO 0.30–0.60 band will hit 429

### Phase M — MQTT, server, DB (days 3–4)

- [x] M1 Compose stack — issue #16 (done 2026-11-25)
  - deps: S2 · files: `server/docker-compose.yml`, `server/mosquitto/mosquitto.conf`
  - do: `cd server && docker compose --env-file ../.env up -d` (compose reads `${...}` from `../.env`)
  - check: `docker compose ps` all `running`; `mosquitto_pub -t t -m x` seen by `mosquitto_sub -t t`; `curl :8086/health` → `"status":"pass"`
  - evidence: fresh `down -v` + `up -d --wait` → mosquitto, influxdb, backend all `running (healthy)` (healthchecks added; backend waits for broker + influx healthy); `mosquitto_pub -t t -m x` → sub got `t x`, also via host port 1883; `curl :8086/health` → `"status":"pass"` v2.7.12; bucket `focusdesk_telemetry` created in org `focusdesk`; `curl :8000/api/health` → `{"status":"ok"}`
  - note: run every compose command as `docker compose --env-file ../.env ...` from `server/`, or `${INFLUX_*}` resolve blank (warnings only once the influx volume is set up)
- [x] M2 ESP32 MQTT — issue #17 (done 2026-12-01)
  - deps: M1, H2, H3, H4, H5 · files: `firmware/src/node/main.cpp`, `firmware/lib/fan_guard/*`, `firmware/test/test_fan_guard/test_main.cpp`
  - do: publish topics 1, 2, 6 (LWT); subscribe 3, 7, C1; implement local guard §1.4 in `lib/fan_guard` as a pure function of (cmd, cmd_age, seated, seated_age, gw_online, mqtt_connected)
  - unit check: `pio test -e native` passes cases: all good → HIGH; cmd 16 s old → LOW; seated 0 → LOW; gw offline → LOW; MQTT down → LOW
  - live check: `tools/mqtt_rate.py desk/node/posture_light 60` → 1.0±0.2 Hz; unplug ESP32 → `desk/node/status`=`offline` within 25 s
  - evidence: setup: ESP32-S3 on native USB with firmware from main 723eafd (`pio run -e node -t upload`), joined to the laptop hotspot "Phoovich"; the laptop (172.20.10.5) is the MQTT broker, running the Compose stack (mosquitto, influxdb, backend); no Raspberry Pi. MPU6050, KY-018 (+10k) and the relay were wired; KY-003 was not fitted. Unit check: `pio test -e native` → test_node_link, test_posture, test_fan_guard and test_debounce PASSED, 33 of 33 test cases. Rate check: `tools/mqtt_rate.py desk/node/posture_light 60` → 60 messages in 60 s, 1.00 Hz, gap min 0.857 s, max 1.132 s. LWT check: unplugged USB, then replugged; `desk/node/status` went `offline` 22.23 s after the last `posture_light` message (1796118996.774 → 1796119019.003) and `online` came back after the replug (1796119029.035). On connect, retained `desk/node/status` = `online` and retained `desk/node/dock` = `{"phone_docked_int":0}`; a sampled `desk/node/posture_light` payload is `{"chair_tilt_deg":-39.43,"motion_rms":0.0021,"ldr_raw":3149,"light_ok_int":1}`
  - relay: local fan guard (plan §1.4) on the bench, backend stopped; a laptop helper stood in for the Pi and backend, publishing `desk/gw/desk_env` and `desk/fan/cmd` every 3 s. The operator observed the relay (click and module LED). Fan command on and seated 1 → relay on. Seated 0 with the fan command still 1 → off immediately. `desk/gw/status` set to `offline` (retained) → off. All publishing stopped → off about 12 s later (the 15 s staleness timeout). `docker compose stop mosquitto` → off; after the broker restarted and the ESP32 reconnected (`mqtt=1`, `desk/node/status` `online`) → on again
  - closed (H4 #5, 2026-12-01): with KY-003 not fitted, GPIO18 is pulled up and reads not docked, so the dock-change publish with the real sensor was left to H4. H4 fitted the sensor: 20 `docked=1`/20 `docked=0` on serial and 20 × (`1`, `0`) on `desk/node/dock`, see H4 evidence
  - deviation: topic 2 goes out at QoS 0, not the QoS 1 in §1.3, because PubSubClient can only publish QoS 0. It stays retained. A QoS 0 message over TCP is lost only when the connection drops, and the node republishes the current dock state on every MQTT (re)connect, so the retained state heals as soon as the node is back
- [ ] M3 RPi MQTT + service — issue #18
  - deps: M1, H6, H7, C3 · files: `gateway/mqtt_io.py`, `gateway/main.py`, `gateway/systemd/focusdesk.service`
  - check: topic 3 at 0.5±0.1 Hz; lift phone → `yolo_active_int`=1 within 1 s of `desk/node/dock` change; reboot RPi → service back and publishing within 90 s
  - design: `python main.py` (from `gateway/`) runs the camera loop on the main thread (topic 4 about every 1 s; annotated JPEG every 1.5 s and a privacy crop when 0.30 ≤ `phone_conf` ≤ 0.60, tried at most every 1.5 s, through `BackendClient`), a desk_env thread (topic 3 on a 2 s deadline) and a DS18B20 thread (every 3 s). The threads share only the latest temperature (`Shared`, one lock). paho `connect_async` + `loop_start`: a broker that is down at boot only delays the first publish. A clean stop (SIGTERM) publishes `offline` itself, because a clean disconnect does not fire the LWT; a kill fires the LWT. A sensor that fails gives a null field and one log line per change.
  - partial (laptop, 2026-12-01, amqtt broker, synthetic video, mock GPIO, no backend): topic 3 0.500 Hz (gaps 1.99–2.01 s), topic 4 1.000 Hz, `online` retained on connect, retained `offline` after SIGTERM and after SIGKILL; `desk/node/dock` `{"phone_docked_int":0}` → `yolo_active_int`=1 in the next state 0.38 s later (YOLO11n NCNN export). Pending on the Pi: the real HC-SR04, DS18B20 and CSI camera, the 90 s reboot check, and a lift of a real phone
- [ ] M4 Ingest → InfluxDB — issue #19 (partial run 2026-11-25 with the fake publisher; real-device run pending M2 #17, M3 #18)
  - deps: M2, M3 · files: `server/backend/app/mqtt_ingest.py`, `influx_io.py`
  - check: after 5 min live, the md Flux query (with `posture_light.pitch_deg` → `chair_tilt_deg` and `slouch_int` read from `posture_state`) returns rows for every field in §1.5; influx logs contain no `field type conflict`
  - partial (fake publisher, 2026-11-25): `scripts/fake_publisher.py --duration 300 --malformed --jitter` (fake ESP32 + RPi, §1.3 payloads and rates) → backend wrote every message: posture_light 301, vision_state 301, desk_env 151 (+1 dock change → phone_docked_int 152), all with tag `session_id`; 6 malformed messages logged `skip …` and dropped, backend stayed healthy; `scripts/influx_check.py` → md Flux query returns rows, all 16 topic fields stored with the §1.5 type; influx logs 0 `field type conflict`
  - partial (stand-in points, 2026-11-25): posture_state and actuator_events have no topic: M5 (slouch, fan) and M7 (phone) write them via `influx_io.write_point`. For this check `influx_check.py --write-backend-samples` wrote one stand-in point each (`trigger_source=m4_check`) → all 21 §1.5 fields PASS. Re-run `influx_check.py` without that flag once M5 lands.
  - session_id: `sess_<UTC yyyymmdd_HHMMSS>` per backend start until M6 persists it
- [ ] M5 Fusion + fan cmd — issue #20
  - deps: M4 · files: `server/backend/app/fusion.py`, `tests/test_fusion.py`
  - unit check: `pytest server/backend/tests/test_fusion.py` covers AWAY, STALE, DROWSY+light, DROWSY+dark (OFF), HEAT seated, HEAT away (OFF) → all pass
  - slouch unit check: `pytest server/backend/tests/test_slouch.py` covers dist −15 cm + head +12° held 60 s → 1; same held 59 s → 0; dist −15 cm + head +2° (leaning in, head up) → 0; dist −5 cm + head +12° → 0; break 3 s → resets
  - slouch live check `[HUMAN]` (demo hold 5 s): calibrate upright, hunch forward → `posture_state.slouch_int`=1 within 6 s; sit up → 0 within 4 s; tune `SLOUCH_DIST_CM` here and record the value
  - live check `[HUMAN]`: stand up → fan OFF ≤2 s; `docker compose stop backend` → fan OFF ≤15 s; unplug RPi → fan OFF ≤25 s
  - unit checks pass (2026-11-28): `test_fusion.py` has the 6 cases above plus rule order, stale/missing inputs, LWT offline, drowsy hold and HEAT hysteresis; `test_slouch.py` has the 5 cases above (break 3 s → 0, 2 s bridged, and hunched again after a 2 s break keeps 1) plus threshold edges, missing readings and flicker at the threshold; `test_fusion_engine.py` runs Ingest + Fusion offline on the fake-publisher payloads (C1 payload, QoS 1, 5 s refresh, stale after 15 s, holds, no publish while disconnected, auto-calibration → `slouch_int` 1 after 5 s hunched, 0 after 3 s upright, head down while the Pi says `drowsy_int` 0 keeps the fan OFF, the HEAT latch survives a DROWSY spell, and no-face (null) seconds give no baseline and no slouch). Backend suite 168 passed after the 2026-11-30 follow-up (no-face null, HEAT latch); 165 passed, 0 skipped (2026-11-30, after the review fixes: slouch reset after a break > 3 s, not ≥ 3 s; backend head-drop rebuild removed)
  - partial (fake publisher, 2026-11-28): `bash server/backend/scripts/m5_e2e.sh` on Docker 27.4 (Windows, Git Bash), session `sess_20261128_160330`, 8 scenarios over 2 min. `desk/fan/cmd` (mosquitto_sub) refreshed every 5 s and followed every scenario: S1 drowsy + light → `DROWSY` on 1 s after the first reading, auto-baseline 5 s later (dist 53.4 cm, pitch 11.5°); S2 temp ~31 °C → `HEAT`; S3 hunched (dist 40 cm, head +13.5°) → fan `OFF`, `slouch_int` 1 5 s after the first hunched reading (dist_delta 13.4 cm); S4 upright → `slouch_int` 0 3 s after the last hunched reading; S5 seated 0 → `AWAY` in 1 s; S6 drowsy in the dark → `OFF`; S7 gw LWT offline → `STALE` in 1 s; S8 drowsy → `DROWSY`, then `docker compose stop backend` → `{"fan_on_int":0,"reason":"OFF"}` published 1 s later. Influx: 28 actuator_events (STALE 9, DROWSY 6, HEAT 3, OFF 8, AWAY 2), 88 posture_state (slouch_int 1 in 11); `influx_check.py` 20/21 §1.5 fields with the right type, only `phone_distraction_int` missing (M7 writes it); 0 `field type conflict`; backend log has no errors; pytest in the image 176 passed. Each scenario is a new publisher process that sends `offline` on exit, so every boundary shows ~1 s of `STALE` and resets the drowsy hold (covered by the unit tests instead)
  - pending: both `[HUMAN]` checks on the ESP32 (M2 #17, relay H5 #6) and the Pi (M3 #18)
- [x] M6 SQLite state — issue #21 (done 2026-11-30, ticked 2026-12-01 once M7 #67 merged)
  - deps: M5 · files: `server/backend/app/state.py`
  - check: calibrate, `docker compose restart backend`, `GET /api/state` returns same `session_id`, `ear_baseline`, `pitch_neutral`, `dist_baseline_cm`, `chair_tilt_neutral`
  - design: `app/state.py` `StateStore` keeps one row (the schema above) in `SETTINGS.sqlite_path` (`/data/state.db`, the `backend-data` volume). The first start makes `sess_<UTC yyyymmdd_HHMMSS>`; every later start reuses it (End Session, D3, will call `start_session()`). `attach()` gives fusion the stored baseline, so no auto-calibration after a restart, and stores every new one. `POST /api/calibrate` publishes C3 `desk/vision/calibrate` `{"session_id"}` (QoS 1, not retained) so the Pi recalibrates EAR and pitch (M3 subscribes), asks fusion for a fresh 5 s unbroken upright baseline (`Fusion.request_calibration()`, the same rule as the automatic one; the old baseline stays in use meanwhile), waits ≤15 s and answers with the stored state plus `calibrate_published`; 409 when no 5 s stretch arrives (not seated, or no distance / head pitch), keeping the old baseline. `GET /api/state` → `{session_id, ear_baseline, pitch_neutral, dist_baseline_cm, chair_tilt_neutral, updated_at, calibrated, calibrating}` (null baselines before the first calibration)
  - check passed (fake publisher, on top of M7 #67, 2026-11-30; #67 merged 2026-12-01): Compose stack + `fake_publisher.py --jitter --set desk_env.dist_cm=60`; `POST /api/calibrate` published `desk/vision/calibrate {"session_id": "sess_20261130_143844"}` at once and answered 200 after 6 s with dist_baseline_cm 60.0, pitch_neutral 11.58, chair_tilt_neutral 4.17, ear_baseline 0.173 (replacing the stored auto baseline 53.1 cm); `docker compose restart backend` → `GET /api/state` identical in all five check fields (log: `baseline (sqlite): dist=60.0 cm`, `session_id=sess_20261130_143844 ... baseline=stored`); the same session_id held over three backend starts; with the devices gone, Calibrate answered 409 after 15 s and kept the old baseline. Backend pytest 230 passed (15 new in `tests/test_state.py`, incl. a restart on a temporary SQLite file)
- [ ] M7 REST + WebSocket — issue #22
  - deps: M5, C4, C5 · files: `server/backend/app/api.py`, `main.py`; `gateway/vision.py` (POST frames every 1.5 s)
  - check: `curl -o f.jpg /api/latest-frame.jpg` → valid JPEG <3 s old; `POST /api/verify-phone` with crop → `desk/ai/verify` published; WS client on `/ws/live` gets ≥1 msg/s for 30 s; `/api/history?window=1h|24h|7d` → 200 each
  - design: frames and crops are multipart field `file`, JPEG only, ≤2 MB, kept in memory (never on disk). `/ws/live` sends one JSON snapshot every 0.5 s: `session` {session_id, status ACTIVE | PHONE_PAUSED | SESSION_PAUSED (AWAY) | NO_DATA}, `links` (node/gw LWT), `readings` (topics 1–4 as §1.3 + `age_s`), `posture_state` (calibrated, slouch_int, dist_delta_cm, chair_lean_deg), `fan` (last C1 decision), `phone`, `frame` {age_s}. Phone use (md policy table, rubric 8): YOLO `phone_conf` > 0.60 (held 3 s) or a Gemini `using_phone_int`=1 (held 15 s) → `PHONE_PAUSED`; docking ends it; `actuator_events.phone_distraction_int` (trigger_source yolo | gemini | none) on change and every 5 s. `/api/verify-phone`: one Gemini call at a time, ≥12 s apart (free tier 5/min), 30 s back-off after a Gemini 429; errors are HTTP, never a crash: 429 + `Retry-After` throttled or quota, 503 no key, 504 Gemini over 5 s, 502 other Gemini error or bad reply. `/api/history?window=1h|24h|7d[&session_id=]`: chart A/B series (perclos, temp_c, fan_on_int, phone_distraction_int, dist_delta_cm, head_pitch_deg, slouch_int) at 1m / 10m / 1h, all sessions unless `session_id` is given. Pi side: `gateway/backend_client.py` (one HTTP thread, newest-only slots, honours `Retry-After`) and `python vision.py stream --backend http://<laptop>:8000` until M3 wires `main.py`
  - partial (fake publisher + simulated Pi uploads, 2026-11-30): `scripts/m7_check.py` in the Compose stack: `latest-frame.jpg` 200 `image/jpeg`, valid SOI/EOI, `X-Frame-Age-S` 0.49 s and 0.39 s (<3) while a simulated Pi posted every 1.5 s (42 uploads, all 200); `/ws/live` 60 messages in 30 s (2.00/s, every 1 s bucket ≥2) with all four readings, `posture_state` calibrated, fan and phone; `/api/history` 1h / 24h / 7d → 200 in 25–50 ms with all 7 series. `verify-phone`: unit tests cover publish on `desk/ai/verify`, the 12 s throttle, 503/504/502/429; live, `gemini-3.6-flash` answered in 4.1 s and 1.6 s with a 40 s timeout but over 5 s on every call from the stack that day (6 calls) → 504 each, handled. `influx_check.py` now passes 21/21 §1.5 fields with no stand-in (`phone_distraction_int` from the phone tracker). Backend pytest 215 passed; gateway `tests/test_backend_client.py` 12 passed
  - partial (paid-tier key, `gemini-3.6-flash`, Compose stack, 2026-12-01): `POST /api/verify-phone` with fixture crops → `phone_1.jpg` `{"using_phone_int":1,"object_seen":"smartphone","latency_ms":1686}` (HTTP 1.71 s), `calculator.jpg` `{"using_phone_int":0,"object_seen":"calculator","latency_ms":2376}` (HTTP 2.40 s), both published on `desk/ai/verify` (mosquitto_sub, identical payloads) within 5 s
  - pending: `vision.py stream` on the Pi with real annotated frames and privacy crops (`latest-frame.jpg` from the real camera)

### Phase D — dashboard (days 4–5)

- [ ] D1 Real-time row — issue #23
  - deps: M7 · files: `server/web/index.html`, `app.js`
  - check (browser-driven, screenshot): live frame refreshes; cards POD_ONLINE/DESK_ONLINE, EAR/PERCLOS, slouch + `dist_delta_cm`, chair lean (`chair_lean_deg`) + fidget, temp, light, fan, dock update ≤2 s after a physical change
  - design: `server/web/` stays build-free (plan §1.7): `index.html` keeps one section per row (`#realtime` D1, `#controls` + `#coach` D3, `#history` D2) and loads `app.js` as an ES module; D1 is `js/live.js` (/ws/live with reconnect: 0.5 s doubling to 10 s, a 3 s silent link is dropped and retried), `js/realtime.js` (pure `viewModel()` + DOM row; every field may be null: no face → "no face", DS18B20 null → "sensor missing", readings > 15 s old greyed with their age, offline → row and header greyed) and `js/mock.js` (`?mock=1`: messages in the exact #67 shape over 10 scenarios; `&drop=N` takes the mock backend down 5 s every N s). The live frame is `/api/latest-frame.jpg?t=…`, preloaded off-screen every 1.5 s; `frame.age_s` > 5 s shows STALE
  - partial (mock + Compose stack with the fake publisher on the unmerged M7/M6 build, 2026-11-30): `node --test` 10 passed (#67 sample message renders, mock keys equal the #67 contract, all-null message, stale greying, reconnect/backoff/stall with fake timers); headless Chrome via `server/web/tests/browser_check.js` sampled every card once a second: mock 62 s (`?mock=1&drop=20`): every card and badge changed (eyes 30 distinct values, chair 46, temp 19, fan 5, dock 3, POD and DESK online/offline, LOW_LIGHT, no face), two mock outages → OFFLINE with backoff, then LIVE; real backend 88 s (`http://localhost:8000/`, fake publisher phases normal → HEAT → AWAY → phone lifted, a stand-in uploader posting a JPEG to `/api/upload-frame` every 1.5 s): 146 messages and 49 frames rendered, each phase visible 1–3 s after its publisher started (incl. ~2 s container start), `docker compose stop backend` → OFFLINE at the next sample, back LIVE 6 s after `start`. Screenshots in `docs/evidence/d1/`
  - pending: the check's "≤2 s after a physical change" on the real ESP32 + Pi (M2 #17, M3 #18), and M7 #67 merged
- [x] D2 Historical row — issue #24 (done 2026-12-01)
  - deps: M7 · files: `app.js`, `tools/seed_influx.py`
  - do: seed 7 days synthetic data under `session_id=seed`
  - check: 1h/24h/7d each render chart A (perclos + temp_c, fan/phone bands) and chart B (`dist_delta_cm` + `head_pitch_deg`, slouch band) with ≥1 point; screenshot each
  - design: `js/history.js` (row in `#history`) draws both charts with the Chart.js 4 + annotation plugin already in `index.html` on a linear ms axis (ticks HH:MM, `Mon 14:00` for 7d; no date adapter): lines break on a null value or a missing step (nights), fan / phone / slouch are box bands from runs of `_int` = 1. Window buttons 1h / 24h / 7d, session filter all / this session (`/ws/live` session_id) / seed; loading dims the charts, a failed call shows the error with Retry (and "history unavailable" in empty cards), an empty window says "no data in this window"; refresh every 60 s; only the newest request draws. `js/api.js` wraps fetch into `{ok, status, data | detail, retryAfterS}`. `?mock=1` answers from `mockHistory()` in the `/api/history` shape; `&history=empty|nulls|slow|fail|failonce`. `tools/seed_influx.py --clear` writes 7 days of study blocks (incl. the last hour) with drowsy dips, a heat cycle, slouch and phone episodes in all five §1.5 measurements via `influx_io.to_point`
  - evidence (2026-12-01, Compose stack from `main` + this branch, real `/api/history`): `seed_influx.py --clear` wrote 18 138 points (21 study blocks, 50.2 h over 7 days); headless Chrome (`server/web/tests/browser_check.js`) on `http://localhost:8000/`: 1h all sessions 224 points, 1h this session (`sess_20261130_143844`, fake publisher running) 8, seed 24h 200, seed 7d 276, every window with points in both charts and bands; mock: 1h / 24h / 7d, empty, null points, failed call → Retry → drawn. `node --test` 18 passed. Screenshots in `docs/evidence/d2/`
- [x] D3 Controls + coach card — issue #25 (done 2026-12-01)
  - deps: D1, C5 · files: `index.html`, `app.js`, `api.py`
  - check: Calibrate → baseline stored (M6 check); End Session → coach card shows Gemini text ≤10 s
  - design: `js/controls.js` fills `#controls` and `#coach`. Calibrate → `POST /api/calibrate` (M6) with a 6 s progress bar; 200 shows the new baseline (`/api/state` fields), 409 says "sit upright and still" and keeps the old baseline on screen. End Session needs a second click within 4 s, then `POST /api/end-session`: the backend reads the session's C5 stats from InfluxDB (`influx_io.session_stats`: duration, drowsy 0→1 edges, slouch %, mean motion_rms, mean temp_c), starts a new session in SQLite (fusion baseline cleared, the next 5 s upright or a Calibrate sets one) and asks `gemini.coach` with an 8 s timeout (`coach_timeout_s`, inside the check's 10 s). The answer is always 200 with `coaching_summary` or `coach_error` {status, detail, retry_after_s}: 409 no readings (Gemini not called), 429 busy / quota (Retry after 30 s, counted down), 502 bad reply, 503 no key, 504 slow; one coach call at a time. Retry sends `{"session_id": <the ended session>}`, which only re-runs the coach and never ends the new session. The card also shows the newest Gemini phone verdict from `/ws/live`, read-only: by design (C4, M7) only the Pi sends privacy crops to `/api/verify-phone`, so the dashboard has no verify button. `?mock=1&calib=409|fail&coach=slow|504|504once|429|503|502|nodata|endfail` demos every state; the mock coach text is marked `[MOCK, not from Gemini]`
  - partial (Compose stack + fake publisher, real Gemini, 2026-12-01): Calibrate → 200 in ~6 s, new baseline shown (55.4 cm); with no devices → 409 after 15 s, old baseline kept. End Session ended `sess_20261130_143844` and `sess_20261201_073909` for real (stats from InfluxDB, new sessions `sess_20261201_073909` / `sess_20261201_083646`, auto-baseline of the new session 6 s later), but **Gemini never returned the coach text**: first a 429 (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`, limit 20/day for `gemini-3.6-flash`, used up by the day's tests), after the daily reset two 504s at the 8 s timeout (8.3 s, Retry 8.2 s); the card showed each with its Retry rule. Mock: every control and state (progress, success, 409, loading, text, 504 → Retry → text, 429 countdown, 503, no readings, failed request). Backend pytest 248 passed (18 new: stats, coach errors, end / retry / 400 / 503); `node --test` 26 passed (8 new). Screenshots in `docs/evidence/d3/`
  - evidence (2026-12-01, paid-tier key, `gemini-3.6-flash`, Compose stack + fake publisher, headless Chrome on `http://localhost:8000/`): Calibrate → "Calibrated: new baseline stored"; End Session (second click) → session `sess_20261201_083646` ended (65 min, 1 drowsy episode, 0 % slouched, 31.2 °C), new session `sess_20261201_094141`, and the coach card showed Gemini's Thai text **3.1 s** after the click (≤10 s). Key check first: `gemini_check.py` twice = 22 calls 13 s apart, 0 errors, no 429 (above the free tier's 20/day), verify p95 4.6 s / 3.9 s, coach 2.4 s / 2.0 s. Screenshots `docs/evidence/d3/real_coach_text.png`, `real_coach_text_timing.png`, `real_calibrate_paid_key.png`

### Phase E — evaluation (days 4–6, recording starts day 2)

- [x] E1 CEW static baseline — issue #26 (done 2026-11-30)
  - deps: C1 · files: `eval/cew_eval.py`, `eval/results/cew.json`
  - check: json has n (all CEW images with a detected face), accuracy, precision, recall, F1, confusion matrix at fixed EAR 0.22; images with no face counted separately
  - evidence: `eval/cew_eval.py` (#57) on CEW `dataset_B_FacialImages` (1,192 closed + 1,231 open = 2,423 images) wrote `eval/results/cew.json`: n = 2,387 with a detected face, and 36 without one (32 closed, 4 open), counted separately. At the fixed EAR 0.22: accuracy 0.903, precision 0.836, recall 0.995, F1 0.909; confusion matrix rows actual closed / open = [1154, 6] / [226, 1001]. Counting the 32 no-face closed images as misses gives recall 0.968. The fixed threshold calls 226 of 1,227 open-eye faces closed, which is the case for C2's per-user calibration.
- [ ] E2 160 clips — issue #27
  - deps: C2 · files: `eval/labels/clips.csv`, `eval/clips_eval.py`, `eval/results/clips.json`
  - do: 4 members × (20 drowsy + 20 normal), labelled CSV `clip,member,label`
  - check: csv has 160 rows, 80/80 split; json has P/R/F1 per member and overall
- [ ] E2b reading-down hard negatives (from md; required, operator confirmed 2026-11-25) — issue #28
  - deps: C2 · files: same as E2
  - do: ≥20 clips (~15 s each) of members reading/writing with head down, eyes open, label `reading_down`
  - check: csv has ≥20 `reading_down` rows; json reports false-positive rate while reading down; one clip reused as a 9.2 success case
- [ ] E3 200 phone frames — issue #29
  - deps: C3, C5 · files: `eval/labels/phone.csv`, `eval/phone_eval.py`, `eval/results/phone.json`
  - do: include look-alikes (calculator, pencil case, notebook)
  - check: 200 rows; json has accuracy for YOLO-only and YOLO+Gemini, and Gemini call count
  - design: `eval/labels/phone.csv` is `frame,label,lookalike,yolo_conf`, one row per frame: `frame` = privacy crop in gitignored `eval/data/e3/` (blank when YOLO had no box or `privacy_crop()` refused it), `label` = phone | no_phone, `lookalike` = the object in hand for no_phone (blank for phone), `yolo_conf` = YOLO11n `phone_conf`. `eval/phone_eval.py` scores YOLO-only (phone if conf > 0.60) and YOLO + Gemini (> 0.60 phone, < 0.30 no phone, 0.30–0.60 Gemini on the crop; no crop or a Gemini failure after 2 retries → the YOLO-only answer, as the live system would) and writes `eval/results/phone.json`: accuracy, precision, recall, F1 and confusion matrix (phone positive) for both, false positives per look-alike, Gemini `call_count` (band frames the live system would send), requests, errors and latency p50/p95, and every frame's decision. Gemini requests are 13 s apart (free tier 5/min) and cached in `eval/data/e3/gemini_cache.jsonl`, so a resume costs nothing. Only privacy crops (faces filled and BlazeFace-gated, C4) are sent; no raw frame is saved or sent
  - commands: on the Pi, from `gateway/`, 8 runs of 25 rows (one row per second, YOLO on): `python vision.py e3 --label phone --n 25` four times (phone held as if in use: chest height, face height, low near the desk, dim light), then `python vision.py e3 --label no_phone --lookalike calculator --n 25`, the same with `--lookalike "pencil case"`, `--lookalike notebook` and `--lookalike none` (empty hands). Copy `eval/labels/phone.csv` and `eval/data/e3/` to the laptop (`scp -r cedt-pi:<repo on the Pi>/eval/data/e3 eval/data/`, same for `eval/labels/phone.csv`), then from `server/`: `docker compose --env-file ../.env run --rm --no-deps -v "$(cd .. && pwd):/repo" -w /repo backend python eval/phone_eval.py` (~25 min for ~100 band frames; run it in the background). Commit `phone.csv` and `phone.json`, never `eval/data/`
  - partial (harness only, synthetic fixture, 2026-11-30; not an E3 result): `eval/tests/test_phone_eval.py` 13 passed in the backend image (label checks, phone-positive metrics, band edges, cache resume, `--dry-run`, `--synthetic` cannot write `phone.json`). Live run on `eval/tests/fixtures/phone_synthetic.csv` (the 10 drawn C5 crops plus 2 blank rows, `yolo_conf` chosen by hand): 6 band crops, 18 Gemini requests 13 s apart, 0 verdicts (10 timeouts at 5 s, 2 × 503, 6 × 429), so every band frame fell back to YOLO-only, as designed. The same day a plain text prompt with a 30 s deadline got `504 DEADLINE_EXCEEDED` from Google, so the failures were the API's, not the harness's. `vision.py e3` is compile-checked only (no camera or NCNN model on the laptop)
  - pending: the 200 real rows (none exist yet: no `eval/data/` on the laptop; the 20 C4 crops on the Pi are unlabelled phone crops without their `phone_conf`), collected with the commands above, then `eval/phone_eval.py` once Gemini answers. A 200-row set needs about 100 band requests plus retries: check the key's per-day free-tier limit at ai.dev/rate-limit before the run
- [ ] E4 FPS benchmark — issue #30
  - deps: C3 · files: `eval/fps_bench.py`, `eval/results/fps.csv`
  - check: ≥60 s per state, mean±std for YOLO OFF (docked) vs ON (lifted); run `benchmark-checklist` before reporting (xlsx expects ~15 vs ~6; report measured)
- [x] E5 Failure footage — issue #31 (done 2026-12-01)
  - deps: C2, C3 · files: `eval/failures/`
  - check: 4 clips (glasses glare, dark room, side face >45°, phone under desk) each with the system's logged output
  - commands: record each take from `gateway/` with `vision.py record` (7 s looking straight to calibrate, a beep, then 25 s of the case; on the laptop a wrapper showed each case's own prompt), then from the repo root `python eval/failures/replay.py eval/data/e5/<case>.mp4` (add `--yolo` for the phone). The replay writes the per-frame log `eval/failures/<case>.csv` (committed) and `eval/data/e5/<case>_annotated.mp4` (gitignored, it shows a face). Its fps label follows the video clock, so replayed footage shows the clip's 15 fps.
  - evidence (2026-12-01, laptop webcam 640×480 at 15 fps, demo PERCLOS window 10 s; glare and dark from member A wearing glasses, the rest from member B, so the video shows only B):
    - glare (a phone torch on the lenses, eyes closed after the beep): face found 100%, but the closed eyes read EAR/`EAR_open` median 0.33 and only 54 of 367 frames fell under the 0.25 cutoff (for example EAR 0.083 = 0.28× at 20 s), so max PERCLOS 0.23 and drowsiness was missed.
    - dark (room light off at the beep, eyes closed): the screen kept the face lit and the camera raised its exposure, so the face was found in 96% of frames, but the closed eyes read 0.47× `EAR_open` (2 frames under 0.25), max PERCLOS 0.01, drowsiness missed. In the full system the KY-018 light gate keeps the fan off in the dark (§1.4).
    - turned (head turned past 45° to a profile, eyes closed): the face was found in 20 of 367 frames after the beep, so there was no EAR, PERCLOS stayed 0.00, and drowsiness was missed, with no false alarm.
    - phone (used under the desk, YOLO on in all 367 frames): phone_conf max 0.005, phone use missed. Worse, looking down at the phone with the head only about 9° down read as closed eyes (EAR/`EAR_open` median 0.22, under the 0.25 straight-head cutoff), so drowsy fired at 15.0 s with max PERCLOS 0.90: a false alarm that would switch the fan on.
    - success control (member B, eyes closed, head straight): drowsy at 15.0 s, max PERCLOS 1.00, EAR/`EAR_open` median 0.10. Member B's glare and dark takes were not valid tests (no reflection on the lenses, room still lit), so member A's results stand for those two cases.

### Phase P — presentation slides (days 5–7, parallel with V)

- [ ] P1 Slide deck — issue #32
  - deps: D1, D2, E1–E4 (numbers), diagrams in `docs/report/diagrams/` · files: `slides/` (deck source + exported `slides/focusdesk.pdf`)
  - do: one section per rubric 14.1–14.5, content from md "Part 4" edited for §2 changes; plus one slide per Part 1–3 so the video and deck tell the same story; MQTT slide states the purpose of every topic in §1.3 (rubric #10)
  - check: deck has a slide titled for each of 14.1, 14.2, 14.3, 14.4, 14.5; 14.1 names 2–3 SDGs (md: SDG 3.4, 4.4); 14.2 uses `docs/report/diagrams/01_architecture.png`; every number on a slide matches `eval/results/*`; PDF export opens
- [ ] P2 Submit slides `[HUMAN]` — issue #33
  - deps: P1
  - check: `slides/focusdesk.pdf` uploaded to myCourseVille before 2026-12-02 09:00

### Phase V — video (days 6–7)

- [x] V1 Shot list — issue #34 (done 2026-11-30)
  - deps: D3, E1–E4 · files: `video/shotlist.md`
  - do: md §เกณฑ์ 15 timeline, edited for X1–X3 (slouch shot = hunch toward the desk → distance drop + head tilt, no wearable; Hall dock + magnet; relay on ESP32)
  - check: table maps every rubric criterion 1–15 to ≥1 shot; demo-mode labels present (PERCLOS 10 s, slouch 5 s)
  - evidence: `video/shotlist.md` has 20 rows that total 290 s, and every rubric criterion from 1 to 15 is in at least one row. The on-screen labels for the PERCLOS window (10 s), the fan hold (10 s) and the slouch hold (5 s) match the constants in `gateway/vision.py`, `server/backend/app/fusion.py` and `server/backend/app/slouch.py`. Thai narration, one line per row, is in `video/narration_th.md`. D3 and E1–E4 were not done when V1 was written, so every row that needs them has a fallback shot.
- [ ] V2 Record + edit `[HUMAN]` — issue #35
  - deps: V1
  - check: `ffprobe` duration ≤ 300 s; uploaded to myCourseVille before 2026-12-02 09:00

## 5. Critical path

S3 → H6/H8 → C1 → C2 → C3 → M3 → M5 → D1 → V1 → V2, with P1 → P2 in parallel on days 5–7 (slides and video are both due 2026-12-02 09:00). Start E2 recording on day 2 (only needs a camera). Purchases (S4) are off the critical path because every one has a fallback.

## 6. Open questions for the operator

- Q1 resolved 2026-11-25: operator owns KY-001. H7 is the only temperature path.
- Q2 resolved by the rubric PDF: #3 needs ≥2 node sensors (have 3), #4 needs ≥2 gateway sensors (have exactly 2: HC-SR04 + KY-001). KY-001 is required, not optional.
- Q3 resolved 2026-11-25: keep E2b (required).
- Q4 resolved 2026-11-25: option A. Chair-back pod stays (tilt + fidget); slouch = HC-SR04 distance + head pitch (§1.4b). Nothing clipped to the user.
