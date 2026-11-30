"""MQTT topic names. Must match docs/plan.md §1.3, firmware/src/node/topics.h, gateway/topics.py."""

POSTURE_LIGHT = "desk/node/posture_light"
DOCK = "desk/node/dock"
NODE_STATUS = "desk/node/status"
DESK_ENV = "desk/gw/desk_env"
VISION_STATE = "desk/vision/state"
GW_STATUS = "desk/gw/status"
AI_VERIFY = "desk/ai/verify"
FAN_CMD = "desk/fan/cmd"
LIGHT_GATE = "desk/vision/light_gate"
CALIBRATE = "desk/vision/calibrate"

SUBSCRIBE = [POSTURE_LIGHT, DOCK, NODE_STATUS, DESK_ENV, VISION_STATE, GW_STATUS]
