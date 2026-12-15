# -*- coding: utf-8 -*-
"""扫 HAR：找出所有明文设备字段，并告诉你能不能拼出完整账号。

用法：python -u _scan_har.py ck/jd.har
"""
import json
import re
import sys
from urllib.parse import parse_qsl, unquote

UID_RE = re.compile(r"^(?:[0-9a-fA-F]{32,40}|\d{8,24}-\d{8,24}|[A-Za-z0-9+/]{20,28}={0,2})$")
KEYS = ("uuid", "d_brand", "dModel", "d_model", "osVersion", "build", "clientVersion", "x-api-eid-token", "wg-sdk-token")


def values_of(entry):
    request = entry.get("request") or {}
    found = {}
    for item in (request.get("postData") or {}).get("params") or []:
        if item.get("name"):
            found[str(item["name"])] = str(item.get("value") or "")
    text = str((request.get("postData") or {}).get("text") or "")
    if text and "=" in text:
        for key, value in parse_qsl(text, keep_blank_values=True):
            found.setdefault(key, value)
    for item in request.get("queryString") or []:
        if item.get("name"):
            found.setdefault(str(item["name"]), str(item.get("value") or ""))
    return found


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "ck/jd.har"
    with open(path, "r", encoding="utf-8-sig") as handle:
        har = json.load(handle)
    entries = (har.get("log") or {}).get("entries") or []
    print("HAR 请求数:", len(entries))

    hits = {key: [] for key in ("uuid", "d_brand", "d_model", "osVersion", "build", "clientVersion", "eid", "wg")}
    pins = {}
    plain_bodies = 0
    cipher_bodies = 0
    for entry in entries:
        request = entry.get("request") or {}
        url = str(request.get("url") or "")
        cookie = ""
        for header in request.get("headers") or []:
            if str(header.get("name") or "").lower() == "cookie":
                cookie = str(header.get("value") or "")
        pin = re.search(r"pt_pin=([^;\s]+)", cookie)
        if pin:
            pins.setdefault(unquote(pin.group(1)), 0)
            pins[unquote(pin.group(1))] += 1
        raw = str((request.get("postData") or {}).get("text") or "")
        if "R4iS" in raw:
            cipher_bodies += 1
        elif raw:
            plain_bodies += 1
        form = values_of(entry)
        for key in ("uuid", "d_brand", "dModel", "d_model", "osVersion", "build", "clientVersion"):
            value = str(form.get(key) or "").strip()
            if not value or "R4iS" in value:
                continue
            if key == "uuid" and not UID_RE.match(value):
                continue
            label = "d_model" if key == "dModel" else key
            if (label, value) not in hits[label]:
                hits[label].append((label, value))
                print("明文 %-13s = %-40s <- %s" % (label, value[:40], url[:95]))
        eid = str(form.get("x-api-eid-token") or "").strip()
        if eid.startswith("jdd") and 100 <= len(eid) <= 400:
            print("明文 %-13s = len %d <- %s" % ("eid_token", len(eid), url[:90]))
        wg = str(form.get("wg-sdk-token") or "").strip()
        if wg.startswith("jdd01") and len(wg) >= 100:
            print("明文 %-13s = len %d <- %s" % ("wg_token", len(wg), url[:90]))

    print()
    print("带 pt_pin 的请求:", pins or "无")
    print("明文表单请求:", plain_bodies, "| 密文(R4iS)表单请求:", cipher_bodies)
    print()
    for key in ("uuid", "d_brand", "d_model", "osVersion", "build", "clientVersion"):
        print("%-13s 明文字段: %s" % (key, "有" if hits[key] else "没有"))
    print()
    print("如果六个字段全是「有」，直接把这份 HAR 路径填进 JD_COOKIE 就行。")


if __name__ == "__main__":
    main()
