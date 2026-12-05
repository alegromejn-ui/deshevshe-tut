#!/usr/bin/env python3
"""Збирає сайт у папку site/: index.html, manifest, service worker, іконки.

Дані (site/prices.json і site/img/) готує collector/images.py.
"""
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
SITE = ROOT / "site"

HEAD = """<!doctype html>
<html lang="uk">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0e6b4e">
<meta name="description" content="Порівняння цін на продукти в Сільпо, АТБ і Фаїно Маркет">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="Дешевше">
<link rel="manifest" href="manifest.webmanifest">
<link rel="icon" href="icons/icon-192.png" type="image/png">
<link rel="apple-touch-icon" href="icons/apple-touch-icon.png">
<style>
:root { padding-top: env(safe-area-inset-top, 0px); padding-bottom: env(safe-area-inset-bottom, 0px); }
body { margin: 0; font-size: 14px; }
img { max-width: 100%; }
[hidden] { display: none !important; }
</style>
</head>
<body>
"""

TAIL = """
<script>
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => navigator.serviceWorker.register("sw.js").catch(() => {}));
}
</script>
</body>
</html>
"""

MANIFEST = {
    "name": "Дешевше тут",
    "short_name": "Дешевше",
    "description": "Порівняння цін Сільпо, АТБ і Фаїно Маркет",
    "lang": "uk",
    "start_url": "./#home",
    "scope": "./",
    "display": "standalone",
    "orientation": "portrait",
    "background_color": "#f2f5f1",
    "theme_color": "#0e6b4e",
    "icons": [
        {"src": "icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
        {"src": "icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
        {"src": "icons/maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ],
}

SW = """// Спершу мережа (з перевіркою на сервері, без 10-хвилинного кешу браузера), без мережі — остання збережена копія.
const CACHE = "deshevshe-__VER__";
self.addEventListener("install", (e) => {
  self.skipWaiting();
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(["./", "index.html", "manifest.webmanifest", "icons/icon-192.png"])));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET" || new URL(req.url).origin !== location.origin) return;
  e.respondWith(
    fetch(req, /\\/img\\//.test(req.url) ? {} : { cache: "no-cache" }).then((res) => {
      if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(req.url.split("?")[0], copy)); }
      return res;
    }).catch(() => caches.match(req, { ignoreSearch: true }).then((r) => r || caches.match("index.html")))
  );
});
"""


def main():
    SITE.mkdir(exist_ok=True)
    src = (WEB / "index.src.html").read_text(encoding="utf-8")
    logos = (WEB / "logos.json").read_text(encoding="utf-8")
    src = src.replace('<meta charset="utf-8">\n', "", 1).replace("__LOGOS__", logos).replace("__BUILD__", datetime.now(timezone.utc).isoformat(timespec="minutes"))
    (SITE / "index.html").write_text(HEAD + src + TAIL, encoding="utf-8")
    (SITE / "manifest.webmanifest").write_text(json.dumps(MANIFEST, ensure_ascii=False, indent=2), encoding="utf-8")
    ver = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    (SITE / "sw.js").write_text(SW.replace("__VER__", ver), encoding="utf-8")
    shutil.copytree(WEB / "icons", SITE / "icons", dirs_exist_ok=True)
    (SITE / ".nojekyll").write_text("")
    print(f"Сайт зібрано в {SITE}")


if __name__ == "__main__":
    main()
