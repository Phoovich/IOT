# FocusDesk

Read `docs/plan.md` before any work. It is the source of truth for pins, MQTT topics, payloads, the InfluxDB schema, and the step order.

- Work one step at a time. A step is done only when its pass check passes; tick its box in `docs/plan.md`.
- Never use KY-015 (DHT11).
- Topic names must match in `firmware/src/node/topics.h`, `gateway/topics.py`, and `server/backend/app/topics.py`.
- `[HUMAN]` steps need hardware: prepare commands, ask the operator to run them, and judge from their pasted output.
