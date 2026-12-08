#!/usr/bin/env python3
"""Збирає ціни з магазинів і зберігає їх у data/prices.json.

Магазини: Сільпо (інтернет-магазин), MAUDAU, АТБ (каталог сайту), Фаїно Маркет (лише акції).
Запуск: python3 collector/collect.py
"""
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from categories import CATEGORIES, MAUDAU, MAUDAU_MAX_PAGES, NONFOOD_GROUPS, NOT_FOOD, OTHER, ROZETKA, ROZETKA_PER_CAT, VARUS, AUCHAN  # noqa: E402

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
OUT = Path(__file__).resolve().parent.parent / "data" / "prices.json"
PAUSE = 0.4  # пауза між запитами, щоб не навантажувати сайти

SILPO_API = "https://sf-ecom-api.silpo.ua/v1/uk/branches/{branch}"
SILPO_BRANCH = "1f1739ad-f1e7-6ba8-bd22-5bd655abd542"  # інтернет-склад (Київ, просп. Бандери, 23) — звідси доставка Новою поштою
ATB_BASE = "https://www.atbmarket.com"
ATB_STORE = "1316"  # Жашків, вул. Миру, 7
FAYNO_BASE = "https://fayno.market"
MAUDAU_API = "https://backend.prod.maudau.click/v1/user"
RZ_SEARCH = "https://search.rozetka.com.ua/ua/search/api/v6/"
RZ_GOODS = "https://product-api.rozetka.com.ua/v4/goods/get-main"
RZ_FOOD = ".4626923."
AUCHAN_API = "https://stores-api.zakaz.ua/stores/48246401"  # Ашан Почайна (Київ) у каталозі zakaz.ua
VARUS_API = "https://varus.ua/api/catalog/vue_storefront_catalog_2/product_v2/_search"  # розділ «Алкогольні напої та продукти харчування»

STORES = {
    "silpo": {"name": "Сільпо", "delivery": True, "note": "ціни інтернет-магазину (доставка Новою поштою)"},
    "atb": {"name": "АТБ", "delivery": False, "note": "ціни магазину в Жашкові, вул. Миру, 7"},
    "fayno": {"name": "Фаїно Маркет", "delivery": False, "note": "лише акційні товари"},
    "varus": {"name": "Varus", "delivery": True, "note": "товари з доставкою Новою поштою"},
    "auchan": {"name": "Ашан", "delivery": False, "note": "ціни Ашану (Київ) з каталогу zakaz.ua"},
    "rozetka": {"name": "Rozetka", "delivery": True, "note": "популярні товари з пошуку Rozetka"},
    "maudau": {"name": "MAUDAU", "delivery": True, "note": "маркетплейс, доставка Новою поштою"},
}


def get(url, as_json=False, tries=3, cookie=None):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "uk-UA,uk;q=0.9", **({"Cookie": cookie} if cookie else {})})
            with urllib.request.urlopen(req, timeout=30) as r:
                data = r.read().decode("utf-8", "replace")
            time.sleep(PAUSE)
            return json.loads(data) if as_json else data
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                print(f"  ! {url}: {e}", file=sys.stderr)
                return None
            time.sleep(2 * (i + 1))


# ---------- кількість і ціна за кг/л ----------
QTY_RE = re.compile(r"(?<![\d.,])(?<!\d-)(?<!\d–)(?:(\d+)\s*[*xх×]\s*)?(\d+(?:[.,]\d+)?)\s*(кг|г|гр|л|мл)(?![а-яіїє])", re.I)
PCS_RE = re.compile(r"(?<![\d.,])(?:(\d+)\s*[*xх×]\s*)?(\d+)\s*(?:шт|рулон|пар\b|капсул|таблет|пакет|серветок)", re.I)


def parse_qty(*texts):
    """Повертає (кількість у кг або л, 'кг'|'л'), для штучних товарів — (кількість, 'шт'), або (None, None)."""
    for t in texts:
        if not t:
            continue
        m = QTY_RE.search(t.lower())
        if not m:
            continue
        mult = int(m.group(1)) if m.group(1) else 1
        val = float(m.group(2).replace(",", ".")) * mult
        unit = m.group(3)
        if unit in ("г", "гр"):
            return val / 1000, "кг"
        if unit == "мл":
            return val / 1000, "л"
        return val, unit
    for t in texts:
        m = PCS_RE.search(t or "")
        if m and int(m.group(2)) > 0:
            return float(int(m.group(2)) * (int(m.group(1)) if m.group(1) else 1)), "шт"
    return None, None


def make_item(store, cat, name, price, old_price, url, image, qty_text=None, per_kg=False, extra=None):
    if not price:
        return None
    if per_kg:
        amount, unit = 1.0, "кг"
    else:
        amount, unit = parse_qty(qty_text, name)
    unit_price = round(price / amount, 2) if amount else None
    item = {
        "store": store,
        "group": cat[0],
        "cat": cat[1],
        "name": name.strip(),
        "price": round(float(price), 2),
        "old": round(float(old_price), 2) if old_price and float(old_price) > float(price) else None,
        "unit": unit,
        "unitPrice": unit_price,
        "perKg": per_kg,
        "url": url,
        "img": image,
    }
    if extra:
        item.update(extra)
    return item


def eans(*vals):
    """Штрихкоди товару в одному вигляді: лише цифри, без нулів попереду; без внутрішніх кодів магазину (починаються з 2)."""
    out = []
    for v in vals:
        for x in (v if isinstance(v, (list, tuple)) else re.split(r"[_,;/\s]+", str(v or ""))):
            d = re.sub(r"\D", "", str(x)).lstrip("0")
            if 8 <= len(d) <= 14 and not d.startswith("2") and d not in out:
                out.append(d)
    return out


# ---------- Сільпо ----------
def silpo_promo_expired(api, p):
    """Особливі акції (classActivity ≠ 1) бувають одноденні, і в списку товарів їхня ціна лишається після завершення.
    Для таких товарів дивимось картку: якщо всі акції вже скінчились — знижки немає."""
    if not p.get("oldPrice") or not any(x.get("classActivity") not in (None, 1) for x in p.get("promotions") or []):
        return False
    d = get(f"{api}/products/{p['slug']}", as_json=True) or {}
    stops = [(x.get("stopAt") or "")[:10] for x in d.get("promotionsDetails") or [] if x.get("type") == "promo"]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if stops and all(st and st < today for st in stops):
        print(f"  Сільпо: акція скінчилась ({max(stops)}) — {p['title']}: {p['price']} → {p['oldPrice']}")
        return True
    return False


def silpo_barcodes(items, prev_items):
    """Штрихкоди Сільпо є лише в картці товару. Беремо з минулого збору, а картки качаємо тільки для нових товарів."""
    from concurrent.futures import ThreadPoolExecutor
    api = SILPO_API.format(branch=SILPO_BRANCH)
    known = {it["url"]: it.get("ean") for it in prev_items if it.get("store") == "silpo" and "ean" in it}
    todo = []
    for it in items:
        if it["url"] in known:
            if known[it["url"]]:
                it["ean"] = known[it["url"]]
        else:
            todo.append(it)

    def fetch(it):
        d = get(f"{api}/products/{it['url'].rsplit('/', 1)[1]}", as_json=True)
        if d is not None:
            it["ean"] = eans(d.get("barcodes") or [])
    started = time.time()
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(fetch, todo))
    print(f"  Сільпо: штрихкоди — {len(items) - len(todo)} з минулого збору, {len(todo)} нових карток за {time.time() - started:.0f} с")


def collect_silpo():
    items = []
    api = SILPO_API.format(branch=SILPO_BRANCH)
    for cat in CATEGORIES:
        for slug in cat[2]:
            offset = 0
            while True:
                q = urllib.parse.urlencode({"limit": 100, "offset": offset, "deliveryType": "DeliveryHome",
                                            "category": slug, "includeChildCategories": "true"})
                d = get(f"{api}/products?{q}", as_json=True)
                if not d or not d.get("items"):
                    break
                for p in d["items"]:
                    if p.get("stock") == 0:
                        continue
                    img = f"https://images.silpo.ua/products/300x300/webp/{p['icon']}" if p.get("icon") else None
                    url = f"https://silpo.ua/product/{p['slug']}"
                    if silpo_promo_expired(api, p):  # API ще віддає ціну акції, що вже скінчилась — беремо звичайну
                        p["price"] = p["displayPrice"] = p["oldPrice"]
                        p["oldPrice"] = p["displayOldPrice"] = None
                    if p.get("ratio") == "кг":  # ваговий товар: price — це ціна за 1 кг
                        it = make_item("silpo", cat, p["title"], p.get("price"), p.get("oldPrice"), url, img, per_kg=True)
                    else:
                        it = make_item("silpo", cat, p["title"], p.get("displayPrice") or p.get("price"),
                                       p.get("displayOldPrice") or p.get("oldPrice"), url, img,
                                       qty_text=p.get("displayRatio"))
                    if it:
                        if p.get("brandTitle"):
                            it["brand"] = p["brandTitle"]
                        items.append(it)
                offset += 100
                if offset >= d.get("total", 0):
                    break
        print(f"  Сільпо / {cat[1]}: {sum(1 for i in items if i['cat'] == cat[1])}")
    return items


# ---------- АТБ ----------
ATB_CARD = re.compile(r'<article class="\s*catalog-item.*?</article>', re.S)


def parse_atb_page(page_html, cat):
    out = []
    for c in ATB_CARD.findall(page_html):
        if "catalog-item--not-available" in c[:300]:  # «Немає в наявності» у магазині в Жашкові
            continue
        m = re.search(r'catalog-item__title[^>]*>\s*<a href="([^"]+)">([^<]+)', c)
        p = re.search(r'<data value="([\d.]+)" class="product-price__top"', c)
        if not m or not p:
            continue
        old = re.search(r'<data value="([\d.]+)" class="product-price__bottom"', c)
        img = re.search(r'<img src="([^"]+)"', c)
        unit = re.search(r'product-price__unit">/([^<]+)<', c)
        name = html.unescape(m.group(2)).strip()
        per_kg = bool(unit and unit.group(1).strip() == "кг")
        it = make_item("atb", cat, name, float(p.group(1)), float(old.group(1)) if old else None,
                       ATB_BASE + m.group(1), img.group(1) if img else None, per_kg=per_kg)
        if it:
            out.append(it)
    return out


def collect_atb():
    items = []
    for cat in CATEGORIES:
        for cid in cat[3]:
            seen = set()
            for page in range(1, 30):
                url = f"{ATB_BASE}/catalog/{cid}" + (f"?page={page}" if page > 1 else "")
                t = get(url, cookie=f"nstore_id={ATB_STORE}")
                if not t:
                    break
                got = [i for i in parse_atb_page(t, cat) if i["url"] not in seen]
                if not got:
                    break
                seen.update(i["url"] for i in got)
                items.extend(got)
                m = re.search(r"Показано (\d+) з (\d+)", t)
                if m and int(m.group(1)) >= int(m.group(2)):
                    break
        print(f"  АТБ / {cat[1]}: {sum(1 for i in items if i['cat'] == cat[1])}")
    for it in items:  # у АТБ птиця й свинина в одному розділі, насіння — разом із чипсами
        low = it["name"].lower()
        if it["cat"] == "Свинина, яловичина" and any(w in low for w in POULTRY):
            it["cat"] = "М'ясо птиці"
        elif it["cat"] == "Чипси, сухарики" and "насіння" in low:
            it["cat"] = "Насіння, горішки"
        elif it["cat"] == "Чипси, сухарики" and any(w in low for w in ("арахіс", "горіх", "фісташ", "мигдал", "кешью")):
            it["cat"] = "Насіння, горішки"
    return items


# ---------- Фаїно (акції) ----------
def classify(name):
    """Категорія за назвою: спершу за першими двома словами (тип товару), потім за всією назвою."""
    low = name.lower()
    if any(k in low for k in NOT_FOOD):
        return OTHER
    head = " " + " ".join(low.split()[:2]) + " "
    for text in (head, " " + low + " "):
        for cat in CATEGORIES:
            if any(k in text for k in cat[4]):
                return cat
    return OTHER


FAYNO_CARD = re.compile(r'<a class="[^"]*discount-product-card"\s+href="([^"]+)">(.*?)</a>', re.S)


def collect_fayno():
    home = get(FAYNO_BASE + "/discounts") or ""
    links = sorted(set(re.findall(r'href="(https://fayno\.market/discounts/[a-z0-9-]+-\d+)"', home)))
    items, seen = [], set()
    for link in links:
        t = get(link)
        if not t:
            continue
        for url, body in FAYNO_CARD.findall(t):
            if url in seen:
                continue
            seen.add(url)
            name = re.search(r'<p class="name">\s*(.*?)\s*</p>', body, re.S)
            new = re.search(r'<p class="new-price">\s*([\d.,]+)', body)
            old = re.search(r'<p class="old-price">\s*([\d.,]+)', body)
            dates = re.search(r'<p class="datetime">\s*(.*?)\s*</p>', body, re.S)
            img = re.search(r'src="([^"]+)"', body)
            app_only = "Ціна в застосунку" in body
            if not name or not new:
                continue
            nm = html.unescape(name.group(1))
            per_kg = " ваг" in nm.lower()
            it = make_item("fayno", classify(nm), nm, float(new.group(1).replace(",", ".")),
                           float(old.group(1).replace(",", ".")) if old else None, url,
                           img.group(1) if img else None, per_kg=per_kg,
                           extra={"until": dates.group(1).strip() if dates else None, "appOnly": app_only})
            if it:
                items.append(it)
    print(f"  Фаїно: {len(items)} акційних товарів з {len(links)} розділів акцій")
    return items


# ---------- MAUDAU ----------
SPARKLING = ("ігрист", "шампан", "просекко", "prosecco", "cava ", "асті", "asti")


def maudau_slug(slug, cat_name, by_name):
    cat, out = by_name[cat_name], []
    for page in range(1, MAUDAU_MAX_PAGES.get(slug, 25) + 1):
        q = urllib.parse.urlencode({"main_category_slug": slug, "per_page": 48, "page": page})
        d = get(f"{MAUDAU_API}/products?{q}", as_json=True)
        if not d or not isinstance(d, list):
            break
        for p in d:
            o = p.get("offer") or {}
            title = (p.get("title") or "").strip()
            # товари з redirect_url MAUDAU сам переадресовує на silpo.ua — їх там уже не купити
            if not o.get("available") or not o.get("price") or p.get("redirect_url") or title.lower().startswith("уцінка"):
                continue
            c = cat
            if slug == "vyno" and any(k in title.lower() for k in SPARKLING):
                c = by_name["Ігристе, шампанське"]
            elif slug == "vyno" and "вермут" in title.lower():
                c = by_name["Вермути"]
            img = (p.get("main_photo_sized_urls") or {}).get("md")
            code = re.search(r"\s*\(\s*(\d{8,14})\s*\)", title)  # деякі продавці пишуть штрихкод у назві
            if code:
                title = (title[:code.start()] + title[code.end():]).strip()
            it = make_item("maudau", c, title, o["price"] / 100, (o.get("old_price") or 0) / 100,
                           f"https://maudau.com.ua/product/{p['slug']}", img)
            if it:
                if (p.get("brand") or {}).get("title"):
                    it["brand"] = p["brand"]["title"]
                if code and eans(code.group(1)):
                    it["ean"] = eans(code.group(1))
                out.append(it)
        if len(d) < 48:
            break
    return out


def collect_maudau():
    from concurrent.futures import ThreadPoolExecutor
    by_name = {c[1]: c for c in CATEGORIES}
    items, seen = [], set()
    with ThreadPoolExecutor(4) as ex:
        results = ex.map(lambda kv: maudau_slug(kv[0], kv[1], by_name), MAUDAU.items())
        for (slug, cat_name), got in zip(MAUDAU.items(), results):
            new = [i for i in got if i["url"] not in seen]
            seen.update(i["url"] for i in new)
            items.extend(new)
            print(f"  MAUDAU / {slug} → {cat_name}: {len(new)}")
    return items


# ---------- Varus ----------
VARUS_FIELDS = "name,sku,url_path,brand_data.name,packingtype,fv_image_timestamp,markdown_id,barCode"
# Замовлення Новою поштою у Жашків Varus збирає в одному магазині — беремо наявність і ціни саме з нього
VARUS_NP_POINT = (49.2453, 30.1150)  # Жашків
VARUS_NP_SHOP = 130700               # Варус-530, Київ (якщо Varus не відповість)


def varus_np_shop():
    d = get("https://varus.ua/api/ext/tms/deliveryTypesByLocation/%s/%s" % VARUS_NP_POINT, as_json=True) or {}
    sid = ((d.get("result") or {}).get("delivery_nova") or {}).get("id")
    print(f"  Varus: магазин для Нової пошти — {sid or VARUS_NP_SHOP}")
    return sid or VARUS_NP_SHOP


def varus_cat(cid, cat, shop):
    out, today, key = [], time.strftime("%Y-%m-%d"), f"sqpp_data_{shop}"
    flt = [{"attribute": "category_ids", "value": {"eq": cid}, "scope": "default"},
           {"attribute": f"{key}.in_stock", "value": {"eq": True}, "scope": "default"}]
    req = json.dumps({"_availableFilters": [], "_appliedFilters": flt, "_appliedSort": [], "_searchText": ""})
    for frm in range(0, 5000, 500):
        q = urllib.parse.urlencode({"_source_include": f"{VARUS_FIELDS},{key}", "from": frm, "size": 500, "request_format": "search-query",
                                    "response_format": "compact", "sort": "", "request": req})
        hits = (get(f"{VARUS_API}?{q}", as_json=True) or {}).get("hits") or []
        for h in hits:
            r = h.get(key) or {}
            name = (h.get("name") or "").strip()
            if not (r.get("availability") or {}).get("shipping"):  # лише те, що Varus відправляє Новою поштою
                continue
            if not r.get("in_stock") or not r.get("price") or h.get("packingtype") or h.get("markdown_id") or "уцінка" in name.lower():
                continue
            price, old = r["price"], None
            sp, till = r.get("special_price"), r.get("special_price_to_date") or "9999"
            if sp and sp < price and till >= today and (r.get("special_price_from_date") or "") <= today:
                price, old = sp, r["price"]
            img = f"https://varus.ua/img/carousel/670/670/{h['sku']}/0?t={h.get('fv_image_timestamp') or 0}"
            it = make_item("varus", cat, name, price, old, f"https://varus.ua/{h['url_path']}", img)
            if it:
                if (h.get("brand_data") or {}).get("name") not in (None, "", "Без бренду"):
                    it["brand"] = h["brand_data"]["name"]
                if eans(h.get("barCode")):
                    it["ean"] = eans(h.get("barCode"))
                out.append(it)
        if len(hits) < 500:
            break
    return out


def collect_varus():
    from concurrent.futures import ThreadPoolExecutor
    by_name = {c[1]: c for c in CATEGORIES}
    items, seen, shop = [], set(), varus_np_shop()
    with ThreadPoolExecutor(4) as ex:
        results = ex.map(lambda kv: varus_cat(kv[0], by_name[kv[1]], shop), VARUS.items())
        for (cid, cat_name), got in zip(VARUS.items(), results):
            new = [i for i in got if i["url"] not in seen]
            seen.update(i["url"] for i in new)
            items.extend(new)
            print(f"  Varus / {cid} → {cat_name}: {len(new)}")
    return items


# ---------- Ашан (zakaz.ua) ----------
POULTRY = ("кур", "курч", "індич", "індик", "качк", "качин", "гуск", "перепел", "бройлер")


def auchan_cat(cid, cat_name, by_name):
    out = []
    for page in range(1, 40):
        d = get(f"{AUCHAN_API}/categories/{cid}/products/?page={page}&per_page=100", as_json=True) or {}
        res = d.get("results") or []
        for r in res:
            name = (r.get("title") or "").strip()
            if not r.get("in_stock") or not r.get("price") or "уцінка" in name.lower():
                continue
            price = r["price"] / 100
            disc = r.get("discount") or {}
            old = disc["old_price"] / 100 if disc.get("status") and disc.get("old_price") else None
            name_cat = cat_name
            if cat_name == "__meat":
                name_cat = "М'ясо птиці" if any(w in name.lower() for w in POULTRY) else "Свинина, яловичина"
            img = (r.get("img") or {}).get("s350x350")
            it = make_item("auchan", by_name[name_cat], name, price, old, r.get("web_url"), img, per_kg=r.get("unit") == "kg")
            if it:
                tm = (r.get("producer") or {}).get("trademark")
                if tm:
                    it["brand"] = tm
                if eans(r.get("eans") or r.get("ean")):
                    it["ean"] = eans(r.get("eans") or r.get("ean"))
                out.append(it)
        if len(res) < 100:
            break
    return out


def collect_auchan():
    from concurrent.futures import ThreadPoolExecutor
    by_name = {c[1]: c for c in CATEGORIES}
    items, seen = [], set()
    with ThreadPoolExecutor(4) as ex:
        results = ex.map(lambda kv: auchan_cat(kv[0], kv[1], by_name), AUCHAN.items())
        for (cid, cat_name), got in zip(AUCHAN.items(), results):
            new = [i for i in got if i["url"] not in seen]
            seen.update(i["url"] for i in new)
            items.extend(new)
            print(f"  Ашан / {cid} → {cat_name}: {len(new)}")
    return items


# ---------- Rozetka ----------
def rozetka_ids(query, limit):
    ids = []
    for page in range(1, 6):
        q = urllib.parse.urlencode({"front-type": "xl", "country": "UA", "lang": "ua", "text": query, "page": page})
        d = (get(f"{RZ_SEARCH}?{q}", as_json=True) or {}).get("data") or {}
        goods = d.get("goods") or []
        ids += [g["id"] for g in goods if g.get("id") not in ids]
        if len(ids) >= limit or page >= ((d.get("pagination") or {}).get("total_pages") or 0):
            break
    return ids


def rozetka_item(gid, cat):
    q = urllib.parse.urlencode({"front-type": "xl", "country": "UA", "lang": "ua", "goodsId": gid})
    d = (get(f"{RZ_GOODS}?{q}", as_json=True) or {}).get("data") or {}
    food = cat[0] not in NONFOOD_GROUPS
    if d.get("sell_status") != "available" or d.get("is_markdown") or (food and RZ_FOOD not in (d.get("mpath") or "")):
        return None
    title = re.sub(r"\s*\([^)]*\d{6,}[^)]*\)\s*$", "", d.get("title") or "").strip()  # прибрати штрихкод у дужках
    if food and any(k in title.lower() for k in NOT_FOOD):
        return None
    img = ((d.get("images") or [{}])[0].get("medium") or {}).get("url")
    it = make_item("rozetka", cat, title, d.get("price"), d.get("old_price"), d.get("href"), img)
    if it and d.get("brand"):
        it["brand"] = d["brand"]
    if it and eans(d.get("article")):
        it["ean"] = eans(d.get("article"))
    return it


def collect_rozetka():
    from concurrent.futures import ThreadPoolExecutor
    by_name = {c[1]: c for c in CATEGORIES}
    items, seen = [], set()
    with ThreadPoolExecutor(8) as ex:
        for cat_name, queries in ROZETKA.items():
            ids = []
            for qtext in queries:
                ids += [i for i in rozetka_ids(qtext, ROZETKA_PER_CAT) if i not in seen and i not in ids]
            ids = ids[:ROZETKA_PER_CAT * 3 // 2]
            seen.update(ids)
            got = [it for it in ex.map(lambda g: rozetka_item(g, by_name[cat_name]), ids) if it][:ROZETKA_PER_CAT]
            items += got
            print(f"  Rozetka / {cat_name}: {len(got)}")
    return items


# ---------- Каталоги (газети акцій) ----------
def catalogs_atb():
    s = get("https://www.atbmarket.com/adpapers") or ""
    out = []
    items = re.findall(r'paper-list__item">.*?<img src="([^"]+)".*?paper-list__title">(.*?)</h4>.*?paper-list__date">(.*?)</div>', s, re.S)
    frames = re.findall(r'paper-block__iframe-wrapper desc">\s*<iframe[^>]*src="([^"]+)"', s)
    for (img, title, dates), url in zip(items, frames):
        out.append({"store": "atb", "title": html.unescape(title).strip(), "dates": dates.strip(),
                    "cover": img, "url": html.unescape(url)})
    return out


def catalogs_varus():
    s = get("https://varus.ua/gazeta-varus-0") or ""
    s = re.sub(r"\\u([0-9A-Fa-f]{4})", lambda m: chr(int(m.group(1), 16)), s).replace('\\"', '"').replace("\\r", " ").replace("\\n", " ")
    out = []
    for url, img, dates, title in re.findall(
            r'<a href="(https://gazeta\.varus\.ua/[^"]+)".*?<img src="([^"]+)".*?item-date">\s*<span>(.*?)</span>.*?item-name">\s*<span>(.*?)</span>', s, re.S):
        if not any(c["url"] == url for c in out):
            out.append({"store": "varus", "title": html.unescape(title).strip(), "dates": html.unescape(dates).strip(),
                        "cover": img, "url": url})
    return out


def catalogs_lovesales(slug, store, label):
    """Каталоги магазинів, які не дають їх на своєму сайті (агрегатор lovesales.com.ua)."""
    s = get(f"https://www.lovesales.com.ua/aktsiyni-katalogy/{slug}") or ""
    out, seen = [], set()
    for m in re.finditer(rf'href="(/aktsiyni-katalogy/{slug}/{slug}-(\d\d)-(\d\d)-(\d\d)-(\d\d)-(\d\d)-(\d\d)-([a-z]+)/1)"', s):
        path, d1, m1, _, d2, m2, y2, code = m.groups()
        if path in seen or y2 == "99":  # 99 — безстрокові банківські/реферальні акції
            continue
        seen.add(path)
        text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s[m.end():m.end() + 1500])))
        title = re.split(r"Пропозиція дійсна|До кінця", text)[0]
        title = re.sub(r"^\W*(Нові акції!)?\s*(Онлайн)?\s*", "", title.strip().lstrip(">").strip())
        title = title.replace(label, "", 1).strip(" -—") or "Каталог"
        pat = rf'https://app\.lovesalesua\.com/[^"\\]*_{code}/image00\.webp'
        cover = re.search(pat, s) or re.search(pat, get("https://www.lovesales.com.ua" + path) or "")
        if not cover:
            continue
        out.append({"store": store, "title": title, "dates": f"{d1}.{m1} – {d2}.{m2}", "_dates": f"{d1}.{m1}.{_}-{d2}.{m2}.{y2}",
                    "cover": cover.group(0), "url": "https://www.lovesales.com.ua" + path})
    return out


def catalogs_silpo():
    return catalogs_lovesales("silpo", "silpo", "Сільпо")


def catalogs_fayno():
    return catalogs_lovesales("fainomarket", "fayno", "Файно маркет")


UA_MONTHS = ["січ", "лют", "бер", "квіт", "трав", "черв", "лип", "серп", "верес", "жовт", "листоп", "груд"]


def parse_dates(text):
    """'02.12-08.12.26', '25.11 - 08.12.2026', '24 листопада 2026 - 07 грудня 2026' → ('2026-12-02', '2026-12-08')."""
    t = text.lower()
    parts = []
    for d, m, y in re.findall(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?", t):
        parts.append([int(d), int(m), int(y) if y else None])
    if len(parts) < 2:
        parts = []
        for d, mon, y in re.findall(r"(\d{1,2})\s+([а-яіїєґ]+)\s*(\d{4})?", t):
            m = next((i + 1 for i, p in enumerate(UA_MONTHS) if mon.startswith(p)), None)
            if m:
                parts.append([int(d), m, int(y) if y else None])
    if len(parts) < 2:
        return None, None
    (d1, m1, y1), (d2, m2, y2) = parts[0], parts[-1]
    y2 = y2 or datetime.now().year
    if y2 < 100:
        y2 += 2000
    y1 = y1 + 2000 if y1 and y1 < 100 else (y1 or (y2 - 1 if m1 > m2 else y2))
    try:
        return date(y1, m1, d1).isoformat(), date(y2, m2, d2).isoformat()
    except ValueError:
        return None, None


def catalogs_auchan():
    return catalogs_lovesales("auchan", "auchan", "Ашан")


def collect_catalogs():
    out = []
    for fn in (catalogs_atb, catalogs_silpo, catalogs_fayno, catalogs_varus, catalogs_auchan):
        try:
            got = fn()
            for c in got:
                c["from"], c["to"] = parse_dates(c.pop("_dates", None) or c["dates"])
            print(f"  {fn.__name__}: {len(got)}")
            out += got
        except Exception as e:  # noqa: BLE001
            print(f"  ! {fn.__name__}: {e}", file=sys.stderr)
    return out


def load_previous():
    """Попередній збір (data/prices.json з кешу GitHub) — запасні ціни для магазину, що сьогодні не зібрався."""
    try:
        d = json.loads(OUT.read_text(encoding="utf-8"))
        return d.get("items", []), d.get("stores", {}), d.get("updated", "")
    except Exception:  # noqa: BLE001
        return [], {}, ""


def main():
    started = time.time()
    all_items, status = [], {}
    prev_items, prev_stores, prev_updated = load_previous()
    today = datetime.now(timezone.utc).isoformat(timespec="minutes")
    for key, fn in (("silpo", collect_silpo), ("maudau", collect_maudau), ("varus", collect_varus), ("auchan", collect_auchan), ("rozetka", collect_rozetka), ("atb", collect_atb), ("fayno", collect_fayno)):
        print(f"== {STORES[key]['name']}")
        try:
            got = fn()
            if key == "silpo":
                silpo_barcodes(got, prev_items)
            status[key] = {"ok": True, "count": len(got)}
            all_items.extend(got)
        except Exception as e:  # noqa: BLE001
            print(f"  ! помилка: {e}", file=sys.stderr)
            status[key] = {"ok": False, "count": 0, "error": str(e)}
            got = []
        # магазин не зібрався або віддав підозріло мало — лишаємо його попередні ціни
        old = [it for it in prev_items if it.get("store") == key]
        if old and len(got) < 0.5 * len(old):
            since = (prev_stores.get(key) or {}).get("asof") or prev_updated
            print(f"  ! {key}: зібрано {len(got)} замість ~{len(old)} — лишаю ціни від {since[:10]}", file=sys.stderr)
            all_items = [it for it in all_items if it.get("store") != key] + old
            status[key] = {**status[key], "ok": False, "stale": True, "asof": since, "count": len(old)}
        else:
            status[key]["asof"] = today

    # прибрати дублікати (той самий товар у кількох категоріях магазину)
    uniq = {}
    for it in all_items:
        uniq.setdefault((it["store"], it["url"]), it)
    items = list(uniq.values())

    groups = []
    for g, name, *_ in CATEGORIES + [OTHER + ([], [], [])]:
        if not any(x["g"] == g for x in groups):
            groups.append({"g": g, "cats": []})
        grp = next(x for x in groups if x["g"] == g)
        if name not in grp["cats"]:
            grp["cats"].append(name)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "updated": today,
        "stores": {k: {**v, **status.get(k, {})} for k, v in STORES.items()},
        "groups": groups,
        "items": items,
        "catalogs": collect_catalogs(),
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Готово: {len(items)} товарів за {time.time() - started:.0f} с → {OUT}")


if __name__ == "__main__":
    main()
