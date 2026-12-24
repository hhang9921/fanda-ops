"""Check the actual macOS launcher icon in an ICNS, application, or read-only DMG."""
from pathlib import Path
import argparse
import plistlib
import subprocess
import tempfile

from PIL import Image, ImageChops


def require(ok, message):
    if not ok:
        raise SystemExit("图标验收失败 — " + message)


def check(path, temp):
    if path.suffix == ".app":
        contents = path / "Contents"
        info = plistlib.loads((contents / "Info.plist").read_bytes())
        path = contents / "Resources" / info["CFBundleIconFile"]
        if not path.suffix:
            path = path.with_suffix(".icns")
    icons = temp / "launcher.iconset"
    subprocess.run(["iconutil", "-c", "iconset", path, "-o", icons], check=True)
    image = Image.open(icons / "icon_512x512@2x.png").convert("RGBA")
    require(image.size == (1024, 1024), f"画布 {image.size}")
    alpha = image.getchannel("A").point(lambda x: 255 if x >= 128 else 0)
    bounds = alpha.getbbox()
    require(bounds == (100, 100, 924, 924), f"底座边界 {bounds}")
    require(image.getpixel((512, 150)) == (255, 255, 255, 255), "底座应为白色")
    # Both Fanda purples have a stronger blue channel than green.
    diff = ImageChops.subtract(image.getchannel("B"), image.getchannel("G"))
    mark = ImageChops.multiply(alpha, diff.point(lambda v: 255 if v >= 30 else 0))
    box = mark.getbbox()
    require(box is not None, "缺少紫色图形")
    x, y, right, bottom = box
    size = max(right - x, bottom - y)
    require(abs(size - 480) <= 3, f"内图最长边 {size} px")
    require(max(abs(x + right - 1024), abs(y + bottom - 1024)) <= 6, f"内图偏移 {box}")
    print(f"通过 — {path.name}，底座 824 px，内图 {size} px，居中")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    path = parser.parse_args().artifact.resolve(strict=True)
    with tempfile.TemporaryDirectory() as work:
        temp = Path(work)
        if path.suffix != ".dmg":
            check(path, temp)
            return
        mount = temp / "volume"
        subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse",
                        "-mountpoint", mount, path], check=True)
        try:
            apps = [p for p in mount.glob("*.app") if not p.is_symlink()]
            require(len(apps) == 1, "DMG 根目录应有一个应用包")
            check(apps[0], temp)
        finally:
            subprocess.run(["hdiutil", "detach", mount], check=True)


if __name__ == "__main__":
    main()
