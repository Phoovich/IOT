# Video shot list (V1)

The video is one cut of 290 s. The team films it on 1 Dec 2026 and uploads it to myCourseVille by 2 Dec 09:00 (UTC+7). Every rubric criterion from 1 to 15 has at least one row. The needs column names the plan steps that must work live before you film a row. If one of them is not live, film the fallback, and caption that footage with what it is, such as a bench check or simulated input from `fake_publisher.py`.

One team member plays the student in every desk shot. On the Pi, `python vision.py phone --web` (from `gateway/`) serves a LAN page with the annotated camera stream: EAR, head pitch, PERCLOS, DROWSY, the YOLO state, and fps. This file calls it the check page. Other scripts named below are in `server/backend/scripts/` unless a path is given.

## Timeline (290 s)

| # | time | shot | what is said | rubric criteria | needs | fallback |
|---|---|---|---|---|---|---|
| 1 | 0:00-0:10 | The video opens at the desk with no title. The student dozes over a book, hunches toward the laptop, then picks up the phone. The FocusDesk title card follows. | Studying alone, students doze off, hunch over the desk, and pick up the phone, and a study timer app detects none of it. | 14.1, 15 | H9 | Film at the bench setup. |
| 2 | 0:10-0:20 | Objectives slide: detect drowsiness, slouching, and phone use, turn on a fan, and log and coach each session. The same slide shows SDG 3.4 and SDG 4.4. | FocusDesk detects all three, turns on a fan when the student dozes, and coaches them after each session, for SDG targets 3.4 and 4.4. | 14.1 | P1 | A title card made in the video editor. |
| 3 | 0:20-0:35 | Show the architecture slide, then the input and output slide: five sensors and the camera in, and the fan, the dashboard, InfluxDB history, and the Gemini coach out. | An ESP32-S3 sensor node and a Raspberry Pi 5 gateway send MQTT messages to a laptop server that stores the data, decides when the fan runs, and serves the dashboard. | 14.2, 14.3, 15 | P1 | A Mermaid render of `docs/report/diagrams/01_architecture.mmd`, with its old labels fixed from the last table below. |
| 4 | 0:35-0:50 | Film close-ups with one caption per part: the ESP32-S3, the MPU6050 pod on the chair back (I2C `0x68`, 0.8 m cable), the KY-018, and the KY-003 under the phone dock. In an inset, the live values change as the student leans back, covers the KY-018, and lifts the phone. | The ESP32 reads an MPU6050 over I2C on the chair back, a KY-018 light sensor, and a KY-003 Hall sensor under the phone dock. | 1, 2, 3 | H3, H4, M2 | The H3 and H4 clips from the film-as-you-go table. |
| 5 | 0:50-1:05 | Film the Pi 5 on the 28 cm stand: the Camera Module 3 tilted +15°, the HC-SR04 on top with its 1 kΩ and 1.8 kΩ divider, and the DS18B20 on BCM4. In an inset, the live distance falls as the student leans in, next to the temperature. | The Pi reads an HC-SR04 for distance, a DS18B20 for room temperature, and frames from a Camera Module 3. | 1, 4, 6 | H6, H7, H9 | The H6 and H7 clips. |
| 6 | 1:05-1:20 | Split the screen between the desk and the dashboard's live frame with EAR, pitch, and PERCLOS. The student presses **Calibrate**, sits upright for 5 s, waits 10 s, then reads a book head down. PERCLOS stays under 0.30 and the fan stays off. Jump-cut the waits and show the PERCLOS window label. | A 5-second calibration records the student's open-eye EAR and neutral head angle, so reading with the head down does not count as closed eyes. | 6, 7.1, 9.2 | M3, M6, M7, D1, D3 | The check page, which calibrates when it starts. |
| 7 | 1:20-1:40 | The student closes their eyes. PERCLOS passes 0.30 and DROWSY shows on the frame. MQTT Explorer shows `desk/fan/cmd` as `{"fan_on_int":1,"reason":"DROWSY"}`, then cut to the KY-019 LED and the fan starting. Show the PERCLOS window and fan hold labels. | When the eyes are closed for more than 30 percent of the last 10 seconds, the Pi flags drowsiness and the backend turns on the fan through the ESP32 relay. | 5, 7.1, 8 | H5, M2, M3, M5 | DROWSY on the check page, then `fake_publisher.py --set vision_state.drowsy_int=1` with MQTT Explorer on `desk/fan/cmd`, then the H5 clip. |
| 8 | 1:40-1:50 | While the fan still runs from row 7, the student stands and walks away. `seated_int` goes to 0, `desk/fan/cmd` says `AWAY`, and the fan stops. Keep the fan hold label on screen. | The HC-SR04 reads more than 90 cm once the student stands up, and the fan turns off. | 4, 5, 11 | M2, M3, M5 | The M5 stand-up clip. |
| 9 | 1:50-2:05 | The student sits down again and hunches toward the laptop. On the dashboard, `dist_delta_cm` passes `SLOUCH_DIST_CM` (12 cm until M5 tunes it) and the head pitch rises, then the slouch card turns on. Show the slouch hold label. | A slouch shows as the chest moving toward the stand while the head tips down, with nothing clipped to the student. | 4, 7.1, 13 | M3, M5, D1 | The M5 slouch clip with the `fusion_check.py` output. |
| 10 | 2:05-2:20 | The student lifts the phone off the dock and MQTT Explorer shows `desk/node/dock` at 0. On the frame, the YOLO label turns on, a box marks the phone with `phone_conf` above 0.60, and the fps reading drops. | Lifting the phone off the Hall dock starts YOLO11n on the Pi, so the detector lowers the frame rate only while the phone is in hand. | 3, 7.1, 10 | H4, M2, M3 | The check page, with its **Lift** button in place of the dock. |
| 11 | 2:20-2:35 | The student holds a calculator, or the phone half hidden, until `phone_conf` sits between 0.30 and 0.60. Cut to a crop saved by `python vision.py crops`, with the face filled in one flat colour, then MQTT Explorer on `desk/ai/verify` with Gemini's verdict and `latency_ms`. | When YOLO is unsure, the Pi sends only a crop around the object, with every face filled in, and Gemini decides whether it shows a phone. | 7.2, 8, 10 | M7 | A live `gemini_check.py` run in place of `desk/ai/verify`. |
| 12 | 2:35-2:55 | Open MQTT Explorer, connected to the broker on the laptop. The `desk/` tree fills as messages arrive. Click `desk/node/posture_light`, `desk/node/dock`, `desk/gw/desk_env`, and `desk/vision/state` to show each payload update. Overlay topics 1 to 4 of the topic card. | The ESP32 publishes chair tilt, fidget level, and light every second and the dock state on change, while the Pi publishes distance and temperature every 2 seconds and the vision state every second. | 10 | M2, M3 | `fake_publisher.py` on the same topics at the same rates, in the same MQTT Explorer view. |
| 13 | 2:55-3:15 | Select `desk/fan/cmd` in MQTT Explorer as it refreshes every 5 s with its reason, then each other backend topic as it arrives. Cut to the M2 clip, where the ESP32 is unplugged and the retained `desk/node/status` turns `offline`. Overlay topics 5 to 7, C1, and C3 of the topic card. | The backend publishes the fan command, Gemini's verdicts, and calibration requests, and each device's status topic reports when it goes offline. | 10, 11 | M2, M5, M6, M7 | `fake_publisher.py --set gw_status=offline`, which makes the backend publish a `STALE` fan command. |
| 14 | 3:15-3:30 | In a terminal, `docker compose ps` lists mosquitto, influxdb, and backend as healthy, then the backend log shows the demo's `fan ON DROWSY` and `slouch_int=1` lines. The InfluxDB Data Explorer (`http://localhost:8086`) then runs the Flux query with `toFloat()` before `union()` and returns rows for this session. | On the laptop, Docker runs Mosquitto, a FastAPI backend that checks every message and applies the fan and slouch rules each second, and InfluxDB, which stores every reading by session. | 11, 12 | M4, M5 | The same screens with `fake_publisher.py` feeding the stack, and the `influx_check.py` output. |
| 15 | 3:30-3:50 | Show the dashboard's live row: camera frame, POD and DESK badges, EAR and PERCLOS, slouch and `dist_delta_cm`, chair lean and fidget, temperature, light, fan, and dock, each changing as the student moves. Then show the history charts for 1h, 24h, and 7d with fan, phone, and slouch bands. Caption the 7d view as seeded data. | The dashboard shows every sensor and the camera live, and charts the last hour, day, or week from InfluxDB. | 12, 13 | M7, D1, D2 | `fake_publisher.py` feeding the dashboard. With no dashboard, MQTT Explorer for live values and InfluxDB Data Explorer graphs for history. |
| 16 | 3:50-4:00 | The student presses **End Session** and the coach card fills with Gemini's summary of the session in Thai. | When the session ends, Gemini turns the session statistics into advice in Thai. | 7.2, 13 | D3 | The C5 coach output from `gemini_check.py`. |
| 17 | 4:00-4:15 | Show the results slide: Pi fps with YOLO off and on (E4), CEW accuracy at a fixed EAR of 0.22 (E1), precision, recall, and F1 on the team's clips with the reading-down false-positive rate (E2, E2b), and phone accuracy for YOLO alone and YOLO with Gemini (E3). | We measured the Pi's frame rate with YOLO off and on, and accuracy on a public eye dataset, our own clips, and phone frames. | 9.1 | E1, E2, E2b, E3, E4, P1 | `eval/results/cew.json` for E1, and the Pi fps from the C1 and C3 evidence in the plan, captioned as bench numbers. |
| 18 | 4:15-4:30 | Split the screen into success and failure columns. Success shows closed eyes giving DROWSY, reading down giving nothing, and Gemini rejecting a calculator. Failure shows glasses glare, a dark room, a face turned past 45°, and a phone under the desk, each with the system's logged output. | Glasses glare, a face turned away, and a phone under the desk still cause misses, and in a dark room the light sensor keeps the fan off. | 9.2 | E2b, E3, E5 | Success shots from rows 6, 7, and 11, and the E5 clips from the film-as-you-go table. |
| 19 | 4:30-4:40 | Show the strengths and limits slide, then the comparison table: FocusDesk against Seeing Machines DMS, Upright Go, and the Forest app. | Of the four, only FocusDesk covers drowsiness, slouching, and phone use together, but it needs good light and a face toward the camera. | 14.4, 14.5 | P1 | The md 14.5 comparison table, corrected for X1 and X2, as a title card. |
| 20 | 4:40-4:50 | Back at the desk, the student studies upright with the phone docked, the fan off, and no alerts on the dashboard. An end card follows with the project name, group number, and members. | FocusDesk reads five sensors and a camera at one desk, decides when the fan runs, and keeps every session in InfluxDB. | 15 | H9, D1 | The bench setup and the end card. |

The rows add up to 290 s, which leaves 10 s for titles and transitions. V2 checks the final cut with `ffprobe` (300 s or less).

## Label every shortened timer

`DEMO_MODE=1` shortens three timers in the gateway and the backend. Show each label whenever its timer acts, with the production value beside it. The values come from the code at this commit.

| timer | on-screen label | rows | constants |
|---|---|---|---|
| PERCLOS window | DEMO MODE: PERCLOS window 10 s (production 15 s) | 6, 7 | `PERCLOS_WINDOW_S_DEMO`, `PERCLOS_WINDOW_S` in `gateway/vision.py` |
| fan hold | DEMO MODE: fan stays on 10 s after drowsiness (production 60 s) | 7, 8 | `DROWSY_HOLD_S_DEMO`, `DROWSY_HOLD_S` in `server/backend/app/fusion.py` |
| slouch hold | DEMO MODE: slouch after 5 s (production 60 s) | 9 | `HOLD_S_DEMO`, `HOLD_S` in `server/backend/app/slouch.py` |

The 5 s calibration and the 3 s head-drop timer are the same in both modes, so they get no label.

## Topic card for criterion 10

Show this card during rows 12 and 13. It states the purpose of each topic, as criterion 10 asks. The names match plan §1.3 and the three `topics` files.

| # | topic | publisher | subscribers | purpose |
|---|---|---|---|---|
| 1 | `desk/node/posture_light` | ESP32 | backend | Chair tilt, fidget level, and room light, every second |
| 2 | `desk/node/dock` | ESP32 | Pi, backend | Phone docked or lifted. A lift starts YOLO on the Pi |
| 3 | `desk/gw/desk_env` | Pi | backend, ESP32 | Distance, the seated and too-close flags, and room temperature, every 2 s |
| 4 | `desk/vision/state` | Pi | backend | EAR, head pitch, PERCLOS, the drowsy flag, phone score, and fps, about every second |
| 5 | `desk/ai/verify` | backend | Pi, logger | Gemini's verdict on an unclear phone crop |
| 6 | `desk/node/status` | ESP32 LWT | backend | ESP32 online or offline. Offline stops the fan |
| 7 | `desk/gw/status` | Pi LWT | backend, ESP32 | Pi online or offline. Offline stops the fan |
| C1 | `desk/fan/cmd` | backend | ESP32 | Fan on or off with its reason, on change and every 5 s |
| C3 | `desk/vision/calibrate` | backend | Pi | Start a new 5 s calibration when the student presses **Calibrate** |

Plan §1.3 also names C2 `desk/vision/light_gate`. No code publishes or reads it yet, so the card leaves it out, as the slides do. The backend checks the light itself before it turns the fan on.

## Film as you go

Film each bench and live check on 1 Dec as it passes, with the reading in the same shot. Each clip backs up a row, so the final take does not depend on one perfect run.

| check | film this | backs up row |
|---|---|---|
| H3 | Cover the KY-018, then light it with the desk lamp, with `ldr_raw` on the serial monitor | 4 |
| H4 | Dock and lift the phone twice over the KY-003, with `docked=1` and `docked=0` on the serial monitor | 4, 10 |
| H5 | Film the fan and the relay LED as GPIO5 goes HIGH and LOW, then a few seconds of the 1 Hz toggle run | 7 |
| H6 | Film the multimeter on the divider node (expect 3.21 V), then targets at 30, 60, and 100 cm with their readings | 5 |
| H7 | Run `ls /sys/bus/w1/devices/28-*`. Then run `python sensors.py temp --reads 5` from `gateway/` and hold the sensor between two fingers, so the film shows `temp_c` climb | 5 |
| M2 | Keep MQTT Explorer in frame while `tools/mqtt_rate.py desk/node/posture_light 60` runs, then unplug the ESP32 until `desk/node/status` reads `offline` | 12, 13 |
| M3 | Keep MQTT Explorer in frame as the phone leaves the dock (`desk/node/dock` 0, then `yolo_active_int` 1), then reboot the Pi and film until the service publishes again | 10, 12 |
| M5 fan off | With the fan on, film three clips: stand up (off within 2 s), run `docker compose stop backend` (off within 15 s), and unplug the Pi (off within 25 s) | 8, 19 |
| M5 slouch | Calibrate upright, hunch until `slouch_int` is 1, sit up until it is 0, then show the `fusion_check.py` output | 9 |
| E5 | Film glasses glare, a dark room, a face turned past 45°, and a phone under the desk, each on the check page | 18 |

## Check before the final take

Go through these items right before you record.

- [ ] Set `DEMO_MODE=1` in the laptop's `.env` and in the Pi's `/home/asanee/IOT/.env`. The gateway and the backend both default to 1, so check that neither file sets 0. The backend log prints `demo=True` when it starts.
- [ ] Check the addresses from plan S3: the laptop broker at 172.20.10.4 and the Pi at 172.20.10.2, on the `Phoovich` hotspot with **Maximize Compatibility** on. DHCP can change them, so recheck with `ipconfig getifaddr en0` and `ssh cedt-pi hostname -I`. If the laptop's address changed, set `MQTT_HOST` and `BACKEND_URL` in the Pi's `.env` and `MQTT_HOST` in `firmware/src/node/secrets.h`, then reflash the ESP32 with `pio run -e node -t upload`.
- [ ] Dock the phone on the KY-003, so YOLO is off when the take starts.
- [ ] Turn on the room light and check that `light_ok_int` is 1. In the dark, a drowsy reading cannot turn the fan on.
- [ ] Check that `temp_c` is under 29.5 °C. A warmer room keeps the fan on for `HEAT` before the drowsy scene.
- [ ] Calibrate before the drowsy and slouch scenes. Press **Calibrate** and sit upright, eyes open and face in frame, for 5 s. Without D3 and M6, restart the backend (`docker compose --env-file ../.env restart backend` in `server/`) and publish any message on `desk/vision/calibrate` from MQTT Explorer instead. Start the reading and drowsy scenes 10 s or more after calibration ends, because PERCLOS reads 0 until one full window has passed.
- [ ] Wait one minute between takes of row 11. The free-tier Gemini key allows 5 requests per minute (C5).

## Use the built design in narration

The Thai timeline in `docs/idea_b_v2_focusdesk.md` (lines 164 to 176) and the diagram sources describe the first design. Use the built design from plan §2 in narration, captions, and slides.

| old wording | built design | plan |
|---|---|---|
| ESP32 DevKit V1 in a wireless collar pod | ESP32-S3 on the desk, MPU6050 in a pod clipped to the chair back | X1, X12 |
| slouch is pod tilt over 20°, logged as `SLOUCH_ALERT` | `slouch_int` 1 when the chest is `SLOUCH_DIST_CM` (12 cm) closer to the stand and the head 10° down, held 5 s in demo mode | §1.4b |
| KY-032 IR phone dock on the Pi | KY-003 Hall sensor on the ESP32, magnet on the phone case | X2 |
| relay and local override on the Pi | KY-019 relay on ESP32 GPIO5, with the ESP32 local guard | X3 |
| Raspberry Pi 4 | Raspberry Pi 5 | X11 |
| webcam (diagram 01) | Camera Module 3 on the CSI port | §1.2 |
| YOLOv8n | YOLO11n | X13 |
| face blur before Gemini | every face filled with one flat colour | X14 |
| Gemini 2.5 Flash | `gemini-3.6-flash` | §1.7 |
| PERCLOS demo window 3 s | 10 s | C2 |
| 60 clips and 60 to 80 phone frames | 160 clips, 20 or more reading-down clips, and 200 phone frames | X6, E2b |
