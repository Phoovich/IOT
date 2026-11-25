# Idea B v2 — FocusDesk: โต๊ะอ่านหนังสืออัจฉริยะตรวจจับอาการง่วง นั่งหลังค่อม และการใช้มือถือด้วย AI

**รายวิชา:** 2110575 IoT Systems and Digital Solutions (2026/1)

**กำหนดส่งงาน:** วันที่ 2 ธันวาคม 2026 เวลา 09:00 น. (myCourseVille)

**สถานะการออกแบบ:** พิมพ์เขียวพร้อมสร้างจริง (Production-Ready Blueprint v2) — ปิดครบทุกจุดเสี่ยงเชิงกลไก สรีรศาสตร์ ไฟฟ้า CV และฐานข้อมูลจากรายงานประเมิน v1 โดยแยก **พ็อดติดปกเสื้อ/ไหล่แบบไร้สาย (`MCU-03` ESP32)** ออกจาก **แท่นโต๊ะอัจฉริยะ (`MCU-01` Raspberry Pi 4)** ใช้เซนเซอร์ทั้ง 5 ชนิดและ `KY-019` Relay จากชุด 45-in-1 ครบ $100\%$ เพื่อมุ่งเก็บคะแนนระดับ 24–25 / 25

---

## บทสรุปผู้บริหารและภาพรวมโปรเจกต์ (Part 4: เกณฑ์ข้อ 14–15 — 7 คะแนน)

### เกณฑ์ 14.1: วัตถุประสงค์ของโปรเจกต์และความสอดคล้องกับ SDGs (1 คะแนน)

**ที่มาและความสำคัญของปัญหา (Problem Statement):**

นิสิตและคนทำงานจำนวนมากประสบปัญหา **ง่วงซึมระหว่างอ่านหนังสือ นั่งหลังค่อมก้มตัวจนปวดหลัง-คอเรื้อรัง และเผลอหยิบสมาร์ตโฟนขึ้นมาไถจนเสียสมาธิ** แอปพลิเคชันจับเวลาอ่านหนังสือทั่วไปไม่สามารถรับรู้พฤติกรรมทางกายภาพ (อาการหลับใน มุมก้มหลัง หรือความร้อนในห้อง) และไม่สามารถตอบสนองทางกายภาพเพื่อช่วยให้ผู้เรียนตื่นตัวได้

**วัตถุประสงค์ของโปรเจกต์ (Project Objectives):**

1. สร้างระบบโต๊ะอ่านหนังสืออัจฉริยะแบบพกพาที่แยก **พ็อดไร้สายหนีบปกเสื้อ/ไหล่ (`MCU-03` ESP32)** สำหรับวัดมุมก้มหลังค่อมจริง (`MPU6050`) และวัดความสว่างระดับใบหน้า/หนังสือ (`KY-018` LDR) ออกจาก **ชุดแท่นโต๊ะอัจฉริยะ (`MCU-01` RPi 4)** โดยไม่มีสายไฟล่ามเก้าอี้ให้เกะกะหรือดึงรั้งเวลาลุกเดินออก

2. ผสาน **MediaPipe Face Mesh (Personalized EAR + 3D Head Pitch Compensation)** เพื่อแยกอาการง่วงจริงออกจากการก้มหน้าอ่านหนังสือตามปกติ ร่วมกับ **IR-Gated YOLOv8n (`KY-032` แท่นวางมือถือไร้แม่เหล็ก)** และ **Google Gemini Vision API** (ครอปเฉพาะกรอบวัตถุ + เบลอใบหน้าเพื่อความเป็นส่วนตัว) สำหรับตรวจสอบเฟรมมือถือที่ก้ำกึ่ง

3. ควบคุม **พัดลม DC $5\text{ V}$ ผ่าน `KY-019` Relay** แบบ 2 เงื่อนไข (เชิงรับเมื่อตาปรือ/คอตก และเชิงรุกเมื่ออุณหภูมิห้องเกิน $30^\circ\text{C}$ จาก `KY-001` DS18B20) พร้อม Local Auto-Off เมื่อผู้เรียนลุกจากโต๊ะ (`HC-SR04` ติดตั้งสูงเหนือระดับหนังสือ) และรายงานผลผ่าน Custom Web Dashboard ทั้งแบบเรียลไทม์และย้อนหลัง

**ความสอดคล้องกับเป้าหมายการพัฒนาที่ยั่งยืน (UN SDGs — 2 เป้าหมายที่ตรงสเกลจริง):**

* **SDG 3 (สุขภาพและความเป็นอยู่ที่ดี — เป้าหมายย่อย 3.4):** ลดความเสี่ยงอาการออฟฟิศซินโดรม ปวดหลัง-คอ และภาวะตาล้าจากการนั่งหลังค่อม ก้มหน้าชิดจอ หรืออ่านหนังสือในที่แสงน้อย

* **SDG 4 (การศึกษาที่มีคุณภาพ — เป้าหมายย่อย 4.4):** ยกระดับประสิทธิภาพและสมาธิในการเรียนรู้ด้วยตนเองของนิสิตผ่านการลดสิ่งรบกวนและอาการง่วงซึม

---

### เกณฑ์ 14.2: คำอธิบายและบทวิเคราะห์สถาปัตยกรรมระบบ (1 คะแนน)

```text
+------------------------------------------------------+    +------------------------------------------------------------+
| WIRELESS WEARABLE NODE: MCU-03 (ESP32 DevKit V1)     |    | ELEVATED DESK GATEWAY: MCU-01 (Raspberry Pi 4 4GB)         |
| [Clip-on Collar/Shoulder Pod — Pocket 5V Power Bank] |    | [A3 Desk Base + 28cm Tall Stand — 5V/3A Wall PSU]          |
| *ZERO WIRES TETHERED TO DESK -> Walk away freely!*   |    | - CAM-01: USB Webcam / RPi Cam V2 (640x480, +15 deg tilt)  |
| - SEN-A: MPU6050 / GY-521 (I2C 0x68, 100kHz, 5cm)    |    |   -> MediaPipe Face Mesh (Personalized EAR + 3D Head Pitch)|
|   *VCC=5V->LDO 3.3V; Wire.setTimeOut(50)*            |    |   -> Local IR-Gated YOLOv8n NCNN (imgsz=320, "cell phone") |
|   -> Measures TRUE forward slouch pitch (>20 deg)    |    |   -> Crops bbox + Blurs face before Gemini Vision check!   |
| - SEN-B: KY-018 LDR (AO -> ADC1 GPIO 34, 3.3V)       |    | - SEN-C: HC-SR04 Ultrasonic (Mounted 28cm HIGH on stand!)  |
|   *Front-facing on pod -> reads light at face plane* |    |   *Echo via 1k/1.8k Ohm Divider (3.21V) + 30ms Timeout*    |
|   -> Gates drowsiness CV if room too dark            |    |   -> Clear line-of-sight ABOVE laptops/books (>90/<40 cm)  |
| - MQTT LWT: desk/node/status = "offline"             |    | - SEN-D: KY-032 IR Obstacle Phone Dock (BCM 17, 3.3V)      |
|                                                      |    |   *No magnet needed -> instant local YOLO gate on RPi 4!*  |
| (JUSTIFIES ESP32: WIRELESS WEARABLE + 12-bit ADC1)   |    | - SEN-E: KY-001 DS18B20 (BCM 4, Kernel w1-gpio, 3.3V)      |
|                                                      |    |   *Zero Linux bit-banging errors! Ambient >30C -> Fan ON*  |
|                                                      |    | - MQTT LWT: desk/gw/status = "offline"                     |
|                                                      |    | [Dedicated 5V/2A Wall Adapter — NO MB102 / NO Auto-Sleep]  |
|                                                      |    | - ACT-01: 5V USB Brushless Fan via KY-019 (BCM 25, COM-NO) |
|                                                      |    |   *LOCAL SAFETY OVERRIDE: seated==0 ALWAYS forces Fan OFF* |
+-------------------------+----------------------------+    +-------+----------------------+----------------------+------+
                          |                                         |                      |                      ^
      MQTT Topics 1 & 5   |                   MQTT Topics 2, 3 & 6  |           HTTP POST  |     MQTT Cmd & Gate  |
 (posture_light, status)  |             (desk_env, vision, gw_stat) |(/upload-frame &      |  (fan/cmd,light_gate)|
                          v                                         v /verify-phone)       |                      |
      +------------------------------------------------------------------------------------+----------------------+------+
      |                        ON-PREMISE DOCKER HOST (Laptop on 2.4GHz Phone Hotspot)     |                             |
      |                                                                                    |                             |
      |   +--------------------------------------------------------------------------------+-------------------------+   |
      |   |                         MQTT BROKER: Eclipse Mosquitto (Port 1883)             |                         |   |
      |   +------------------------------------------------+-------------------------------+-------------------------+   |
      |                                                    |                               |                             |
      |                                                    v                               v                             |
      |   +----------------------------------------------------------------------------------------------------------+   |
      |   |               BACKEND WORKER: Python FastAPI + Paho-MQTT + SQLite Persistent Volume                      |   |
      |   |  1. Persistent State (SQLite): current_session_id, user_ear_baseline, user_pitch_neutral                 |   |
      |   |  2. Fusion Engine: Relays light_ok_int -> desk/vision/light_gate; commands Fan ON (desk/fan/cmd) when    |   |
      |   |     (drowsy==1 AND light_ok==1) OR temp_c>30C, ONLY IF seated==1 (15s Staleness Guard + LWT)             |   |
      |   |  3. Frame Ingestion: HTTP POST /api/upload-frame -> Serves /api/latest-frame.jpg (Annotated Eye/YOLO)    |   |
      |   |  4. Async AI Service (Gemini Vision API, 5s timeout): Verifies privacy-cropped YOLO 0.30<=conf<=0.60     |   |
      |   |     -> Publishes desk/ai/verify + Generates End-of-Session Focus & Ergonomic Coaching Summary            |   |
      |   |  5. Telemetry Writer -> InfluxDB v2 (4 Orthogonal Measurements; toFloat() before union()!)               |   |
      |   |  6. WebSocket (/ws/live) + REST (/api/history?window=1h|24h|7d, /api/calibrate) -> Custom Web UI         |   |
      |   +-------------------------+--------------------------------------------------+-----------------------------+   |
      |                             |                                                  |                                 |
      |                             v                                                  v                                 |
      |   +-------------------------------------------+   +----------------------------------------------------------+   |
      |   |   TIME-SERIES DB: InfluxDB v2 (Port 8086) |-->|  CUSTOM WEB DASHBOARD (HTML/Tailwind/Chart.js)           |   |
      |   |   - Bucket: focusdesk_telemetry           |   |  - Real-Time: Live CV Feed, EAR/Pitch, Fan, Phone, AI    |   |
      |   |   - group() + toFloat() + sort() Flux     |   |  - Historical (1h/24h/7d): Drowsy, Slouch & Temp Charts  |   |
      |   +-------------------------------------------+   +----------------------------------------------------------+   |
      +------------------------------------------------------------------------------------------------------------------+
```

**บทวิเคราะห์เชิงสถาปัตยกรรม (Architectural Discussion):**

* **แก้จุดตายทางกลไกและสรีรศาสตร์ด้วยพ็อดไร้สาย (`MCU-03` ESP32 Wearable Clip):**
  1. **ไร้สายล่ามเก้าอี้ 100%:** แทนการเดินสาย I2C ยาว $0.8\text{ m}$ ล่ามเก้าอี้ไว้กับโต๊ะ (ซึ่งเสี่ยงกระชากบอร์ดตกโต๊ะเวลาลุกออก $> 90\text{ cm}$), เราเปลี่ยน `MCU-03` (ESP32) ให้เป็น **พ็อดไร้สายขนาดเบาหนีบปกเสื้อด้านหลัง/สายสะพายไหล่** เลี้ยงด้วย Power Bank พกพาในกระเป๋าเสื้อ (ESP32 Wi-Fi กินกระแสต่อเนื่อง $\sim 120\text{ mA}$ สูงกว่าเกณฑ์ Auto-Sleep ของ Power Bank ทั่วไป)
  2. **วัดการนั่งหลังค่อมได้จริง (True Forward Slouch):** `MPU6050` ที่ติดบนลำตัวส่วนบนวัดมุมก้มโน้มตัวไปข้างหน้า ($\Delta\theta_{\text{pitch}} > 20^\circ$) ได้โดยตรงแม้แผ่นหลังจะลอยออกจากพนักพิงเก้าอี้ และใช้สาย I2C สั้นเพียง $5\text{ cm}$ จึงนิ่งสมบูรณ์พร้อม `Wire.setTimeOut(50)`
  3. **เหตุผลคู่ในการแยก ESP32:** นอกจากต้องเป็นพ็อดไร้สายติดตัวแล้ว `KY-018` LDR ยังต้องใช้ขา **12-bit `ADC1` (`GPIO 34`)** ที่ RPi 4 ไม่มี และเมื่อติดด้านหน้าพ็อดจะได้ค่าความสว่างจริง ณ ระนาบใบหน้า/หนังสือ ไม่ใช่แสงเพดานบนโต๊ะ

* **แก้จุดตายฮาร์ดแวร์ฝั่งโต๊ะ (`MCU-01` RPi 4):**
  1. **เปลี่ยน `DHT11` $\rightarrow$ `KY-001` (`DS18B20`, Excel #1):** แก้ปัญหา Linux Bit-Banging Checksum Error ขณะ RPi 4 รัน MediaPipe/YOLO หนักๆ ด้วยการใช้ไดรเวอร์เคอร์เนล **`w1-gpio` + `w1-therm`** ในตัว Linux อ่านค่าจาก `/sys/bus/w1/devices/28-*/w1_slave` ได้แม่นยำ ($\pm 0.5^\circ\text{C}$) โดยไม่พัง
  2. **ยก `HC-SR04` สูง $28\text{ cm}$ เหนือพื้นโต๊ะ:** ติดบนยอดแท่นกล้องให้ยิงคลื่นแนวราบตรงสู่หน้าอก/ศีรษะผู้เรียน พ้นระยะกีดขวางของแล็ปท็อป หนังสือเรียน และคีย์บอร์ด พร้อมใส่ Divider $1\text{ k}\Omega / 1.8\text{ k}\Omega$ ($3.21\text{ V}$) และกำหนด Echo Timeout $30\text{ ms}$
  3. **เปลี่ยน `KY-003` Hall $\rightarrow$ `KY-032` IR Obstacle (Box 12) บน RPi 4:** ไม่ต้องแปะแม่เหล็กหลังเคสมือถือ (ไม่กวนเข็มทิศ/ชาร์จไร้สาย และไม่พลาดเมื่อวางเบี้ยว) แถมต่อตรงบน RPi 4 ทำให้สลับปลุก YOLOv8n ได้ทันทีแบบ Local Hardware Gate
  4. **Local Safety Override ของพัดลม (`KY-019`):** ย้าย `KY-019` + พัดลม $5\text{ V}$ (เลี้ยงจากหัวชาร์จปลั๊กผนัง $5\text{ V}/2\text{ A}$ แยกต่างหาก ไร้ Dropout) มาอยู่บน RPi 4 บอร์ดเดียวกับ `HC-SR04` ทำให้เงื่อนไข `seated_int == 0` สั่งตัดไฟพัดลมทันทีแบบ Local เหนือกว่ากฎอุณหภูมิและทำงานแม้ Wi-Fi หลุด

---

### เกณฑ์ 14.3: คำอธิบาย Input / Output ของระบบ (1 คะแนน)

| หมวดหมู่ | อุปกรณ์ต้นทาง / ปลายทาง | ชนิดข้อมูล / สัญญาณ | หน้าที่ภายในระบบ |
| :--- | :--- | :--- | :--- |
| **Input (Node)** | `MPU6050` *(Excel #42)* | 3-Axis Accel Pitch (I2C `0x68`, $100\text{ kHz}$, สายสั้น $5\text{ cm}$) | ติดบนพ็อดปกเสื้อ/ไหล่ไร้สาย วัดมุมก้มหลังค่อมจริงเทียบท่านั่งตรง ($\Delta\theta > 20^\circ$ นาน $60\text{ s}$ / เดโม $5\text{ s}$) |
| **Input (Node)** | `KY-018` LDR *(Excel #16, Box 28)* | Analog Voltage (`ADC1` `GPIO 34`, $3.3\text{ V}$) | วัดแสงสว่าง ณ ระนาบใบหน้า/หนังสือ หากมืดเกินเกณฑ์จะสั่ง **ไม่เชื่อผลง่วงจากกล้อง** (กัน False Alarm) และเตือนเปิดไฟ |
| **Input (Gateway)** | `HC-SR04` *(Excel #39)* | Ultrasonic Distance ($\text{cm}$, Echo ผ่าน Divider $1\text{ k}\Omega/1.8\text{ k}\Omega$, Timeout $30\text{ ms}$) | ติดตั้งสูง $28\text{ cm}$ เหนือโต๊ะ (พ้นหนังสือ/แล็ปท็อป) ตรวจคนนั่ง ($< 90\text{ cm}$), พักเซสชัน/ดับพัดลมเมื่อลุกออก, และเตือนหน้าชิดจอ ($< 40\text{ cm}$) |
| **Input (Gateway)** | `KY-032` IR Obstacle *(Excel #30, Box 12)* | Digital IR Proximity (`BCM 17`, $3.3\text{ V}$, $300\text{ ms}$ debounce) | ติดตั้งบน **แท่นวางมือถือไร้แม่เหล็ก** เมื่อยกมือถือขึ้นจะสั่งปลุก YOLOv8n บน RPi 4 ทันทีเพื่อประหยัด CPU/รักษา FPS |
| **Input (Gateway)** | `KY-001` DS18B20 *(Excel #1, Box 7/30)* | Digital 1-Wire (`BCM 4`, Kernel `w1-gpio`, $3.3\text{ V}$) | วัดอุณหภูมิบริเวณโต๊ะอ่านหนังสืออย่างเสถียรบน Linux สั่งเปิดพัดลมเชิงรุกเมื่อร้อนเกิน $30^\circ\text{C}$ (เฉพาะตอนมีคนนั่ง) |
| **Input (Gateway)** | `CAM-01` (USB Webcam / RPi Cam V2) | RGB Video Stream ($640 \times 480$, เงย $+15^\circ$) + HTTP JPEG | คำนวณ Personalized EAR + 3D Head Pitch ด้วย MediaPipe Face Mesh และตรวจมือถือด้วย IR-Gated YOLOv8n |
| **Input (User)** | Custom Web Dashboard | ปุ่ม Start / 5s Calibrate (EAR & Pitch) / End Session / Time Window | คาลิเบรตค่ารูปตาและท่านั่งตรงเฉพาะบุคคล เลือกช่วงเวลากราฟ และรับคำแนะนำท้ายเซสชัน |
| **Output (Physical)** | `ACT-01`: 5V USB Brushless Fan *(ผ่าน `KY-019` Relay, Box 21)* | Digital Active-HIGH (`BCM 25` $\rightarrow$ `S8050` $\rightarrow$ `COM/NO`) | เป่าลมเย็นกระตุ้นความตื่นตัวเมื่อหลับ/คอตก หรือคลายร้อนเมื่อ $> 30^\circ\text{C}$ (บังคับปิดทันทีเมื่อลุกจากโต๊ะ) |
| **Output (AI / Policy)** | Google Gemini Vision API | Structured JSON (`using_phone`, `object_seen`, `coaching_summary`) | ตรวจซ้ำเฉพาะภาพที่ครอปวัตถุ+เบลอหน้าเมื่อ YOLO ก้ำกึ่ง ($0.30\text{--}0.60$) และสรุปคำแนะนำท้ายเซสชัน |
| **Output (Storage & UI)** | SQLite, InfluxDB v2 & Web UI | Session State, Time-Series (`1h`/`24h`/`7d`), Live Annotated Frame | แสดงภาพกล้องสดพร้อมจุดตา/มุมก้ม, เกจสด, สถานะพัดลม/มือถือ, การ์ด AI และกราฟ Dual-Axis 2 แผง |

---

### เกณฑ์ 14.4: จุดแข็งและข้อจำกัดของระบบ (1 คะแนน)

**จุดแข็ง (Strengths):**

* **ออกแบบตามหลักสรีรศาสตร์และไฟฟ้าจริง 100%:** พ็อด `MPU6050`+`KY-018` เป็นแบบไร้สายหนีบเสื้อ (ไม่ล่ามเก้าอี้และจับการก้มหลังค่อมได้จริง), `HC-SR04` ติดสูงพ้นหนังสือ/แล็ปท็อป, `KY-001` อ่านผ่าน Linux Kernel ไร้ Checksum Error, และ `KY-032` แท่นมือถือไม่ต้องใช้แม่เหล็ก

* **แยก "ก้มอ่านหนังสือ" ออกจาก "หลับใน" ได้จริง:** ผสาน **5-Second Personalized EAR Calibration** เข้ากับ **3D Head Pitch Compensation** (`solvePnP`) และมุมกล้องเงย $+15^\circ$ แก้ปัญหาจุดอ่อนคลาสสิกของโต๊ะอ่านหนังสือได้ขาด

* **คุ้มครองความเป็นส่วนตัวระดับออกแบบ (Privacy-by-Design):** ภาพใบหน้าทั้งหมดประมวลผลอยู่บน RPi 4 เฉพาะในกรณีที่ส่งเฟรมก้ำกึ่งไปให้ Gemini Vision ระบบจะ **ครอปเฉพาะกรอบวัตถุ (+15% padding) และเบลอโซนใบหน้าจาก MediaPipe ก่อนอัปโหลดทุกครั้ง**

**ข้อจำกัด (Limitations):**

* **การสวมใส่พ็อดไร้สาย:** ผู้เรียนต้องหนีบพ็อด ESP32 ขนาดเล็กไว้ที่ปกเสื้อหรือสายไหล่ก่อนเริ่มอ่านหนังสือ (คล้ายอุปกรณ์ Upright Go เชิงพาณิชย์)

* **ความรุนแรงของการกระตุ้น (Actuator Scope):** พัดลม DC $5\text{ V}$ ช่วยคลายร้อนและกระตุ้นความตื่นตัวเบื้องต้นได้ดี แต่หากผู้เรียนอดนอนรุนแรงควรพักผ่อนจริงร่วมด้วย

* **ข้อจำกัดมุมอับและแว่นตากันแดด:** แสงสะท้อนจัดบนเลนส์แว่นตาหนา การหันหน้าออกข้าง $> 45^\circ$ หรือการแอบเล่นมือถือใต้โต๊ะนอกเฟรมกล้องอาจทำให้จับไม่ได้ (วิเคราะห์ในเกณฑ์ 9.2)

---

### เกณฑ์ 14.5: การเปรียบเทียบกับโซลูชันเชิงพาณิชย์ที่มีอยู่ (1 คะแนน)

**ต้นทุน BOM ต้นแบบตามราคาตลาด เทียบกับค่าใช้จ่ายจริงของนิสิต (ทีม 6 คน):**

* `MCU-01` RPi 4 (4GB) + microSD + PSU + `MCU-03` ESP32: $\sim 3{,}050\text{ บาท}$ *(ยืมภาควิชา: $0\text{ บาท}$)*

* เซนเซอร์ 5 ชนิด + Relay จากชุด 45-in-1 (`MPU6050`, `KY-018`, `HC-SR04`, `KY-032`, `KY-001`, `KY-019`): $\sim 290\text{ บาท}$ *(ยืมจากไฟล์ `ioT Sensor List`: $0\text{ บาท}$)*

* ของที่ซื้อเพิ่ม: พัดลม USB $5\text{ V}$ Brushless ($\sim 60\text{--}100\text{ บ.}$), แผ่นโฟมบอร์ด A3 + ฟิวเจอร์บอร์ดทำแท่นกล้องสูง $28\text{ cm}$ ($\sim 60\text{ บ.}$), ตัวต้านทาน $1\text{ k}\Omega/1.8\text{ k}\Omega$ + สาย Jumper ($\sim 40\text{ บ.}$), คลิปหนีบปกเสื้อ + หัวชาร์จ $5\text{ V}/2\text{ A}$ แยก + Power Bank พกพา ($0\text{ บ.}$ ของที่บ้าน) *(หากไม่ยืมกล้องจากวิชาและซื้อ USB Webcam เพิ่ม บวก $\sim 300\text{ บ.}$)*

* **รวมต้นทุน BOM ต้นแบบตามราคาตลาด:** $\sim 3{,}800\text{--}4{,}000\text{ บาท}$ *(ค่าใช้จ่ายจริงทั้งกลุ่ม: $\approx 160\text{--}500\text{ บาท}$ / หาร 6 คน $\approx 27\text{--}85\text{ บ./คน}$; เป้าผลิตจำนวนมาก: $\sim 1{,}600\text{ บาท}$)*

| หัวข้อเปรียบเทียบ | **FocusDesk v2 (ที่นำเสนอ)** | **Seeing Machines / DMS** *(รถยนต์)* | **Upright Go** *(Wearable)* | **Forest App** *(มือถือ)* |
| :--- | :--- | :--- | :--- | :--- |
| **ตรวจจับอาการง่วง + กันหลอกตอนก้มอ่าน** | มี (Personalized EAR + 3D Head Pitch) | มี (IR Camera แม่นยำสูง) | ไม่มี | ไม่มี |
| **ตรวจจับการนั่งหลังค่อมจริง** | มี (พ็อดไร้สาย `MPU6050` + `HC-SR04` ระยะหน้า) | ไม่มี | มี (แปะติดแผ่นหลัง) | ไม่มี |
| **ตรวจจับการแอบใช้มือถือ** | มี (`KY-032` Dock + YOLO + Privacy Gemini) | ตรวจการละสายตาบางรุ่น | ไม่มี | บล็อกแอปบนจอเท่านั้น |
| **การตอบสนองทางกายภาพ** | มี (พัดลม 5V ตามความง่วง & อุณหภูมิ + Auto-Off) | สั่นเบาะ/เสียงเตือน | สั่นเตือนที่หลัง | ไม่มี |
| **ราคาประมาณการ** | $\sim 3{,}800\text{--}4{,}000\text{ บาท}$ (BOM) / จ่ายจริง $\le 500\text{ บ.}$ | $\sim 15{,}000\text{--}40{,}000+\text{ บาท}$ | $\sim 2{,}500\text{--}3{,}500\text{ บาท}$ | $\sim 140\text{ บาท}$ |

---

### เกณฑ์ 15: แผนการถ่ายทำวิดีโอนำเสนอ ($\approx 5$ นาที — 2 คะแนน)

*จัดสรรเวลาอย่างลงตัว (5 ช็อตเดโมคมๆ ภายใน $100\text{ วินาที}$) พร้อมระบุ Demo-Mode Scaling ชัดเจน*

| ช่วงเวลา | หัวข้อนำเสนอ | ภาพและหลักฐานการสาธิตสดที่ต้องแสดง |
| :--- | :--- | :--- |
| **0:00 – 0:35** | **ปัญหา วัตถุประสงค์ และ SDGs** | นำเสนอปัญหาง่วง หลังค่อม และติดมือถือตอนอ่านหนังสือ แนะนำ FocusDesk v2 และ SDG 3.4 + SDG 4.4 |
| **0:35 – 1:35** | **Part 1: ฮาร์ดแวร์ไร้สาย & แท่นโต๊ะยกสูง** | โชว์พ็อดไร้สาย ESP32 หนีบปกเสื้อ (`MPU6050` + `KY-018` หน้าพ็อด + ผล I2C Scanner เห็น `0x68`) และฐาน A3 (แท่นกล้องสูง $28\text{ cm}$ ที่มี `HC-SR04` ผ่าน Divider ยิงข้ามโน้ตบุ๊ก/หนังสือ, `KY-032` แท่นวางมือถือ, `KY-001` DS18B20 และ `KY-019` พัดลมต่อหัวชาร์จปลั๊กผนังแยก) |
| **1:35 – 3:15** | **Part 2: เดโมสด 5 เหตุการณ์สำคัญ (Closed-Loop)** | (1) **Calibration & Hard-Negative Reading:** นั่งลง (`HC-SR04` เริ่มเซสชัน) $\rightarrow$ กด 5s Calibrate $\rightarrow$ **ก้มหน้าอ่านหนังสือ** (โชว์บนจอว่า Head Pitch ทำงาน พัดลมไม่เปิดมั่ว!) (2) **True Drowsiness:** หลับตา $3\text{ s}$ *(ป้ายกำกับ Demo-Mode 3s Window)* $\rightarrow$ `PERCLOS > 0.30` $\rightarrow$ พัดลมติดทันที (3) **Wireless Slouching:** นั่งก้มหลังค่อม $> 20^\circ$ นาน $5\text{ s}$ *(ป้ายกำกับ Demo-Mode 5s; Production 60s)* $\rightarrow$ บันทึก `SLOUCH_ALERT` (4) **IR-Gated YOLO + Privacy Gemini:** ยกมือถือออกจากแท่น `KY-032` $\rightarrow$ โชว์ YOLOv8n ตื่น (FPS เปลี่ยน) + ลองถือวัตถุก้ำกึ่งส่งภาพครอป/เบลอหน้าให้ Gemini ยืนยัน $\rightarrow$ เซสชันหยุดพักเมื่อใช้มือถือ (5) **Dark Gate & Untethered Walk-Away:** ปิดแสง `KY-018` (`LOW_LIGHT`) แล้ว **ลุกเดินออกจากเก้าอี้ได้อิสระไร้สายรั้ง** $\rightarrow$ `HC-SR04 > 90 cm` สั่งปิดพัดลมทันทีแบบ Local *(พร้อมโชว์ `KY-001` >30°C สั้นๆ)* |
| **3:15 – 4:15** | **Part 3: MQTT, Server, InfluxDB และ Dashboard** | อัดหน้าจอ MQTT Explorer แสดง Topics วิ่งสด, `docker compose ps`, Flux Query ที่ใส่ `toFloat()` รันผ่านบน InfluxDB v2 และ Custom Web UI แสดงภาพกล้องสด `/api/latest-frame.jpg`, เกจเรียลไทม์, กราฟ `1h`/`24h`/`7d` และคำแนะนำจาก Gemini |
| **4:15 – 5:00** | **ผลการประเมินและสรุปจบ** | แสดง FPS บน Pi 4 (YOLO OFF vs ON), Accuracy บน CEW (Fixed Threshold) + คลิป 60 เหตุการณ์รวม Hard-Negative ก้มอ่านหนังสือ, ผล YOLO vs YOLO+Gemini (60–80 เฟรม), เคสพลาด (แว่นสะท้อน/แสงมืด) และสรุปจบ |

---

## Part 1: ฮาร์ดแวร์ IoT — การเชื่อมต่อเซนเซอร์, Actuator และระบบไฟฟ้า (5 คะแนน)

### เกณฑ์ 1, 3, 4, 5: รายการอุปกรณ์อ้างอิงจาก `ioT Sensor List (27 Aug 2025).xlsx`

| รหัสอ้างอิง | อุปกรณ์ (อ้างอิงไฟล์ Excel) | แพลตฟอร์มและตำแหน่งติดตั้ง | อินเทอร์เฟซ | เกณฑ์ที่ผ่าน | บทบาทเชิงวิศวกรรมที่ขาดไม่ได้ |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`MCU-03`** | ESP32 DevKit V1 | **Wireless Wearable Node** (พ็อดหนีบปกเสื้อ/ไหล่, Power Bank พกพา) | Wi-Fi / I2C / ADC1 | เกณฑ์ข้อ 3 | เป็นพ็อดไร้สายติดตัวผู้เรียน (ไร้สายล่ามเก้าอี้) และมี 12-bit `ADC1` อ่าน `KY-018` ที่ RPi 4 ไม่มี |
| **`MCU-01`** | Raspberry Pi 4 (4GB) | **Elevated Desk Gateway** (ฐาน A3 + แท่นสูง $28\text{ cm}$, ไฟ 5V/3A) | Wi-Fi / USB-CSI / GPIO / 1-Wire | เกณฑ์ข้อ 4 | รัน MediaPipe + Local IR-Gated YOLOv8n, อ่านระยะ/มือถือ/อุณหภูมิ และคุม Local Fan Auto-Off |
| **Excel #42** | **`MPU6050` (`GY-521`)** | **Sensor Node** (`MCU-03`, ในพ็อดหนีบปกเสื้อ/ไหล่) | **I2C (`0x68`)** ($100\text{ kHz}$, สายสั้น $5\text{ cm}$, `Wire.setTimeOut(50)`) | เกณฑ์ 1, 2, 3 | วัดมุมก้มหลังค่อมไปข้างหน้าจริง ($\Delta\theta > 20^\circ$) ซึ่งพนักพิงเก้าอี้และกล้องหน้ามองไม่เห็น |
| **Excel #16** | **`KY-018` LDR** *(Box 28)* | **Sensor Node** (`MCU-03`, ด้านหน้าพ็อดหันออกสู่พื้นที่อ่าน) | Analog (`ADC1` `GPIO 34`, $3.3\text{ V}$) | เกณฑ์ 1, 3 | วัดแสงจริงระดับใบหน้า/หนังสือ เพื่อปิดการเชื่อค่า EAR ในห้องมืดและแจ้งเตือนให้เปิดไฟ |
| **Excel #39** | **`HC-SR04` Ultrasonic** | **Gateway** (`MCU-01`, บนยอดแท่นกล้องสูง $28\text{ cm}$) | Digital (`Trig BCM23`, `Echo BCM24` ผ่าน Divider $1\text{ k}\Omega/1.8\text{ k}\Omega$) | เกณฑ์ 1, 4 | ยิงแนวราบเหนือระดับหนังสือ/แล็ปท็อป แยกการนั่ง/ลุกออก (`>90 cm`) และเตือนหน้าชิดจอ (`<40 cm`) |
| **Excel #30** | **`KY-032` IR Obstacle** *(Box 12)* | **Gateway** (`MCU-01`, ฝังบนแท่นวางมือถือ) | Digital (`BCM 17`, $3.3\text{ V}$, $300\text{ ms}$ debounce) | เกณฑ์ 1, 4 | ตรวจการยกมือถือแบบไร้แม่เหล็ก สั่งปลุก YOLOv8n แบบ Local ทันทีเพื่อรักษา FPS ของ Eye Tracking |
| **Excel #1** | **`KY-001` DS18B20** *(Box 7, 30)* | **Gateway** (`MCU-01`, ขอบฐานห่าง RPi 4 และพัดลม) | Digital 1-Wire (`BCM 4`, **Linux Kernel `w1-gpio`**, $3.3\text{ V}$) | เกณฑ์ 1, 4 | วัดอุณหภูมิห้องอย่างเสถียรไร้ปัญหา Bit-Banging บน Linux สั่งเปิดพัดลมเชิงรุกเมื่อ $> 30^\circ\text{C}$ |
| **Excel #17 & `ACT-01`** | **`KY-019` Relay** *(Box 21)* + **5V USB Brushless Fan** | **Gateway** (`MCU-01`, คุมจาก `BCM 25`) | `3.3V` Active-HIGH (`S8050`) / หัวชาร์จปลั๊กผนัง $5\text{ V}/2\text{ A}$ แยก | เกณฑ์ข้อ 5 | เป่าลมเย็นกระตุ้นความตื่นตัว/คลายร้อนแบบ Fail-Safe (`COM`–`NO`) พร้อม Local Auto-Off เมื่อลุกออก |

### มาตรการป้องกันด้านไฟฟ้า สัญญาณ และความเสถียร (Electrical Safeguards)

1. **ป้องกันขา GPIO ของ RPi 4 & กันค้างบน Linux:** ขา `Echo` ของ `HC-SR04` ผ่าน Voltage Divider $1\text{ k}\Omega / 1.8\text{ k}\Omega$ ($3.21\text{ V}$) พร้อมตั้ง Timeout $30\text{ ms}$ ใน Python เพื่อไม่ให้ลูปค้างเมื่อคลื่นสะท้อนหาย; และเปลี่ยน `DHT11` เป็น `KY-001` (`DS18B20`) ผ่าน Kernel Driver `w1-gpio` อ่านทุก $3\text{ s}$ ใน Background Thread เพื่อไม่หน่วงเฟรมกล้อง

2. **แหล่งจ่ายไฟพัดลมแบบตรง + Local Auto-Off:** เลี้ยงคอยล์ `KY-019` และพัดลม USB $5\text{ V}$ จาก **หัวชาร์จปลั๊กผนัง $5\text{ V}/2\text{ A}$ แยกต่างหาก** (ไม่ผ่าน MB102 LDO, เชื่อม **`Common GND`** กับ RPi 4) และบังคับตรรกะ Local บน RPi 4 ว่า **`seated_int == 0` มีสิทธิ์ตัดพัดลมเป็น `OFF` เสมอ** เหนือกว่าคำสั่งจาก MQTT หรือกฎอุณหภูมิ

3. **ความเสถียรของพ็อดไร้สาย (`MCU-03`):** `GY-521` รับไฟ `VIN = 5V` จาก ESP32 ให้ LDO บนบอร์ดจ่าย $3.3\text{ V}$ นิ่งๆ บนสายสั้น $5\text{ cm}$ (`100 kHz`, เปิด `Wire.setTimeOut(50)`) และคำนวณมุมก้มจากความเร่ง ($\theta_{\text{pitch}} = \text{atan2}(a_x, \sqrt{a_y^2 + a_z^2}) \times \frac{180}{\pi}$) จึงไม่เกิด Gyro Drift

### เกณฑ์ 2: รายละเอียดการเชื่อมต่อแบบ I2C — `MPU6050` (1 คะแนน)

* **แพลตฟอร์ม:** `MPU6050` (`0x68`) ต่อกับ `MCU-03` (ESP32: `SDA = GPIO 21`, `SCL = GPIO 22`, $100\text{ kHz}$, สายสั้น $5\text{ cm}$)

* **โปรโตคอล Read/Write (`Wire.h`):** Write `0x00` ไปยัง Register `0x6B` (`PWR_MGMT_1`) เพื่อปลุกเซนเซอร์ $\rightarrow$ Burst Read 6 ไบต์ตั้งแต่ Register `0x3B` (`ACCEL_XOUT_H`) $\rightarrow$ คำนวณ $\Delta\theta = \theta_{\text{pitch}} - \theta_{\text{neutral}}$ เพื่อตรวจจับการก้มตัวหลังค่อมไปข้างหน้า พร้อมภาพ Serial Monitor I2C Scanner แสดง `0x68`

---

## Part 2: แอปพลิเคชัน IoT — Computer Vision, AI และการประเมินผล (6 คะแนน)

### เกณฑ์ 6 & 7.1: กล้อง, Personalized EAR + 3D Head Pitch และ Local IR-Gated YOLOv8n (2 คะแนน)

1. **การรับภาพและอัปโหลดเฟรมสด (`CAM-01`):** เว็บแคม USB / `RPi Cam V2` ($640 \times 480$) ติดตั้งบนแท่นโต๊ะเงยขึ้นเล็กน้อย ($+15^\circ$) เพื่อให้เห็นเปลือกตาชัดขณะก้มอ่าน และส่งภาพที่วาดจุดตา/มุมก้ม/กรอบ YOLO ขึ้น FastAPI ผ่าน **HTTP `POST /api/upload-frame`** ทุก $1.5\text{ s}$

2. **Personalized MediaPipe Face Mesh + 3D Head Pitch Compensation (แก้บั๊กก้มอ่านหนังสือ):**
   * คำนวณ Eye Aspect Ratio (EAR) จาก 6 จุดรอบดวงตาซ้าย-ขวา:
     $$\text{EAR} = \frac{\|p_2 - p_6\| + \|p_3 - p_5\|}{2 \|p_1 - p_4\|}$$
   * คำนวณ **3D Head Pitch (`head_pitch_deg`)** จากจุดอ้างอิง 6 จุดบนใบหน้าด้วย `cv2.solvePnP` เทียบกับท่านั่งมองตรงที่คาลิเบรตไว้ในช่วง 5 วินาทีแรก ($\text{EAR}_{\text{open}}, \theta_{\text{head\_neutral}}$):
     * **มองตรง (`head_pitch_deg < 15°`):** ถือว่าหลับตาเมื่อ $\text{EAR} < 0.75 \times \text{EAR}_{\text{open}}$
     * **ก้มอ่านหนังสือ/เขียนงาน (`15° <= head_pitch_deg <= 32°`):** ปรับเกณฑ์ชดเชยเป็น **$\text{EAR} < 0.55 \times \text{EAR}_{\text{open}}$** เพื่อไม่ให้การหลุบตาลงอ่านตำราเกิด False Drowsiness Alarm!
     * **คอตกหลับใน (`head_pitch_deg > 35°` ค้าง $> 3\text{ s}$ ร่วมกับ EAR ต่ำ):** ระบุเป็นเหตุการณ์ **`HEAD_DROP_DROWSY`** ทันที
   * คำนวณ **PERCLOS** ในหน้าต่างเลื่อน $15\text{ s}$ (ปรับเป็น $3\text{ s}$ ในโหมดเดโม) ทำความเร็วได้ $\approx 12\text{--}16\text{ FPS}$ เมื่อมือถือวางอยู่บนแท่น

3. **Local IR-Gated YOLOv8n (NCNN, `imgsz=320`, COCO `class 67: cell phone`):**
   * ทำงานทันทีเมื่อขา `BCM 17` (`KY-032`) บน RPi 4 ตรวจพบว่า **ยกมือถือออกจากแท่น** (ความเร็วรวมเปลี่ยนเป็น $\approx 5\text{--}8\text{ FPS}$ เฉพาะช่วงที่ยกมือถือ)
   * หาก $\text{conf} > 0.60 \rightarrow$ ยืนยันใช้มือถือทันที; หาก $0.30 \le \text{conf} \le 0.60 \rightarrow$ **ครอปภาพเฉพาะ Bounding Box (+15% padding) และเบลอพิกัดใบหน้าจาก MediaPipe ก่อน** แล้วส่งผ่าน `HTTP POST /api/verify-phone` ให้ Gemini Vision ตรวจสอบซ้ำแบบ Async

### เกณฑ์ 7.2: บริการ AI ภายนอก — Privacy-Preserving Gemini Vision & Session Coach (1 คะแนน)

* **AI Service:** **Google Gemini Vision API (`gemini-2.5-flash` JSON Schema, Async Timeout $5\text{ s}$)** ทำ 2 บทบาทที่เสริม CV โดยไม่ซ้ำซ้อน:
  1. **Ambiguous Object Verification (Privacy-Safe):** รับภาพครอปวัตถุที่เบลอใบหน้าแล้วจาก YOLO ช่วง $0.30\text{--}0.60$ เพื่อแยกแยะมือถือออกจากเครื่องคิดเลข/กล่องดินสอ/สมุดโน้ต (`{"using_phone": true/false, "object_seen": "..."}`) และเผยแพร่ผลขึ้น Topic `desk/ai/verify`
  2. **End-of-Session Focus & Ergonomic Coach:** สังเคราะห์สถิติเซสชัน (เวลารวม, จำนวนครั้งที่ง่วง, % เวลาหลังค่อม, อุณหภูมิเฉลี่ย) เป็นคำแนะนำรายบุคคลบน Dashboard

### เกณฑ์ 8: พฤติกรรมระบบที่เปลี่ยนไปตามผลลัพธ์การประมวลผลภาพ (1 คะแนน)

| เงื่อนไขที่ตรวจพบ | กฎการตัดสินใจและ Interlock | การสั่งงานทางกายภาพ (`ACT-01` Fan) | การทำงานของระบบและ Dashboard |
| :--- | :--- | :--- | :--- |
| **ลุกจากโต๊ะ (`HC-SR04 > 90 cm`)** | **LOCAL SAFETY OVERRIDE บน RPi 4** *(มีสิทธิ์สูงสุดเหนือทุกกฎ)* | **บังคับปิดพัดลมทันที (`FAN_OFF`)** | พักการจับเวลาเซสชัน (`SESSION_PAUSED`) และประหยัดพลังงานแม้ Wi-Fi หลุด |
| **`PERCLOS > 0.30` หรือ `HEAD_DROP_DROWSY`** *(ขณะ `seated == 1` และ `light_ok == 1`)* | เกณฑ์ CV ผ่านการชดเชย Head Pitch และผ่าน Light Gate จาก `KY-018` | **เปิดพัดลม (`FAN_ON` นานอย่างน้อย $60\text{ s}$)** | กระตุ้นความตื่นตัว บันทึก `DROWSY_EVENT` และ `actuator_events` |
| **ห้องร้อน `temp_c > 30°C` (`KY-001`)** *(ขณะ `seated == 1`)* | กฎเชิงรุกป้องกันความง่วงจากอากาศอบอ้าว | **เปิดพัดลมเชิงรุก (`FAN_ON`)** | คลายร้อนก่อนผู้เรียนเริ่มง่วงและบันทึก `HEAT_PROACTIVE` |
| **ยืนยันใช้มือถือ (YOLO $>0.60$ หรือ Gemini Confirm)** | IR-Gated YOLO + Privacy-Cropped Gemini Verification | คงสถานะพัดลมตามอุณหภูมิ | **หยุดจับเวลาเซสชัน (`PHONE_PAUSED`)** และบันทึก `PHONE_DISTRACTION` |
| **ห้องมืด (`KY-018` ต่ำ) หรือ ก้มอ่านหนังสือ (`15°–32°`)** | ใช้ Light Gate ปิดการเชื่อ EAR / ใช้ Pitch-Compensated Threshold | **ไม่เปิดพัดลมผิดพลาด** | แสดงป้าย `LOW_LIGHT_UNRELIABLE` หรือ `READING_DOWN_OK` บน Dashboard |

### เกณฑ์ 9.1 & 9.2: แผนการประเมินผลเชิงปริมาณและเชิงคุณภาพ (2 คะแนน)

* **เชิงปริมาณ (9.1 — แยกโหมดถูกหลักวิธีวิทยาและรวม Hard Negatives):**
  1. **Public Static Baseline (CEW Dataset — `static_image_mode=True`):** ประเมินสูตร EAR บนภาพนิ่ง 2,423 รูปด้วย **Fixed Threshold (`0.22`)** *(ระบุชัดเจนว่าภาพนิ่งคนแปลกหน้าไม่สามารถทำ 5s Calibration ได้)*
  2. **Live Video & Hard-Negative Evaluation (`static_image_mode=False`):** ทดสอบด้วย **60 คลิปวิดีโอสั้นจากสมาชิกในทีม** แบ่งเป็น 3 กลุ่มเท่ากัน คือ **20 คลิปง่วง/หลับตาจริง**, **20 คลิปมองตรงปกติ**, และ **20 คลิป Hard-Negative (ก้มหน้าอ่านหนังสือ/จดเลกเชอร์)** เพื่อรายงาน Precision, Recall, F1 และ **False Positive Rate ขณะก้มอ่านหนังสือ**
  3. **Phone Verification Benchmark:** ทดสอบ **60–80 เฟรม** (รวมวัตถุคล้ายมือถือ เช่น เครื่องคิดเลข/กล่องดินสอ) เทียบความแม่นยำระหว่าง **YOLOv8n อย่างเดียว** กับ **YOLOv8n + Gemini Vision Tie-Breaker**
  4. **FPS Benchmark บน RPi 4:** วัดเทียบ **YOLO OFF (วางมือถือบน `KY-032`)** กับ **YOLO ON (ยกมือถือ)** เพื่อพิสูจน์คุณค่าของ IR Gate
* **เชิงคุณภาพ (9.2):** แสดงเคสสำเร็จ (จับหลับตาจริง, แยกก้มอ่านหนังสือออก, แยกเครื่องคิดเลขออกด้วย Gemini) เทียบกับเคสล้มเหลว (แสงสะท้อนแว่นตา, ห้องมืดที่ `KY-018` ช่วยดักไว้, หันข้าง $>45^\circ$, และแอบถือมือถือใต้โต๊ะ)

---

## Part 3: ระบบ IoT — MQTT, Server, ฐานข้อมูล Time-Series และ Web UI (7 คะแนน)

### เกณฑ์ 10: การออกแบบ Message Queue (MQTT) — 6 Data/LWT Topics + 2 Control Topics (3 คะแนน)

**Broker:** Eclipse Mosquitto (Docker บนโน้ตบุ๊ก ผ่าน Phone Hotspot $2.4\text{ GHz}$)

| ลำดับ | MQTT Topic | ผู้ส่ง (Source) | ผู้รับ (Subscriber) | ตัวอย่าง Payload | วัตถุประสงค์ |
| :-: | :--- | :--- | :--- | :--- | :--- |
| **1** | `desk/node/posture_light` | `MCU-03` ESP32 พ็อดไร้สาย (`MPU6050`, `KY-018`) | FastAPI Backend | `{"pitch_deg":23.4, "slouch_int":1, "ldr_raw":2150, "light_ok_int":1}` | ส่งมุมก้มหลังค่อมจริงและค่าแสงระดับใบหน้าทุก $1\text{ s}$ |
| **2** | `desk/gw/desk_env` | `MCU-01` RPi 4 (`HC-SR04`, `KY-032`, `KY-001`) | FastAPI Backend | `{"dist_cm":54.2, "seated_int":1, "too_close_int":0, "phone_docked_int":0, "temp_c":31.1}` | ส่งระยะนั่ง สถานะแท่นวางมือถือ และอุณหภูมิห้องทุก $2\text{ s}$ |
| **3** | `desk/vision/state` | `MCU-01` RPi 4 (`CAM-01` + MediaPipe/YOLO) | FastAPI Backend | `{"ear":0.18, "head_pitch_deg":11.5, "perclos":0.36, "drowsy_int":1, "phone_conf":0.47, "yolo_active_int":1, "fps":7.4}` | ส่งค่าตา มุมก้มศีรษะ PERCLOS ความมั่นใจมือถือ และ FPS สด |
| **4** | `desk/ai/verify` | FastAPI Backend (Gemini Vision Tie-Breaker) | `MCU-01` RPi 4 & Logger | `{"using_phone_int":1, "object_seen":"smartphone", "latency_ms":1420}` | เผยแพร่ผลตัดสินเฟรมก้ำกึ่งจาก Gemini Vision เพื่ออัปเดตสถานะเซสชันและ UI |
| **5–6** | `desk/node/status` & `desk/gw/status` *(LWT)* | ESP32 / RPi 4 (Retained, QoS 1) | FastAPI Backend | `"online"` / `"offline"` | ตรวจสอบสุขภาพพ็อดไร้สายและแท่นโต๊ะ (มี Staleness Timeout $15\text{ s}$) |
| **Cmd** | `desk/fan/cmd` & `desk/vision/light_gate` *(ไม่นับรวมใน 3 Data Topics)* | FastAPI Backend | `MCU-01` RPi 4 | `{"fan_on_int":1, "reason":"DROWSY"}` / `{"light_ok_int":0}` | สั่งเปิด-ปิดพัดลม (อยู่ใต้ Local `seated==1` Override) และส่งสถานะแสงจาก ESP32 ไปยัง RPi 4 |

**การประยุกต์ใช้ AI ร่วมกับ MQTT Pipeline (ตอบเกณฑ์บังคับใน Presentation Outline):**
1. **Edge AI $\rightarrow$ MQTT:** `MCU-01` รัน MediaPipe Face Mesh (EAR + Head Pitch) และ Local IR-Gated YOLOv8n แล้วส่งผลลัพธ์ขึ้น `desk/vision/state` โดยรับสถานะแสงจาก ESP32 ผ่าน `desk/vision/light_gate`
2. **MQTT $\rightarrow$ Backend Fusion $\rightarrow$ Async Cloud AI $\rightarrow$ MQTT:** เมื่อ `phone_conf` อยู่ในช่วงก้ำกึ่ง ($0.30\text{--}0.60$) `MCU-01` ส่งภาพครอปที่เบลอหน้าแล้วทาง HTTP ให้ FastAPI เรียก **Google Gemini Vision API** แล้วเผยแพร่คำตัดสินลง Topic `desk/ai/verify` เพื่อสั่งพักเซสชันและบันทึกลง InfluxDB

### เกณฑ์ 11 & 12: เซิร์ฟเวอร์ On-Premise, SQLite และ InfluxDB v2 (2 คะแนน)

* **On-Premise Stack (`docker-compose.yml`):** `mosquitto` + `focusdesk-backend` (FastAPI + Paho-MQTT + SQLite Persistent Volume `/data/state.db` เก็บ `current_session_id`, `user_ear_baseline`, `user_pitch_neutral`) + `influxdb` (v2)

* **InfluxDB v2 Schema (Bucket: `focusdesk_telemetry` — ตัวเลขล้วน 4 Measurements แยกตาม `session_id`):**
  * `posture_light` (`pitch_deg`, `slouch_int`, `ldr_raw`, `light_ok_int`)
  * `desk_env` (`dist_cm`, `seated_int`, `too_close_int`, `phone_docked_int`, `temp_c`)
  * `vision_state` (`ear`, `head_pitch_deg`, `perclos`, `drowsy_int`, `phone_conf`, `yolo_active_int`, `fps`)
  * `actuator_events` (Tag: `session_id`, `trigger_source`; Fields: `fan_on_int`, `phone_distraction_int`)

* **Flux Query ที่แก้ปัญหา Schema Collision แล้ว (กรอง `session_id`, เติม `|> toFloat()` ก่อน `union()`, ครบ `group()` และ `sort()`):**

```flux
metrics = from(bucket: "focusdesk_telemetry")
  |> range(start: -24h)
  |> filter(fn: (r) => r.session_id == "sess_20261125_01")
  |> filter(fn: (r) =>
      (r._measurement == "vision_state" and (r._field == "ear" or r._field == "perclos" or r._field == "head_pitch_deg")) or
      (r._measurement == "desk_env" and r._field == "temp_c") or
      (r._measurement == "posture_light" and r._field == "pitch_deg")
  )
  |> group(columns: ["_measurement", "_field"])
  |> aggregateWindow(every: 1m, fn: mean, createEmpty: false)

events = from(bucket: "focusdesk_telemetry")
  |> range(start: -24h)
  |> filter(fn: (r) => r.session_id == "sess_20261125_01")
  |> filter(fn: (r) =>
      (r._measurement == "actuator_events" and (r._field == "fan_on_int" or r._field == "phone_distraction_int")) or
      (r._measurement == "posture_light" and r._field == "slouch_int")
  )
  |> group(columns: ["_measurement", "_field"])
  |> aggregateWindow(every: 1m, fn: max, createEmpty: false)
  |> toFloat()

union(tables: [metrics, events])
  |> sort(columns: ["_time"])
  |> yield(name: "focusdesk_session_history")
```

### เกณฑ์ 13: UI Dashboard (Real-Time & Historical — 2 คะแนน)

* **แถว Real-Time (WebSocket `/ws/live` + Live Annotated Feed):**
  * **ภาพกล้องสดพร้อม Overlay (`/api/latest-frame.jpg?t=<ts>`):** แสดงจุดรอบดวงตา, ค่า EAR, มุม Head Pitch (`READING_DOWN_OK` / `DROWSY`), และกรอบ YOLOv8n เมื่อยกมือถือ
  * **การ์ดสถานะสดและปุ่มควบคุม:** ป้ายสุขภาพคู่ (`POD_ONLINE` / `DESK_ONLINE`), เกจ EAR/PERCLOS, มุมก้มหลังค่อม, อุณหภูมิห้อง, แสงหน้าโต๊ะ, สถานะพัดลมและแท่นวางมือถือ, ปุ่ม **5s Calibrate (EAR & Neutral Pitch)**, ปุ่ม **End Session** และ **การ์ดสรุปคำแนะนำจาก Gemini AI**

* **แถว Historical (ตัวเลือก `session_id` และช่วงเวลา `1h` / `24h` / `7d` ผ่าน InfluxDB Flux):**
  * **กราฟ A (Dual-Axis — สมาธิและความง่วง):** แกน Y ซ้าย = `perclos` ($0\text{--}1.0$), แกน Y ขวา = `temp_c` ($20\text{--}40^\circ\text{C}$) พร้อมแถบสีพื้นหลังเมื่อพัดลมทำงาน (`fan_on_int == 1`) หรือแอบใช้มือถือ (`phone_distraction_int == 1`)
  * **กราฟ B (Dual-Axis — สรีรศาสตร์ท่านั่ง):** แกน Y ซ้าย = มุมก้มหลัง `pitch_deg` ($0\text{--}45^\circ$), แกน Y ขวา = มุมก้มศีรษะ `head_pitch_deg` พร้อมแถบเตือนช่วงนั่งหลังค่อม (`slouch_int == 1`)

---

## ตารางงบประมาณและรายการของที่ต้องเตรียมจริง (Idea B v2 — ทีม 6 คน)

| หมวดหมู่ | รายการอุปกรณ์ / วัสดุ | แหล่งที่มา | ค่าใช้จ่ายจริง (บาท) |
| :--- | :--- | :--- | :---: |
| **บอร์ด & กล้องหลัก** | `RPi 4 (4GB)` + `RPi Camera V2` (หรือ USB Webcam) + `ESP32` | ยืมวิชา *(ถ้าซื้อ USB Webcam เพิ่ม ~300 บ.)* | **0** *(หรือ 300)* |
| **เซนเซอร์ 5 ชนิด + Relay** | `MPU6050` (#42), `KY-018` (#16), `Ultrasonic` (#39), `KY-032` (#30), `KY-001` (#1), `KY-019` (#17) | ยืมจาก `ioT Sensor List` 100% | **0** |
| **Actuator & ระบบไฟ** | พัดลม USB $5\text{ V}$ Brushless (~60–100 บ.) + หัวชาร์จปลั๊กผนัง $5\text{ V}/2\text{ A}$ แยก (0 บ.) + Power Bank พกพาเลี้ยงพ็อด ESP32 (0 บ.) | ซื้อพัดลม / หัวชาร์จและ Power Bank ของที่บ้าน | **60 – 100** |
| **วัสดุโครงสร้าง** | แผ่นโฟมบอร์ด A3 + ฟิวเจอร์บอร์ดทำแท่นกล้องสูง $28\text{ cm}$ (~60 บ.) + คลิปหนีบปกเสื้อ (0 บ.) + ตัวต้านทาน $1\text{ k}\Omega/1.8\text{ k}\Omega$ + สาย Jumper (~40 บ.) | ร้านเครื่องเขียน / MR.DIY / แล็บ | **100** |
| | **รวมค่าใช้จ่ายจริงทั้งกลุ่ม** | | **160 – 500 บาท** *(หาร 6 คน $\approx 27\text{--}85\text{ บ./คน}$)* |

---

## คู่มือตอบคำถามสอบปากเปล่า & สรุปเกณฑ์ 25/25

1. **ลุกเดินออกจากเก้าอี้สายจะกระชากบอร์ดตกโต๊ะไหม และวัดหลังค่อมได้จริงเหรอ?** ไม่กระชากครับ เพราะเราย้าย `MCU-03` (ESP32 + `MPU6050` + `KY-018`) มาเป็น **พ็อดไร้สายหนีบปกเสื้อ/ไหล่** ไม่มีสายล่ามเก้าอี้เลย และวัดมุมก้มโน้มตัวไปข้างหน้าได้จริงแม้หลังลอยออกจากพนักพิง
2. **ก้มหน้าอ่านหนังสือแล้วค่า EAR ลดลง ระบบจะหาว่าหลับแล้วเปิดพัดลมมั่วไหม?** ไม่ครับ เพราะเราใช้ **3D Head Pitch (`solvePnP`)** ร่วมกับมุมกล้องเงย $+15^\circ$ เมื่อผู้เรียนก้มอ่านหนังสือในมุม $15^\circ\text{--}32^\circ$ ระบบจะลดเกณฑ์ EAR ลงเหลือ $0.55\times$ เพื่อกัน False Positive และพิสูจน์ผลด้วยคลิป **Hard-Negative ก้มอ่านหนังสือ 20 คลิป** ในข้อ 9.1
3. **ทำไมเปลี่ยน `DHT11` เป็น `KY-001` (`DS18B20`) บน RPi 4 และวาง `HC-SR04` ตรงไหนไม่ให้ติดหนังสือ?** `DS18B20` อ่านผ่าน Linux Kernel Driver `w1-gpio` จึงไม่เกิด Bit-Banging Checksum Error ขณะ CPU รัน MediaPipe/YOLO ส่วน `HC-SR04` ติดตั้งสูง $28\text{ cm}$ บนยอดแท่นกล้องให้ยิงข้ามแล็ปท็อปและหนังสือตรงเข้าหาหน้าอก/ศีรษะผู้เรียน
4. **ส่งภาพไปให้ Gemini Vision ตรวจสอบมือถือ ไม่ละเมิด Privacy เหรอ?** RPi 4 จะ **ครอปเฉพาะกรอบวัตถุที่ YOLO สงสัย (+15% padding) และเบลอพิกัดใบหน้าจาก MediaPipe ก่อนส่งขึ้นคลาวด์ทุกครั้ง** จึงไม่มีภาพหน้าผู้เรียนหลุดออกไปครับ
5. **Flux Query `union()` ไม่พังด้วย Schema Collision เหรอ?** ไม่พังครับ เพราะเติม **`|> toFloat()`** แปลงผล `max()` ของฟิลด์ `_int` เป็น `float` ก่อน `union()` พร้อมกรอง `session_id`, `group()` และ `sort()` เรียบร้อย

| ส่วนการประเมิน | เกณฑ์ที่ครอบคลุมใน Idea B v2 | คะแนนเต็ม | สถานะ |
| :--- | :--- | :-: | :-: |
| **Part 1: IoT Hardware** | 5 ชนิด (`MPU6050` I2C ไร้สาย, `KY-018` ADC1, `HC-SR04` ยกสูง+Divider, `KY-032` แท่นมือถือ, `KY-001` Kernel `w1-gpio`), Node 2 / GW 3, `KY-019` พัดลม 5V แยกปลั๊ก+Local Auto-Off | **5** | ปิดครบทุกจุดเสี่ยง |
| **Part 2: IoT Application** | Webcam $+15^\circ$ + Personalized EAR + 3D Head Pitch + Local IR-Gated YOLOv8n + Privacy Gemini Vision + CEW/Hard-Negative Eval | **6** | ปิดครบทุกจุดเสี่ยง |
| **Part 3: IoT Systems** | 6 Data/LWT Topics + 2 Control/Gate Topics + อธิบาย AI-in-MQTT, On-Prem Docker + SQLite, InfluxDB v2 (`toFloat()` Flux), Unified Web UI (Live Frame + `1h`/`24h`/`7d`) | **7** | ปิดครบทุกจุดเสี่ยง |
| **Part 4: Overall Project** | SDG 3.4 & 4.4, BOM โปร่งใส, Commercial Comparison, แผนวิดีโอ 5 นาที (5 ช็อตกระชับพร้อม Demo-Mode Label) | **7** | ปิดครบทุกจุดเสี่ยง |
| **รวมทั้งหมด** | | **25** | **เป้าหมาย: 24–25 / 25 คะแนน** |