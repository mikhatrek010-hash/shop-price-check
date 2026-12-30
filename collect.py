"""Collects public retail prices from product pages of online shops into prices.json.

pages/<shop>.txt   "article;page url", one product per line
pages/novator.txt  category pages, one per line
Output: {"time": unix time, "shops": {shop: {article: [price, price without discount]}}, "stats": {...}}
"""
import json
import random
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

MINUTES = float(sys.argv[1]) if len(sys.argv) > 1 else 45
WEB = threading.local()


def get(url):
    if not hasattr(WEB, "s"):
        WEB.s = requests.Session()
        WEB.s.headers["User-Agent"] = "Mozilla/5.0"
    r = WEB.s.get(url, timeout=30)
    r.raise_for_status()
    return r.text


def nuxt(text):
    arr = json.loads(re.search(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', text, re.S).group(1))
    return arr, lambda i: arr[i] if isinstance(i, int) and 0 <= i < len(arr) else None


def is_price(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0


def bereg(url):
    arr, val = nuxt(get(url))
    out = {}
    for v in arr:
        if not (isinstance(v, dict) and "price" in v and "code" in v):
            continue
        price, code = val(v["price"]), val(v["code"])
        if not is_price(price) or code is None:
            continue
        if "discountPrice" in v:  # the product itself: price = full
            sale = val(v["discountPrice"])
            out[str(code)] = (sale if is_price(sale) and sale < price else price, price)
        elif "oldPrice" in v:     # neighbours: price = current, oldPrice = full or -1
            old = val(v["oldPrice"])
            out.setdefault(str(code), (price, old if is_price(old) and old > price else price))
    return out


def ibis(url):
    arr, val = nuxt(get(url))
    out = {}
    for v in arr:
        if isinstance(v, dict) and {"code", "price", "originalPrice"} <= set(v):
            code, price, full = val(v["code"]), val(v["price"]), val(v["originalPrice"])
            if isinstance(code, str) and is_price(price):
                out[code.replace(".", "")] = (price / 100, (full if is_price(full) else price) / 100)
    return out


def novator(url):
    money = lambda m: float(re.sub(r"[^\d,]", "", m.group(1)).replace(",", ".") or 0) if m else 0
    out = {}
    for x in get(url).split('data-qaid="product-block"')[1:]:
        art = re.search(r'b-goods-sku"[^>]*>([^<]*)<', x)
        price = money(re.search(r'price__value_type_current">([^<]*)<', x))
        old = money(re.search(r'price__value_type_(?:old|prev)[^"]*">([^<]*)<', x))
        if art and price:
            out[art.group(1).strip()] = (price, old if old > price else price)
    time.sleep(1)
    return out


def lines(name):
    return [l.strip() for l in open(f"pages/{name}.txt", encoding="utf-8") if l.strip() and not l.startswith("#")]


def many(urls, parse, threads):
    def one(u):
        try:
            return parse(u)
        except Exception:
            return None
    with ThreadPoolExecutor(threads) as ex:
        return list(ex.map(one, urls))


def shop(name, parse, key=lambda a: a, threads=8):
    """One page often shows many products, so pages of already seen products are skipped"""
    pages = dict(l.split(";", 1) for l in lines(name))
    live, opened, asked, stop = {}, 0, 0, time.time() + MINUTES * 60
    for attempt in (1, 2):  # the second pass repeats pages that did not open
        queue = [a for a in pages if key(a) not in live]
        random.shuffle(queue)
        while queue and time.time() < stop:
            urls = []
            while queue and len(urls) < 40:
                a = queue.pop()
                if key(a) not in live and pages[a] not in urls:
                    urls.append(pages[a])
            for got in many(urls, parse, threads):
                asked += 1
                if got:
                    opened += 1
                    live.update(got)
            if asked >= 40 and opened < asked / 4:
                print(name, "does not answer, stop", flush=True)
                queue, stop = [], 0
    ours = {key(a) for a in pages}
    live = {a: p for a, p in live.items() if a in ours}
    return live, {"pages": opened, "asked": asked, "products": len(live), "of": len(ours)}


def groups(name, parse):
    urls = lines(name)
    got = [g for g in many(urls, parse, 1)]
    live = {a: p for g in got if g for a, p in g.items()}
    return live, {"pages": sum(1 for g in got if g), "asked": len(urls), "products": len(live)}


def main():
    start = time.time()
    with ThreadPoolExecutor(3) as ex:
        jobs = {"bereg": ex.submit(shop, "bereg", bereg),
                "ibis": ex.submit(shop, "ibis", ibis, lambda a: a.replace(".", "")),
                "novator": ex.submit(groups, "novator", novator)}
        res = {k: j.result() for k, j in jobs.items()}
    out = {"time": int(start), "shops": {k: v[0] for k, v in res.items()}, "stats": {k: v[1] for k, v in res.items()}}
    with open("prices.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(json.dumps(out["stats"], indent=1), "\nminutes:", round((time.time() - start) / 60, 1))


if __name__ == "__main__":
    main()
