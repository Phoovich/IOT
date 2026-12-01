# SYNTHETIC E3 fixture (not real results)

`phone_synthetic.csv` tests `eval/phone_eval.py` only. Its frames are the 10 synthetic drawings in
`server/backend/tests/fixtures/crops/` (made by `make_crops.py`: drawn phones and desk objects, no person), and
every `yolo_conf` was chosen by hand to cover the three bands (> 0.60, 0.30-0.60, < 0.30), not a YOLO output.
Two rows have no frame: one band row whose crop was refused, one frame with no box. Numbers from this
fixture say nothing about FocusDesk's accuracy; E3's real 200 rows come from `python vision.py e3` on the Pi.
