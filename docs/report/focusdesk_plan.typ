// ============================================================
//  FocusDesk Build Plan
//  Compile:  typst compile focusdesk_plan.typ
//  Diagrams: ~/.claude/skills/typst-report/scripts/render.sh diagrams
// ============================================================

// ---------- Document info ----------
#let doc-title    = "FocusDesk Build Plan"
#let doc-title-th = "แผนการสร้างโต๊ะอ่านหนังสืออัจฉริยะ FocusDesk"
#let course       = "2110575 IoT Systems and Digital Solutions"
#let assignment   = "Final Project"
#let author-th    = "ภูวิศ พึ่งแผ่นดิน"
#let student-id   = "6733205721"

// ---------- Fonts ----------
#let thai-font   = "TH Sarabun New"
#let thai-scale  = 1.33em
#let thai-weight = "regular"

#let thai-run = regex("[\u{0E00}-\u{0E7F}]+")
#set document(title: doc-title, author: "Phoovich Phuengphaendin")
#set text(font: ("New Computer Modern", thai-font), size: 12pt, lang: "th")
#show thai-run: set text(size: thai-scale, weight: thai-weight)
#show math.equation: set text(font: ("New Computer Modern Math", thai-font))

#set page(
  paper: "a4",
  margin: (x: 2.2cm, y: 2.4cm),
  numbering: "1",
  header: context {
    if counter(page).get().first() > 1 [
      #set text(size: 9pt, fill: luma(110))
      #doc-title #h(1fr) #course
      #line(length: 100%, stroke: 0.4pt + luma(170))
    ]
  },
)
#set par(justify: false, leading: 0.85em, spacing: 1.2em)
#set heading(numbering: "1.1")
#show heading: set text(weight: "regular")
#show heading: it => block(above: 1.5em, below: 0.9em, strong(it))
#show heading.where(level: 1): set text(size: 17pt)
#show heading.where(level: 2): set text(size: 14pt)
#show heading.where(level: 3): set text(size: 12.5pt)

// ---------- Code ----------
#show raw: set text(font: ("New Computer Modern Mono", thai-font))
#show raw.where(block: true): set text(size: 9pt)
#show raw.where(block: true): block.with(fill: luma(240), inset: 10pt, radius: 4pt, width: 100%)
#show raw.where(block: false): box.with(fill: luma(240), inset: (x: 3pt), outset: (y: 3pt), radius: 2pt)

// ---------- Figures & tables ----------
#show figure: set block(above: 1.4em, below: 1.4em)
#set figure(supplement: [รูปที่], gap: 0.7em)
#show figure.where(kind: table): set figure(supplement: [ตารางที่])
#show figure.where(kind: table): set figure.caption(position: top)
#show figure.where(kind: raw): set figure(supplement: [โค้ด])
#show figure.caption: set text(size: 10.5pt)
#set table(
  stroke: 0.5pt + luma(150),
  inset: 6pt,
  align: left,
  fill: (_, y) => if y == 0 { luma(225) },
)
#show table: set text(size: 10.5pt)
#show table: set par(justify: false)
// A table never splits across pages, unless it repeats its header because it is taller than a page.
#show table: it => if it.children.any(c => c.func() == table.header) { it } else { block(breakable: false, it) }

// ---------- Helpers ----------
#let fig(path, cap, w: 100%) = figure(image(path, width: w), caption: cap)
#let keep(body) = block(breakable: false, width: 100%, body)
#let note(body) = block(
  fill: rgb("#eef4ff"), stroke: (left: 3pt + rgb("#3b6fd8")),
  inset: 10pt, radius: 2pt, width: 100%, body,
)
#let buy = box(fill: rgb("#fde68a"), inset: (x: 3pt), outset: (y: 2pt), radius: 2pt)[#text(size: 9pt)[*ต้องซื้อ*]]

// ============================================================
//  Title page
// ============================================================
#page(numbering: none, header: none)[
  #v(3cm)
  #align(center)[
    #text(size: 13pt, fill: luma(90))[#course — #assignment]
    #v(1.2cm)
    #text(size: 26pt)[*#doc-title*]
    #v(0.3cm)
    #text(size: 20pt)[*#doc-title-th*]
    #v(1.5cm)
    #line(length: 60%, stroke: 0.6pt)
    #v(0.8cm)
    #set text(size: 12.5pt)
    #grid(columns: (auto, auto), column-gutter: 14pt, row-gutter: 10pt, align: (right, left),
      [*ส่วนที่ 1*], [ความต่างระหว่างแบบใน md กับรายการอุปกรณ์จริง],
      [*ส่วนที่ 2*], [สถาปัตยกรรม การต่อสาย MQTT และ tech stack],
      [*ส่วนที่ 3*], [แผนสร้างทีละขั้นพร้อมเกณฑ์ผ่าน],
      [*กำหนดส่ง*], [2 ธันวาคม 2569 เวลา 09:00 น.],
    )
    #v(2.5cm)
    #text(size: 13pt)[#author-th #h(1.5em) #student-id]
  ]
]

#outline(title: [สารบัญ], indent: auto, depth: 2)
#pagebreak()

// ============================================================
= ภาพรวม
// ============================================================

== FocusDesk คืออะไร

FocusDesk คือโต๊ะอ่านหนังสือที่คอยดูผู้เรียนสามเรื่อง ได้แก่ อาการง่วง การนั่งหลังค่อม และการหยิบมือถือขึ้นมาเล่น กล้องบน Raspberry Pi 5 วัดการหลับตา (EAR, PERCLOS) และมุมก้มศีรษะ เพื่อแยก "ก้มอ่านหนังสือ" ออกจาก "หลับใน" การนั่งหลังค่อมดูจากระยะที่ `HC-SR04` วัดได้ร่วมกับมุมก้มศีรษะ ส่วน ESP32 วัดการเอนพนักเก้าอี้ การขยับตัว ความสว่าง และสถานะแท่นวางมือถือ เมื่อผู้เรียนง่วงหรือห้องร้อนเกิน 30 °C ระบบเปิดพัดลมผ่าน relay และปิดทันทีเมื่อผู้เรียนลุกจากโต๊ะ ข้อมูลทั้งหมดวิ่งผ่าน MQTT เข้า backend บนโน้ตบุ๊ก เก็บลง InfluxDB และแสดงบน web dashboard ทั้งแบบสดและย้อนหลัง ภาพที่ YOLO ไม่แน่ใจจะถูกครอปและเบลอใบหน้าก่อนส่งให้ Gemini ตรวจซ้ำ

== เอกสารนี้ใช้อย่างไร

เอกสารนี้เป็นแผนสำหรับคนในทีม ส่วนไฟล์ `docs/plan.md` เป็นแผนเดียวกันในรูป checklist สำหรับ AI agent ที่จะลงมือสร้าง ทั้งสองไฟล์ยึดกฎเดียวกัน

- *ไฟล์อ้างอิง*: `idea_b_v2_focusdesk.md` (แบบระบบ เรียกว่า md) และ `FocusDesk_Parts_List.xlsx` (อุปกรณ์ เรียกว่า xlsx)
- *เมื่อสองไฟล์ขัดกัน xlsx ชนะ* ทุกจุดที่เปลี่ยนจาก md อยู่ใน @tbl-changes
- *`KY-015` (DHT11) หมดสต็อก* ไม่ใช้ในทุกขั้นตอน
- *แถวสีเหลืองใน xlsx* คือของที่ยังไม่มีแต่ซื้อได้ ทุกขั้นที่ต้องใช้ของเหล่านี้มีป้าย #buy และมีทางสำรอง (fallback) ที่ใช้แค่ของที่มีอยู่แล้ว
- *ทุกขั้นจบด้วยเกณฑ์ผ่าน* ที่ตอบได้ว่าผ่านหรือไม่ผ่าน และไม่เริ่มขั้นถัดไปจนกว่าขั้นที่มันพึ่งพาจะผ่าน

// ============================================================
= ความต่างระหว่าง md กับ xlsx
// ============================================================

xlsx บรรยายแบบระบบรุ่นก่อน md v2 ส่วน md เปลี่ยนอุปกรณ์หลายตัวไปแล้ว ความต่างที่ใหญ่ที่สุดมีสามข้อ (1) แท่นวางมือถือใน xlsx ใช้ `KY-003` Hall คู่กับแม่เหล็ก ไม่ใช่ `KY-032` IR (2) relay `KY-019` ต่อกับ ESP32 ไม่ใช่ RPi (3) `MPU6050` อยู่ในพ็อดหนีบพนักเก้าอี้ที่ต่อสาย 0.8 m ไม่ใช่พ็อดไร้สายหนีบปกเสื้อ

#note[*`KY-001` ไม่อยู่ใน xlsx แต่ทีมมีแล้ว:* md เปลี่ยน DHT11 เป็น `KY-001` (DS18B20) ส่วน xlsx ยังไม่มีแถวของ `KY-001` ทีมยืนยันเมื่อ 25 พ.ย. 2569 ว่ามีของแล้ว แผนนี้จึงใช้ `KY-001` บน RPi ตามแบบใน md และควรเพิ่มแถวนี้ใน xlsx (ขั้น S1)]

#[
#show figure: set block(breakable: true)
#figure(
  table(
    columns: (auto, 1fr, 1fr, 1.2fr),
    table.header([*\#*], [*md เขียนว่า*], [*แผนนี้ใช้ (ตาม xlsx)*], [*ผลที่ตามมา*]),
    [X1], [`MPU6050` ในพ็อดไร้สายหนีบปกเสื้อ สาย 5 cm, 100 kHz, power bank], [พ็อดหนีบพนักเก้าอี้ สาย 4 แกนตีเกลียว ≤ 0.8 m, 50 kHz, ESP32 วางบนโต๊ะเลี้ยงด้วย USB], [พนักเก้าอี้แบบตายตัวไม่ขยับเมื่อก้มตัวไปข้างหน้า จึงตรวจหลังค่อมจากระยะ HC-SR04 + head pitch แทน (แบบ A, @sec-slouch) ส่วน `MPU6050` วัดการเอนพนักและการขยับตัว ต้องเดินสายให้ไม่เกี่ยวเวลาลุก],
    [X2], [แท่นมือถือ `KY-032` IR บน RPi `BCM17`], [`KY-003` Hall บน ESP32 `GPIO18` + แม่เหล็กหลังเคส], [สัญญาณปลุก YOLO ต้องข้าม MQTT (topic `desk/node/dock`) ช้าลงราว 50–300 ms (ประมาณ)],
    [X3], [`KY-019` บน RPi `BCM25`, ตัดพัดลมแบบ local บน RPi], [`KY-019` บน ESP32 `GPIO5`], [ESP32 ต้อง subscribe สถานะการนั่งจาก RPi และตัดพัดลมเองเมื่อข้อมูลเก่ากว่า 15 s],
    [X4], [DHT11 → `KY-001` บน RPi `BCM4`], [DHT11 หมด, `KY-001` ไม่อยู่ใน xlsx แต่ทีมมีแล้ว], [ใช้ตาม md: `KY-001` บน RPi `BCM4` ผ่าน kernel `w1-gpio` ไม่ต้องมีทางสำรอง],
    [X5], [sensor 5 ชนิด (มี `KY-032`, `KY-001`)], [`MPU6050`, `KY-018`, `KY-003`, `HC-SR04`, `KY-001`], [ยังครบ 5 ชนิด แต่ RPi เหลือ sensor 2 ตัว + กล้อง (md มี 3) ผ่านเกณฑ์ข้อ 1 และ 4 พอดี (@tbl-rubric)],
    [X6], [ประเมิน 60 คลิป (ง่วง/ปกติ/ก้มอ่าน อย่างละ 20) และภาพมือถือ 60–80 เฟรม], [160 คลิป (4 คน × (ง่วง 20 + ปกติ 20)) และภาพมือถือ 200 เฟรม], [คลิปก้มอ่านหนังสือไม่อยู่ใน xlsx เก็บไว้เป็นขั้นบังคับ E2b (ทีมยืนยันแล้ว) เพราะเป็นหลักฐานเดียวของ head-pitch compensation],
    [X7], [ทีม 6 คน], [xlsx คิดคลิปจาก 4 คน], [โควตาคลิปตาม xlsx],
    [X8], [MQTT 6 data/LWT + 2 cmd], [เพิ่ม `desk/node/dock`; ESP32 subscribe `desk_env`, `gw/status`, `fan/cmd`], [backend แปลง dock เป็น `desk_env.phone_docked_int` schema ฐานข้อมูลและ dashboard จึงไม่ต้องเปลี่ยน],
    [X9], [software มี DHT11 library], [ตัดออก ใช้ kernel `w1-gpio` อ่าน `KY-001`], [ไม่มี dependency เพิ่ม],
    [X10], [Raspberry Pi 4 4GB], [Raspberry Pi 5 8GB (บอร์ดที่ทีมมีจริง)], [CPU เร็วขึ้น FPS น่าจะสูงกว่าที่ xlsx คาด; 1-Wire ใช้ `w1-gpio-pi5`; ไฟ 3 A จำกัด USB รวม 600 mA],
    [X11], [ESP32 DevKit V1 (`GPIO22`/`25`/`34`)], [ESP32-S3-N16R8 (บอร์ดที่ทีมมีจริง)], [S3 ไม่มี `GPIO22`/`25`/`34` และ PSRAM ใช้ `GPIO26`–`37` จึงย้าย SCL→`47`, LDR→`4`, relay→`5`],
    [X12], [YOLOv8n NCNN `imgsz=320`], [YOLO11n NCNN `imgsz=320` (ทีมเลือกเมื่อ 29 พ.ย. 2569 จากผลขั้น C3)], [YOLOv8n ให้คะแนนมือถือในมือ (ค่ากลาง) 0.47–0.54 ทั้งที่ `imgsz` 320 และ 640 ซึ่งอยู่ในช่วง 0.30–0.60 ที่ต้องส่ง Gemini ส่วน YOLO11n ได้ 0.77 รูปแบบผลลัพธ์เหมือนกัน บนโน้ตบุ๊กช้ากว่าเล็กน้อย (24.6 กับ 27.4 fps ตอนยกมือถือ) ต้องวัดบน Pi ในขั้น E4],
    [X13], [Echo divider 1 kΩ อนุกรม / 1.8 kΩ ลง GND = 3.21 V], [1 kΩ อนุกรม / 1 kΩ + 220 Ω อนุกรมกันลง GND = 2.75 V (ขั้น H6, 30 พ.ย. 2569; ไม่ได้มาจาก xlsx)], [ทีมไม่มี 1.8 kΩ; 2.75 V ยังต่ำกว่า 3.3 V และ RPi อ่าน Echo ได้ถูกต้องในขั้น H6],
    [X14], [`KY-018` ต่อตามป้ายบนโมดูล (ใช้ตัวต้านทาน 10 kΩ บนโมดูล, AO, 3.3 V)], [ขา − ของโมดูล → 3V3, S → `GPIO4`, ขากลางไม่ต่อ และต่อ 10 kΩ ภายนอกจาก `GPIO4` ลง GND (ขั้น H3, 1 ธ.ค. 2569; ไม่ได้มาจาก xlsx)], [ตัวต้านทานบนโมดูลของทีมน่าจะขาด และ S↔− คือตัว LDR ถ้าต่อตามป้ายค่าจะกลับทิศ (@fig-wiring)],
  ),
  caption: [การเปลี่ยนแปลงจากแบบใน md ทั้งหมด],
) <tbl-changes>
]

ส่วนที่คงไว้ตาม md ได้แก่ กล้องเงย +15° บนแท่นสูง 28 cm, HC-SR04 บนยอดแท่นพร้อม divider ที่ขา Echo (ค่าตัวต้านทานเปลี่ยนตาม X13), MediaPipe EAR + `solvePnP` head pitch + calibration 5 วินาที, YOLO NCNN `imgsz=320` (รุ่นของโมเดลเปลี่ยนตาม X12), การครอปและเบลอหน้าก่อนส่ง Gemini, FastAPI + SQLite + InfluxDB v2 และ Flux ที่ใส่ `toFloat()` ก่อน `union()`

// ============================================================
= อุปกรณ์: มีแล้ว และต้องซื้อ
// ============================================================

#figure(
  table(
    columns: (auto, 1fr, auto, 1.4fr),
    [*แถว xlsx*], [*อุปกรณ์*], [*ราคา (บาท)*], [*ทางสำรองถ้ายังไม่ได้ของ*],
    [12 (เหลือง)], [พัดลม USB 5 V brushless], [60–100], [ให้ relay ตัดต่อไฟ 5 V ไปยังอุปกรณ์ USB ที่มีที่บ้าน (เช่นไฟ LED USB) อย่างน้อยต้องเห็น relay ดังคลิก ไฟ LED บนโมดูลติด และ dashboard แสดงสถานะพัดลม],
    [19 (เหลือง)], [แผ่นโฟมบอร์ด A3], [40], [แผ่นกล่องกระดาษลูกฟูก + เทปกาว ใช้ทำฐาน แท่นกล้อง และแท่นวางมือถือ],
    [10 (เหลือง)], [`KY-015` DHT11], [—], [ตัดทิ้ง ไม่ใช้],
  ),
  caption: [ของที่ต้องซื้อและทางสำรอง],
) <tbl-buy>

ของในแถวอื่นของ xlsx ถือว่ามีแล้ว ค่าใช้จ่ายตอนนี้คือสาย jumper 50 บาท ถ้าซื้อครบตาม @tbl-buy รวมเป็น 150–190 บาท (ไม่รวมเว็บแคม 0–300 บาทถ้ายืม RPi Cam V2 ไม่ได้) ควรสั่งซื้อในวันแรก แต่ไม่มีขั้นไหนรอของ เพราะทุกขั้นมีทางสำรอง

// ============================================================
= สถาปัตยกรรมระบบ
// ============================================================

#keep[
ระบบมีสามเครื่อง ตาม @fig-arch ESP32 อยู่ข้างเก้าอี้ RPi 5 อยู่บนฐานโต๊ะพร้อมกล้อง และโน้ตบุ๊กรัน Docker stack กล่องสีเหลืองคือของที่ต้องซื้อ

#fig("diagrams/01_architecture.png", [สถาปัตยกรรมระบบหลังปรับตาม xlsx], w: 100%) <fig-arch>
]

- *MCU-03 ESP32-S3-N16R8*: อ่าน `MPU6050` (การเอนพนักเก้าอี้และการขยับตัว), `KY-018` (แสง), `KY-003` (แท่นมือถือ) และคุม `KY-019` relay ของพัดลม ใช้ไฟ USB 5 V
- *MCU-01 Raspberry Pi 5*: รันกล้อง MediaPipe และ YOLO11n อ่าน `HC-SR04` (ระยะนั่ง) และ `KY-001` (อุณหภูมิ)
- *โน้ตบุ๊ก*: Mosquitto, FastAPI backend (fusion + SQLite), InfluxDB v2 และ web dashboard ทั้งหมดอยู่บน phone hotspot 2.4 GHz เพราะ ESP32 ใช้ได้แค่ 2.4 GHz

// ============================================================
= การต่อสายและขา
// ============================================================

#keep[
@fig-wiring แสดงการต่อสายทั้งสองบอร์ด และ @tbl-pins สรุปขาที่โค้ดต้องใช้

#fig("diagrams/02_wiring.png", [การต่อสาย ESP32 และ Raspberry Pi 5], w: 78%) <fig-wiring>
]

#figure(
  table(
    columns: (auto, auto, 1fr, 1.2fr),
    [*อุปกรณ์*], [*บอร์ด*], [*ขา*], [*หมายเหตุ*],
    [`MPU6050`], [ESP32], [SDA `GPIO21`, SCL `GPIO47`, VCC จากขา 3V3], [I2C `0x68`, `Wire.setClock(50000)`, `Wire.setTimeOut(50)`, สาย ≤ 0.8 m],
    [`KY-018`], [ESP32], [S `GPIO4` (ADC1), ขา − ต่อ 3V3, ขากลางไม่ต่อ, 10 kΩ จาก `GPIO4` ลง GND], [12-bit, สว่างขึ้นค่ามากขึ้น, `LIGHT_OK_MIN` = 2369],
    [`KY-003`], [ESP32], [S `GPIO18`, 3.3 V], [active-LOW, debounce 300 ms],
    [`KY-019`], [ESP32], [S `GPIO5`, VCC/GND จากหัวชาร์จ 5 V/2 A], [GND ร่วมกับ ESP32, พัดลมผ่าน COM–NO],
    [`HC-SR04`], [RPi], [5 V pin 2, Trig `BCM23`, Echo `BCM24`], [Echo ผ่าน 1 kΩ อนุกรม + 1 kΩ กับ 220 Ω อนุกรมกันลง GND],
    [`KY-001`], [RPi], [DQ `BCM4`, 3.3 V], [`dtoverlay=w1-gpio-pi5,gpiopin=4`],
    [`CAM-01`], [RPi], [USB (หรือ CSI)], [640×480, เงย +15°],
  ),
  caption: [ตารางขา (pin map)],
) <tbl-pins>

*ขาที่ห้ามใช้บน ESP32-S3-N16R8*: `GPIO19`/`20` (USB), `GPIO26`–`37` (flash + octal PSRAM), `GPIO0`/`3`/`45`/`46` (strapping) และ `GPIO43`/`44` (UART0) ขาที่เลือกไว้ทั้งหมดอยู่นอกกลุ่มนี้ และ LDR ต้องอยู่บน ADC1 (`GPIO1`–`10`) เพราะ ADC2 ใช้ไม่ได้ขณะเปิด Wi-Fi

*การต่อ `KY-018`*: LDR กับ 10 kΩ เป็น voltage divider โดยให้ LDR อยู่ฝั่ง 3V3 และตัวต้านทานอยู่ฝั่ง GND เมื่อสว่างขึ้น ความต้านทานของ LDR จะลดลง `ldr_raw` จึงเพิ่มขึ้น และ `light_ok_int` = 1 เมื่อ `ldr_raw` ≥ `LIGHT_OK_MIN` ในขั้น H3 แรงดันที่ขา S ค้างอยู่ที่ระดับขา − ขากลางอ่านได้ 0 V และค่าอ่านค้างที่ 0/4095 ส่วนมัลติมิเตอร์วัด S↔− ได้เป็นค่าของ LDR จึงสรุปว่าตัวต้านทานบนโมดูลน่าจะขาด และใช้ 10 kΩ ภายนอกแทน (X14) ด้วยเหตุผลเดียวกัน ถ้าต่อตามป้ายบนโมดูล (− ลง GND) LDR จะไปอยู่ฝั่ง GND ทำให้ยิ่งสว่างค่ายิ่งต่ำ และ `light_ok_int` กลับทิศ ผลวัดในขั้น H3 คือปิด LDR ได้ค่ากลาง 1569 (สูงสุด 1627) แสงห้องได้ 3120 (ต่ำสุด 3110) และโคมไฟได้ 3413 จึงตั้ง `LIGHT_OK_MIN` = (1627 + 3110) / 2 + 1 = 2369 (ปัดเศษลงก่อนบวก 1) ให้ค่าตอนปิดทุกค่าได้ 0 และค่าแสงห้องทุกค่าได้ 1

*แรงดันขา Echo*: HC-SR04 ส่ง Echo ที่ 5 V แต่ GPIO ของ RPi ทนได้ 3.3 V divider ให้แรงดัน

$ V_"out" = 5 "V" times (1.22 "k"Omega) / (1 "k"Omega + 1.22 "k"Omega) = 2.75 "V" $

ทีมไม่มีตัวต้านทาน 1.8 kΩ จึงใช้ 1 kΩ + 220 Ω = 1.22 kΩ แทน (X13) และไม่มีมัลติมิเตอร์ ขั้น H6 จึงตรวจแถบสีตัวต้านทานด้วยตาก่อนต่อเข้า `BCM24` ระยะที่อ่านได้ถูกต้องในขั้น H6 ยืนยันว่า RPi ยังอ่าน 2.75 V เป็น high

*อุณหภูมิจาก `KY-001`*: เปิด `dtoverlay=w1-gpio-pi5,gpiopin=4` ใน `/boot/firmware/config.txt` แล้วอ่าน `/sys/bus/w1/devices/28-*/temperature` (หน่วย m°C) ทุก 3 s ใน thread แยก kernel driver จัดการ timing เอง จึงไม่เกิด checksum error แบบ DHT11 ตอน CPU ทำงานหนัก ควรวาง sensor ห่างจาก RPi และพัดลม

// ============================================================
= MQTT และการไหลของข้อมูล
// ============================================================

#keep[
== Topics

@fig-mqtt แสดงว่าใครส่งและใครรับแต่ละ topic สีฟ้าคือ data/LWT สีเหลืองคือคำสั่ง

#fig("diagrams/03_mqtt.png", [ผู้ส่งและผู้รับของแต่ละ MQTT topic], w: 100%) <fig-mqtt>
]

#figure(
  table(
    columns: (auto, 1.3fr, auto, auto, 1.6fr),
    [*\#*], [*Topic*], [*ผู้ส่ง*], [*QoS / retain*], [*Payload*],
    [1], [`desk/node/posture_light`], [ESP32], [0, ทุก 1 s], [`chair_tilt_deg`, `motion_rms`, `ldr_raw`, `light_ok_int`],
    [2], [`desk/node/dock`], [ESP32], [1, retained], [`phone_docked_int` ส่งเมื่อเปลี่ยน],
    [3], [`desk/gw/desk_env`], [RPi], [0, ทุก 2 s], [`dist_cm`, `seated_int`, `too_close_int`, `temp_c`],
    [4], [`desk/vision/state`], [RPi], [0, ≈ 1 s], [`ear`, `head_pitch_deg`, `perclos`, `drowsy_int`, `phone_conf`, `yolo_active_int`, `fps`],
    [5], [`desk/ai/verify`], [backend], [1], [`using_phone_int`, `object_seen`, `latency_ms`],
    [6–7], [`desk/node/status`, `desk/gw/status`], [LWT], [1, retained], [`"online"` / `"offline"`],
    [C1], [`desk/fan/cmd`], [backend], [1], [`fan_on_int`, `reason` ส่งซ้ำทุก 5 s],
    [C2], [`desk/vision/light_gate`], [backend], [1, retained], [`light_ok_int`],
  ),
  caption: [MQTT topics หลังปรับ (keepalive 15 s)],
) <tbl-topics>

#keep[
== เส้นทางตรวจมือถือ

เมื่อยกมือถือออกจากแท่น ข้อมูลไหลตาม @fig-flow กล่องสีเหลืองคือจุดที่ภาพออกจาก RPi ซึ่งต้องครอปและเบลอหน้าก่อนทุกครั้ง

#figure(image("diagrams/04_data_flow.png", height: 13.5cm), caption: [เส้นทางตั้งแต่ยกมือถือจนถึงการพักเซสชัน]) <fig-flow>
]

#keep[
== กฎพัดลมสองชั้น

relay ย้ายมาอยู่บน ESP32 (X3) การตัดพัดลมเมื่อลุกจึงพึ่ง RPi ตัวเดียวไม่ได้แล้ว แผนนี้ใช้สองชั้นตาม @fig-fan ชั้นแรกคือ `decide_fan()` ใน backend ซึ่งเป็น pure function ทดสอบด้วย `pytest` ชั้นที่สองคือ guard บน ESP32 ที่ทำงานแม้ backend ล่ม

#figure(image("diagrams/05_fan_logic.png", height: 15.5cm), caption: [ตรรกะการสั่งพัดลมใน backend และ guard บน ESP32]) <fig-fan>
]

*เหตุผลที่ต้องมี guard บน ESP32*: (1) ถ้า backend หรือ Wi-Fi ล่มขณะพัดลมเปิด คำสั่งเก่าจะหมดอายุใน 15 s แล้ว relay ปล่อยเอง (2) ESP32 subscribe `desk/gw/desk_env` โดยตรง จึงตัดพัดลมเมื่อ `seated_int = 0` ได้โดยไม่ต้องรอ backend (3) LWT ของ RPi บอก ESP32 ว่ากล้องและ HC-SR04 หลุด เพื่อไม่เปิดพัดลมจากข้อมูลที่ไม่มีใครยืนยัน

== การตรวจหลังค่อม (แบบ A) <sec-slouch>

ทีมไม่ต้องการหนีบ sensor ไว้กับตัวผู้เรียน และพนักเก้าอี้แบบตายตัวไม่ขยับเมื่อก้มตัวไปข้างหน้า แผนนี้จึงดูหลังค่อมจากด้านหน้าด้วย sensor ที่มีอยู่แล้ว เมื่อผู้เรียนก้มตัว หน้าอกจะเข้าใกล้แท่นกล้อง (`dist_cm` ลดลง) และศีรษะก้มลง

+ ตอนกด Calibrate 5 วินาที (นั่งตัวตรง) backend เก็บ `dist_baseline_cm` และ `pitch_neutral`
+ นับเป็นท่าก้มเมื่อ ระยะลดลง ≥ 12 cm *และ* ศีรษะก้มเพิ่ม ≥ 10° พร้อมกัน (ค่า 12 cm เป็นค่าเริ่มต้น ปรับจริงในขั้น M5)
+ ถ้าค้างนาน 60 s (เดโม 5 s) ได้ `slouch_int = 1` และหายเมื่อนั่งตรงเกิน 3 s

เงื่อนไขสองข้อพร้อมกันกันกรณีโน้มตัวเข้าหาจอแต่หน้ายังตั้งตรง `MPU6050` บนพนักเก้าอี้ยังเป็น sensor I2C บน node ตามเกณฑ์ข้อ 1–3 และทำงานสองอย่าง คือวัดการเอนพนัก (`chair_tilt_deg`) และระดับการขยับตัว (`motion_rms`) ซึ่งแสดงบน dashboard และส่งให้ Gemini ใช้สรุปท้ายเซสชัน แต่ไม่ใช้สั่งพัดลม

// ============================================================
= Tech stack
// ============================================================

ทีมเลือก PlatformIO สำหรับ ESP32 ส่วนที่เหลือเป็นข้อเสนอที่เลือกให้ติดตั้งน้อยที่สุดและทดสอบได้โดยไม่ต้องมีฮาร์ดแวร์

#figure(
  table(
    columns: (auto, 1.3fr, 1fr),
    [*ชั้น*], [*เลือกใช้*], [*เหตุผล*],
    [ESP32 build], [PlatformIO, `espressif32`, `esp32-s3-devkitc-1` (16 MB flash, PSRAM `qio_opi`), framework Arduino, envs `node` / `i2c_scanner` / `native`], [ทีมเลือก; project เดียวมีทั้ง firmware จริง ตัว scan I2C และ unit test],
    [ESP32 libs], [`PubSubClient`, `ArduinoJson` v7, `Wire.h` อ่าน register ตรง], [`MPU6050` ใช้แค่ 2 register library เพิ่มไม่ได้ช่วย],
    [ESP32 test], [`pio test -e native` (Unity) กับ `lib/fan_guard`], [guard พัดลมคือกฎความปลอดภัยข้อเดียว ทดสอบบนโน้ตบุ๊กได้],
    [RPi], [Raspberry Pi OS (Debian 13 trixie) ที่ติดตั้งแล้ว, Python 3.13 venv], [ใช้ของเดิม ไม่ต้อง flash ใหม่; `RPi.GPIO` ใช้กับ Pi 5 ไม่ได้],
    [RPi libs], [`opencv-python-headless`, `mediapipe`, `ncnn`, `gpiozero` + `lgpio`, `paho-mqtt` 2, `httpx`], [`DistanceSensor` ของ gpiozero ตั้ง `max_distance=2` จำกัดเวลารอ Echo ลูปจึงไม่ค้าง],
    [YOLO], [`ultralytics` บนโน้ตบุ๊ก export เป็น NCNN `imgsz=320` แล้ว copy ไป RPi], [ไม่ต้องลง PyTorch บน Pi],
    [Server], [Docker Compose: `eclipse-mosquitto:2`, `influxdb:2.7`, backend Python 3.12], [ตาม md],
    [Backend], [`fastapi`, `uvicorn`, `paho-mqtt`, `influxdb-client`, `google-genai`, `pydantic` v2, `sqlite3`, `pytest`], [pydantic ตรวจรูปแบบ payload ที่ขอบระบบจุดเดียว],
    [Dashboard], [HTML + Tailwind CDN + Chart.js 4 + `chartjs-plugin-annotation`], [ไม่มี build step; plugin วาดแถบช่วงพัดลม/มือถือ/หลังค่อม],
    [AI], [Gemini `gemini-3.6-flash` + `response_schema`], [md เลือก `gemini-2.5-flash` แต่ API ตอบ 404 ในขั้น C5],
    [Eval / video], [`uv`, `pandas`, `scikit-learn`, MQTT Explorer, OBS Studio], [รันสคริปต์ประเมินได้โดยไม่ต้องตั้ง environment ถาวร],
  ),
  caption: [Tech stack],
) <tbl-stack>

// ============================================================
= เทียบกับเกณฑ์ให้คะแนน
// ============================================================

ตาม `IoT_Project_Metric` (25 คะแนน) @tbl-rubric บอกว่าแต่ละเกณฑ์ได้จากขั้นไหน สองเกณฑ์ไม่มีที่เหลือให้พลาดเลย คือ *ข้อ 1* (sensor ≥ 5 ชนิด เรามีพอดี 5) และ *ข้อ 4* (sensor บน gateway ≥ 2 ตัว เรามีพอดี `HC-SR04` กับ `KY-001`) ถ้า H6 หรือ H7 ไม่ผ่าน จะเสียคะแนนทั้งสองข้อ `KY-001` จึงเป็นของบังคับ ไม่ใช่ของเสริม

#figure(
  table(columns: (auto, 1.5fr, 1.2fr, 1fr),
    [*ข้อ*], [*เกณฑ์ (คะแนน)*], [*ได้จากขั้น*], [*ที่เหลือให้พลาด*],
    [1], [sensor ≥ 5 ชนิด (1)], [H2, H3, H4, H6, H7], [*ไม่มี* (พอดี 5)],
    [2], [I2C ≥ 1 (1)], [H1, H2 (`MPU6050`)], [พอ],
    [3], [sensor บน node ≥ 2 (1)], [H2, H3, H4 (3 ตัว)], [เหลือ 1],
    [4], [sensor บน gateway ≥ 2 (1)], [H6, H7 (2 ตัว)], [*ไม่มี* (พอดี 2)],
    [5], [actuator ≥ 1 (1)], [H5 (`KY-019` + พัดลม)], [ควรซื้อพัดลม],
    [6], [กล้อง (1)], [H8], [พอ],
    [7.1], [OpenCV / pretrained model (1)], [C1–C3], [พอ],
    [7.2], [AI service (1)], [C5 (Gemini)], [พอ],
    [8], [ผลภาพเปลี่ยนพฤติกรรมระบบ (1)], [M5 (ง่วง → พัดลม), M7 (มือถือ → พักเซสชัน)], [พอ],
    [9.1], [fps + accuracy (1)], [E1–E4], [พอ],
    [9.2], [เคสสำเร็จ + ล้มเหลว (1)], [E5 + คลิปจาก E2/E3], [พอ],
    [10], [MQTT ≥ 3 topics + อธิบายหน้าที่ (3)], [M2–M4 + สไลด์ใน P1], [พอ],
    [11], [server รับข้อมูลจาก queue (1)], [M1, M4, M5], [พอ],
    [12], [time-series DB (1)], [M4, D2], [พอ],
    [13], [dashboard สด + ย้อนหลัง (2)], [D1, D2], [พอ],
    [14.1–14.5], [สไลด์ (5)], [P1, P2], [ส่ง 2 ธ.ค. 09:00],
    [15], [วิดีโอ ≈ 5 นาที (2)], [V1, V2], [ส่ง 2 ธ.ค. 09:00],
  ),
  caption: [เกณฑ์ให้คะแนนกับขั้นที่ได้คะแนน],
) <tbl-rubric>

// ============================================================
= แผนสร้างทีละขั้น
// ============================================================

#keep[
แผนแบ่งเป็น 8 phase ตาม @fig-plan ลำดับตามที่ทีมกำหนด (hardware → CV/AI → MQTT/server/DB → dashboard → evaluation → video) และเพิ่ม phase P สำหรับสไลด์ เพราะเกณฑ์ข้อ 14 ต้องส่งสไลด์ภายในเวลาเดียวกับวิดีโอ การอัดคลิปประเมินเริ่มได้ตั้งแต่วันที่ 2 เพราะต้องการแค่กล้อง

#fig("diagrams/06_plan.png", [ลำดับ phase และวันทำงาน (วันที่ 1 = 25 พ.ย. 2569)], w: 100%) <fig-plan>
]

ตารางต่อไปนี้ย่อแต่ละขั้น รายละเอียดไฟล์ที่แก้และ dependency อยู่ใน `docs/plan.md`

#figure(
  table(columns: (auto, 1fr, 1.5fr),
    [*ขั้น*], [*ทำอะไร*], [*เกณฑ์ผ่าน*],
    [S1], [ยืนยันว่ามีของทุกแถวที่ไม่เหลืองใน xlsx (บอกในแชตได้ ไม่ต้องติ๊กไฟล์)], [ได้คำยืนยัน; ของที่ขาดถูกย้ายไปตารางของที่ต้องซื้อพร้อมทางสำรอง],
    [S2], [สร้างโครง repo, `.gitignore`, `.env.example`], [`git check-ignore .env` exit 0],
    [S3 ✓], [hotspot `Phoovich` (iPhone) + Pi 5 `cedt-pi` ที่ตั้งไว้แล้ว], [ผ่านแล้ว 25 พ.ย.: ping 0% loss, `aarch64`; ก่อน M2 เปิด Maximize Compatibility ให้ ESP32 ใช้ 2.4 GHz],
    [S4 #buy], [ซื้อพัดลม, โฟมบอร์ด A3], [ได้ของ หรือเลือกทางสำรองแต่ละชิ้นแล้ว],
  ),
  caption: [Phase S — เตรียมงาน (วันที่ 1)],
)

#figure(
  table(columns: (auto, 1fr, 1.5fr),
    [*ขั้น*], [*ทำอะไร*], [*เกณฑ์ผ่าน*],
    [H1 ✓], [I2C scanner ผ่านสาย 0.8 m ที่ 50 kHz], [`pio run -e i2c_scanner` สำเร็จ; serial เห็น `0x68` 10/10 ครั้ง],
    [H2], [การเอนพนัก + การขยับตัว ติดพ็อดที่พนักเก้าอี้], [เอียงพ็อด 20° บนโต๊ะอ่านได้ ±3°; เก้าอี้ว่าง 10 นาทีค่าเลื่อน ≤ 1°; นั่งนิ่ง vs ขยับตัว `motion_rms` ต่างกัน ≥ 3 เท่า; I2C error = 0],
    [H3 ✓], [`KY-018` บน `GPIO4` + 10 kΩ ลง GND], [ปิดมือ vs เปิดโคมไฟ ต่างกัน > 1000 counts (วัดได้ 1844); ตั้ง `LIGHT_OK_MIN` = 2369],
    [H4], [`KY-003` + แม่เหล็ก + แท่นมือถือ], [วาง/ยก 20 รอบ ได้ transition ครบ 40 ครั้ง ไม่สั่น],
    [H5 #buy], [`KY-019` + ไฟพัดลมแยก], [HIGH พัดลมหมุน LOW หยุด; toggle 50 ครั้ง ESP32 ไม่ reset (fallback: relay คลิก + LED)],
    [H6 ‡], [`HC-SR04` + divider], [ตรวจ divider ด้วยตาก่อนต่อ; 15/30/60/80 cm คลาดไม่เกิน ±3 cm; ไม่มีเป้า 1000 ครั้งไม่ค้าง],
    [H7 ‡], [`KY-001` ผ่าน `w1-gpio`], [มี `/sys/bus/w1/devices/28-*`; อ่านค่าได้ 5/5 ครั้ง; thread อ่านทุก 3 s ทำให้ fps กล้องเปลี่ยนไม่เกิน 1],
    [H8], [กล้อง 640×480], [OpenCV ได้ ≥ 25 fps (ยังไม่ inference)],
    [H9 #buy], [ฐาน แท่น 28 cm กล้อง +15°], [นั่งพร้อมเปิดโน้ตบุ๊ก `dist_cm` < 90; เก้าอี้ว่าง > 90; หน้าอยู่ในเฟรม (fallback: กระดาษลูกฟูก)],
  ),
  caption: [Phase H — ฮาร์ดแวร์ (วันที่ 1–2) ‡ = ห้ามพลาด เพราะกระทบเกณฑ์ข้อ 1 และ 4],
)

#figure(
  table(columns: (auto, 1fr, 1.5fr),
    [*ขั้น*], [*ทำอะไร*], [*เกณฑ์ผ่าน*],
    [C1], [MediaPipe EAR บน RPi], [≥ 12 fps ตอน YOLO ปิด; EAR ลืมตา − หลับตา ≥ 0.08],
    [C2], [head pitch, calibration 5 s, PERCLOS], [คลิปหลับตา / ก้มอ่าน / มองตรง ได้ `drowsy_int` = 1 / 0 / 0],
    [C3], [YOLO11n NCNN เปิดตามแท่นมือถือ], [ถือมือถือ conf > 0.60 ใน ≥ 8/10 เฟรม; บันทึก fps ทั้งสองสถานะ],
    [C4], [ครอป + เบลอหน้า], [20 ภาพที่บันทึก ตรวจไม่พบใบหน้าเลยทั้ง 20],
    [C5], [Gemini verify + session coach], [10/10 ตอบ JSON ตาม schema; p95 < 5 s; coach ได้ข้อความไทยไม่ว่าง],
  ),
  caption: [Phase C — CV/AI (วันที่ 2–4)],
)

#figure(
  table(columns: (auto, 1fr, 1.5fr),
    [*ขั้น*], [*ทำอะไร*], [*เกณฑ์ผ่าน*],
    [M1], [Docker Compose stack], [`docker compose ps` ทุกตัว running; pub/sub ทดสอบผ่าน; InfluxDB health `pass`],
    [M2], [MQTT บน ESP32 + guard], [`pio test -e native` ผ่าน; posture_light 1.0 ± 0.2 Hz; ถอดไฟ ESP32 แล้ว status เป็น offline ใน 25 s],
    [M3], [MQTT บน RPi + systemd], [desk_env 0.5 ± 0.1 Hz; ยกมือถือแล้ว `yolo_active_int` = 1 ใน 1 s; reboot แล้วกลับมาใน 90 s],
    [M4], [ingest → InfluxDB], [รัน 5 นาที Flux ได้ทุก field; log ไม่มี `field type conflict`],
    [M5], [fusion + คำสั่งพัดลม + หลังค่อม], [`pytest` พัดลม 6 กรณี และหลังค่อม 5 กรณีผ่าน; ก้มตัวแล้ว `slouch_int` = 1 ใน 6 s (เดโม); ลุก → ปิด ≤ 2 s; หยุด backend → ปิด ≤ 15 s; ถอด RPi → ปิด ≤ 25 s],
    [M6], [SQLite state], [restart backend แล้ว session และ baseline ยังอยู่],
    [M7], [REST + WebSocket], [ภาพล่าสุดอายุ < 3 s; verify-phone publish ผล; WS ≥ 1 msg/s; history 3 ช่วงตอบ 200],
  ),
  caption: [Phase M — MQTT, server, DB (วันที่ 3–4)],
)

#figure(
  table(columns: (auto, 1fr, 1.5fr),
    [*ขั้น*], [*ทำอะไร*], [*เกณฑ์ผ่าน*],
    [D1], [แถว real-time], [ทุกการ์ดอัปเดตใน 2 s หลังเปลี่ยนสถานะจริง (ถ่าย screenshot)],
    [D2], [แถวย้อนหลัง 1h/24h/7d], [seed ข้อมูล 7 วัน แล้วกราฟ A (PERCLOS + อุณหภูมิ) และ B (`dist_delta_cm` + head pitch) ขึ้นครบทั้ง 3 ช่วงพร้อมแถบสี],
    [D3], [ปุ่ม Calibrate / End Session + การ์ด AI], [End Session แล้วการ์ด coach ขึ้นใน 10 s],
  ),
  caption: [Phase D — Dashboard (วันที่ 4–5)],
)

#figure(
  table(columns: (auto, 1fr, 1.5fr),
    [*ขั้น*], [*ทำอะไร*], [*เกณฑ์ผ่าน*],
    [E1], [CEW ภาพนิ่ง EAR threshold 0.22], [`cew.json` มี accuracy, P/R/F1, confusion matrix และจำนวนภาพที่หาหน้าไม่เจอ],
    [E2], [160 คลิป (4 คน × 40)], [`clips.csv` 160 แถว แบ่ง 80/80; `clips.json` มี P/R/F1 รายคนและรวม],
    [E2b], [คลิปก้มอ่าน ≥ 20 (จาก md, บังคับ)], [รายงาน false-positive rate ขณะก้มอ่าน],
    [E3], [ภาพมือถือ 200 เฟรม รวมของคล้ายมือถือ], [accuracy ของ YOLO อย่างเดียว vs YOLO + Gemini],
    [E4], [FPS YOLO ปิด vs เปิด], [≥ 60 s ต่อสถานะ, mean ± std; ผ่าน benchmark checklist ก่อนใส่รายงาน],
    [E5], [คลิปเคสพลาด 4 แบบ], [แว่นสะท้อน, ห้องมืด, หันข้าง > 45°, มือถือใต้โต๊ะ พร้อม log ผลระบบ],
  ),
  caption: [Phase E — การประเมินผล (วันที่ 2–6)],
)

#figure(
  table(columns: (auto, 1fr, 1.5fr),
    [*ขั้น*], [*ทำอะไร*], [*เกณฑ์ผ่าน*],
    [P1], [สไลด์ตามเกณฑ์ 14.1–14.5 จากเนื้อหา Part 4 ใน md ปรับตาม @tbl-changes], [มีสไลด์ครบ 14.1–14.5; SDG 2–3 ข้อ (3.4, 4.4); ใช้ @fig-arch; สไลด์ MQTT อธิบายหน้าที่ทุก topic; ตัวเลขตรงกับ `eval/results`],
    [P2], [ส่งสไลด์], [อัปโหลด PDF ก่อน 2 ธ.ค. 2569 09:00],
  ),
  caption: [Phase P — สไลด์นำเสนอ (วันที่ 5–7 ทำคู่กับวิดีโอ)],
)

#figure(
  table(columns: (auto, 1fr, 1.5fr),
    [*ขั้น*], [*ทำอะไร*], [*เกณฑ์ผ่าน*],
    [V1], [shot list ปรับตาม X1–X3 (ช็อตหลังค่อม = ก้มตัวเข้าหาโต๊ะ ไม่ต้องหนีบ sensor)], [ทุกเกณฑ์ 1–15 มีอย่างน้อย 1 ช็อต; มีป้าย demo-mode],
    [V2], [ถ่ายและตัดต่อ], [`ffprobe` ≤ 300 s; อัปโหลดก่อน 2 ธ.ค. 2569 09:00],
  ),
  caption: [Phase V — วิดีโอ (วันที่ 6–7)],
)

*เส้นทางวิกฤต (critical path)*: S3 → H6/H8 → C1 → C2 → C3 → M3 → M5 → D1 → V1 → V2 โดยทำ P1 → P2 คู่กันในวันที่ 5–7 ถ้าขั้นใดในเส้นนี้ช้า วันส่งจะเลื่อนตาม ส่วนการซื้อของไม่อยู่บนเส้นนี้ เพราะทุกชิ้นมีทางสำรอง

// ============================================================
= การตัดสินใจที่ทีมยืนยันแล้ว (25 พ.ย. 2569)
// ============================================================

+ *`KY-001` มีแล้ว* ใช้ตาม md บน RPi และเป็นของบังคับตามเกณฑ์ข้อ 1 และ 4
+ *เก็บคลิปก้มอ่านหนังสือ (E2b)* เป็นขั้นบังคับ
+ *หลังค่อมใช้แบบ A* ดูจากระยะ `HC-SR04` + มุมก้มศีรษะ ไม่หนีบ sensor กับตัวผู้เรียน (@sec-slouch)
+ *ใช้ PlatformIO* สำหรับ ESP32 ส่วน stack อื่นตาม @tbl-stack

// ============================================================
= สรุป
// ============================================================

แผนนี้สร้าง FocusDesk จากอุปกรณ์ที่ทีมมีจริงตาม xlsx โดยไม่ใช้ `KY-015` มีการเปลี่ยนจาก md 11 จุด จุดใหญ่คือแท่นมือถือใช้ `KY-003` + แม่เหล็ก, relay อยู่บน ESP32 พร้อม guard ตัดพัดลมเอง และหลังค่อมดูจาก `HC-SR04` + มุมก้มศีรษะ โดย `MPU6050` ติดพนักเก้าอี้วัดการเอนและการขยับตัว `KY-001` ใช้ตาม md เพราะทีมมีแล้ว ของที่ต้องซื้อเหลือสองชิ้น (พัดลม โฟมบอร์ด) และทุกชิ้นมีทางสำรองที่ใช้ของที่มีอยู่ แผนมี 38 ขั้นใน 8 phase และทุกเกณฑ์ใน @tbl-rubric มีขั้นที่รับผิดชอบ แต่ละขั้นจบด้วยเกณฑ์ที่วัดได้ว่าผ่านหรือไม่ผ่าน

#v(1em)
#text(size: 10pt, fill: luma(90))[*อ้างอิง:* `IoT_Project_Metric_2026_1` (Term Project Criteria) · `idea_b_v2_focusdesk.md` · `FocusDesk_Parts_List.xlsx` (sheet Hardware, Software & Services, Evaluation Data) · `docs/plan.md`]
