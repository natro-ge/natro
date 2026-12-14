"""Makes desktop/src/body.ts, the figure the PC's Gym panel colours as a heat map, from MuscleMap's male figures
(https://github.com/Jsplice/MuscleMap, MIT): its packages/assets/src/male-front.ts and male-back.ts.

    python scripts/make-body.py <MuscleMap checkout>

Its muscle groups become the 20 the panel shows (server/natro_agent/gym_heat.py); its chest, one shape a side, is cut
in two, upper and lower, at 42% of its height, with a line between.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

GROUPS = {"TRAPEZIUS": "traps", "RHOMBOIDS": "rhomboids", "LATS": "lats", "BACK_LOWER": "lower_back",
          "SHOULDERS_FRONT": "front_delts", "SHOULDERS_SIDE": "side_delts", "SHOULDERS_REAR": "rear_delts",
          "TRICEPS": "triceps", "BICEPS": "biceps", "FOREARMS": "forearms", "CORE": "abs", "OBLIQUES": "obliques",
          "QUADS": "quads", "HAMSTRINGS": "hamstrings", "GLUTES": "glutes", "ABDUCTORS": "abductors",
          "ADDUCTORS": "adductors", "CALVES": "calves"}
CHEST_CUT = 0.42
VIEW_BOX = "190 50 644 1390"  # the figure without the empty canvas around it


def view(path):
    text = path.read_text(encoding="utf-8")
    body = re.findall(r'\{ id: "BODY", side: "[A-Z]+", d: "([^"]+)"', text)
    muscles, lines = [], []
    for group, _side, _id, d in re.findall(r'\{ group: "([A-Z_]+)", side: "([A-Z]+)", id: "([A-Z_]+)", d: "([^"]+)"',
                                           text):
        if group == "CHEST":
            numbers = [float(n) for n in re.findall(r"-?\d+\.?\d*", d)]
            xs, ys = numbers[0::2], numbers[1::2]
            x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
            cut = round(y0 + (y1 - y0) * CHEST_CUT, 1)
            muscles.append({"key": "upper_chest", "d": d, "clip": [x0 - 5, y0 - 5, x1 - x0 + 10, cut - y0 + 5]})
            muscles.append({"key": "lower_chest", "d": d, "clip": [x0 - 5, cut, x1 - x0 + 10, y1 - cut + 5]})
            lines.append({"d": d, "x1": x0, "x2": x1, "y": cut})
        elif group in GROUPS:
            muscles.append({"key": GROUPS[group], "d": d})
        else:
            raise SystemExit(f"MuscleMap has a group this doesn't know: {group}")
    return {"body": body, "muscles": muscles, "lines": lines}


def main():
    source = Path(sys.argv[1])
    assets = source / "packages" / "assets" / "src"
    commit = subprocess.run(["git", "-C", str(source), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    licence = (source / "LICENSE").read_text(encoding="utf-8").strip()
    figures = {"front": view(assets / "male-front.ts"), "back": view(assets / "male-back.ts")}
    out = Path(__file__).resolve().parent.parent / "desktop" / "src" / "body.ts"
    notice = "\n".join(f"// {line}".rstrip() for line in licence.splitlines())
    out.write_text(
        "// The figure the Gym panel colours (GymHeat.svelte): MuscleMap's male figures, front and back, with its chest\n"
        "// cut into upper and lower. Made by scripts/make-body.py from https://github.com/Jsplice/MuscleMap at\n"
        f"// {commit}; don't edit it here.\n//\n{notice}\n\n"
        "export type Muscle = { key: string; d: string; clip?: number[] }\n"
        "export type Figure = { body: string[]; muscles: Muscle[]; lines: { d: string; x1: number; x2: number; y: number }[] }\n\n"
        f"export const VIEW_BOX = '{VIEW_BOX}'\n\n"
        f"export const FIGURES: Record<'front' | 'back', Figure> = {json.dumps(figures, separators=(',', ':'))}\n",
        encoding="utf-8")
    print(f"{out}: {out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
