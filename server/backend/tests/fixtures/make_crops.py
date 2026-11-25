"""Regenerate the 10 synthetic C5 sample crops in fixtures/crops/ (needs Pillow; not a backend dependency).

They stand in for the privacy crops the RPi sends (YOLO bbox +15 % padding, face blurred): 5 smartphone-like
objects and 5 desk look-alikes from the md design (calculator, notebook, pencil case, eraser, ruler).
They exercise the request/schema path, not detection accuracy; E3 (#29) measures accuracy on real frames.

    docker run --rm -v "$PWD:/w" -w /w python:3.12-slim sh -c "pip -q install pillow && python make_crops.py"
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).parent / "crops"
W, H = 320, 320


def _canvas(bg: tuple[int, int, int]) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), bg)
    return img, ImageDraw.Draw(img)


def _hand(d: ImageDraw.ImageDraw, x: int, y: int) -> None:
    skin = (224, 172, 140)
    d.ellipse((x - 70, y - 30, x + 70, y + 60), fill=skin)
    for i in range(4):
        d.rounded_rectangle((x - 60 + i * 32, y - 70, x - 38 + i * 32, y - 10), 10, fill=skin)


def phone(i: int) -> Image.Image:
    img, d = _canvas([(190, 180, 160), (120, 110, 100), (210, 205, 200), (90, 100, 120), (170, 150, 120)][i])
    _hand(d, 160, 250)
    body = [(20, 20, 20), (230, 230, 235), (40, 50, 90), (200, 160, 170), (30, 30, 30)][i]
    d.rounded_rectangle((105, 40, 215, 270), 18, fill=body, outline=(60, 60, 60), width=3)
    screen = [(40, 120, 200), (250, 250, 250), (30, 160, 120), (240, 200, 60), (200, 60, 80)][i]
    d.rounded_rectangle((113, 60, 207, 250), 8, fill=screen)
    d.ellipse((152, 46, 166, 56), fill=(10, 10, 10))  # front camera
    for r in range(4):  # app icons
        for c in range(3):
            x0, y0 = 122 + c * 30, 75 + r * 38
            d.rounded_rectangle((x0, y0, x0 + 20, y0 + 20), 5, fill=((r * 60) % 255, (c * 90) % 255, 180))
    return img


def calculator() -> Image.Image:
    img, d = _canvas((200, 195, 185))
    d.rounded_rectangle((90, 30, 230, 290), 12, fill=(50, 55, 60))
    d.rectangle((105, 45, 215, 85), fill=(170, 190, 160))
    d.text((150, 58), "1234.5", fill=(20, 20, 20))
    for r in range(5):
        for c in range(4):
            x0, y0 = 105 + c * 28, 100 + r * 36
            d.rounded_rectangle((x0, y0, x0 + 22, y0 + 26), 4, fill=(220, 220, 220) if c < 3 else (230, 120, 40))
    return img


def notebook() -> Image.Image:
    img, d = _canvas((150, 120, 90))
    d.rectangle((60, 40, 260, 290), fill=(245, 245, 235))
    for y in range(70, 290, 18):
        d.line((70, y, 250, y), fill=(150, 180, 220), width=1)
    d.line((95, 40, 95, 290), fill=(220, 100, 100), width=2)
    for y in range(55, 290, 25):
        d.ellipse((50, y, 66, y + 10), outline=(80, 80, 80), width=2)
    return img


def pencil_case() -> Image.Image:
    img, d = _canvas((210, 200, 185))
    d.rounded_rectangle((40, 110, 280, 220), 40, fill=(60, 90, 160))
    d.line((60, 125, 260, 125), fill=(200, 200, 200), width=4)
    d.rectangle((250, 118, 262, 140), fill=(180, 180, 180))
    return img


def eraser() -> Image.Image:
    img, d = _canvas((180, 170, 160))
    _hand(d, 160, 250)
    d.rounded_rectangle((115, 110, 205, 200), 10, fill=(245, 245, 245))
    d.rectangle((115, 140, 205, 175), fill=(40, 90, 200))
    return img


def ruler() -> Image.Image:
    img, d = _canvas((200, 190, 175))
    d.rectangle((20, 130, 300, 180), fill=(240, 230, 120), outline=(120, 110, 40), width=2)
    for i, x in enumerate(range(30, 300, 9)):
        d.line((x, 130, x, 145 if i % 5 else 155), fill=(30, 30, 30), width=1)
    return img


def main() -> None:
    OUT.mkdir(exist_ok=True)
    images = {f"phone_{i + 1}": phone(i) for i in range(5)}
    images |= {"calculator": calculator(), "notebook": notebook(), "pencil_case": pencil_case(), "eraser": eraser(), "ruler": ruler()}
    for name, img in images.items():
        img.filter(ImageFilter.GaussianBlur(0.6)).save(OUT / f"{name}.jpg", quality=85)
    print(f"wrote {len(images)} crops to {OUT}")


if __name__ == "__main__":
    main()
