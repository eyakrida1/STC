"""Draw every mapped field on its blank form, for visual checking."""
import sys
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.formmaps import FORMS  # noqa: E402

COLOURS = {"line": (0, 90, 255), "box": (0, 150, 60), "comb": (170, 0, 200), "code": (230, 100, 0), "checks": (230, 0, 0)}


def main(out: str = str(ROOT / "out/field_overlays")) -> None:
    target = Path(out)
    target.mkdir(parents=True, exist_ok=True)
    for form in FORMS.values():
        for page in form["pages"]:
            image = Image.open(ROOT / "blank_forms" / page.ref).convert("RGB")
            image = image.resize((image.width // 2, image.height // 2))
            draw = ImageDraw.Draw(image)
            for field in page.fields:
                quads = [o["quad"] for o in field["options"]] if field["kind"] == "checks" else field["segments"]
                for quad in quads:
                    draw.line([*quad, quad[0]], fill=COLOURS[field["kind"]], width=2)
                if len(page.fields) < 60:
                    x, y = quads[0][0]
                    draw.text((x + 2, y + 1), field["key"], fill=COLOURS[field["kind"]])
            image.save(target / page.ref)
    print(f"overlays written to {target}")


if __name__ == "__main__":
    main(*sys.argv[1:])
