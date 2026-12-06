#!/usr/bin/env python3
"""Завантажує фото товарів і складає їх у спрайт-листи по категоріях.

Читає data/prices.json, пише site/img/<n>.webp і site/prices.json,
де кожен товар отримує поле "sp": [номер листа, номер клітинки].
Завантажені фото кешуються в data/img_cache, тому наступні запуски швидкі.
"""
import hashlib
import io
import json
import shutil
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "prices.json"
CACHE = ROOT / "data" / "img_cache"
OUT_DIR = ROOT / "site" / "img"
OUT_JSON = ROOT / "site" / "prices.json"
CELL = 160      # розмір фото в пікселях
COLS = 10       # фото в рядку листа
PER_SHEET = 100  # фото на лист
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


def cache_path(url):
    return CACHE / (hashlib.sha1(url.encode()).hexdigest() + ".webp")


def fetch(url):
    p = cache_path(url)
    if p.exists():
        return True
    if not url.startswith("http"):
        return False
    raw = None
    for i in range(4):  # сервери фото інколи відповідають 503 під навантаженням
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
            break
        except Exception as e:  # noqa: BLE001
            if i == 3:
                print(f"  ! {url}: {e}", file=sys.stderr)
                return False
            time.sleep(3 * (i + 1))
    try:
        im = Image.open(io.BytesIO(raw))
        im = im.convert("RGBA")
        im.thumbnail((CELL, CELL), Image.LANCZOS)
        bg = Image.new("RGB", (CELL, CELL), "white")
        bg.paste(im, ((CELL - im.width) // 2, (CELL - im.height) // 2), im)
        bg.save(p, "WEBP", quality=70)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"  ! {url}: {e}", file=sys.stderr)
        return False


def main():
    data = json.loads(SRC.read_text(encoding="utf-8"))
    items = data["items"]
    CACHE.mkdir(parents=True, exist_ok=True)
    urls = sorted({i["img"] for i in items if i.get("img")})
    todo = [u for u in urls if not cache_path(u).exists()]
    print(f"Фото: {len(urls)}, завантажити нових: {len(todo)}")
    with ThreadPoolExecutor(8) as ex:
        for n, _ in enumerate(ex.map(fetch, todo), 1):
            if n % 500 == 0:
                print(f"  {n}/{len(todo)}")

    # листи по категоріях: товари однієї категорії лежать поруч
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True)
    by_cat = {}
    for it in items:
        it.pop("sp", None)
        if it.get("img") and cache_path(it["img"]).exists():
            by_cat.setdefault(it["cat"], []).append(it)
    sheet_no, total_bytes = 0, 0
    for cat, lst in by_cat.items():
        for start in range(0, len(lst), PER_SHEET):
            chunk = lst[start:start + PER_SHEET]
            rows = (len(chunk) + COLS - 1) // COLS
            cols = min(COLS, len(chunk))
            sheet = Image.new("RGB", (cols * CELL, rows * CELL), "white")
            for k, it in enumerate(chunk):
                with Image.open(cache_path(it["img"])) as im:
                    sheet.paste(im, ((k % cols) * CELL, (k // cols) * CELL))
                it["sp"] = [sheet_no, k, cols, rows]
            out = OUT_DIR / f"{sheet_no}.webp"
            sheet.save(out, "WEBP", quality=62, method=6)
            total_bytes += out.stat().st_size
            sheet_no += 1
    # історія цін: data/history.json  {"store|url": [["2026-12-03", 39.9], ...]}
    hist_path = ROOT / "data" / "history.json"
    hist = json.loads(hist_path.read_text(encoding="utf-8")) if hist_path.exists() else {}
    day = data["updated"][:10]
    for it in items:
        h = hist.setdefault(f'{it["store"]}|{it["url"]}', [])
        if h and h[-1][0] == day:
            h[-1][1] = it["price"]
        elif not h or h[-1][1] != it["price"]:
            h.append([day, it["price"]])
        if len(h) > 1:
            it["h"] = h[-30:]
    hist_path.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for it in items:
        it.pop("img", None)
        it.pop("durum", None)
        it.pop("country", None)
    OUT_JSON.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    with_img = sum(1 for i in items if "sp" in i)
    print(f"Листів: {sheet_no}, {total_bytes / 1e6:.1f} МБ; з фото {with_img} з {len(items)} товарів")


if __name__ == "__main__":
    main()
