# -*- coding: utf-8 -*-
"""Redirect the project's login check to a working JD endpoint.

Background: account_common.query_nickname() calls me-api.jd.com/GetJDUserInfoUnion.
As of 2026-12 JD's mobile-web/desktop web issue `thor` (no pt_key), and me-api
rejects App-scoped `pt_key` (app_openAAJ...) with retcode 1001. The App cookie
is still valid on api.m.jd.com. So we verify via bff_rightsCenter_userInfo,
which accepts `pt_key` + `pt_pin` only (no h5st needed).
"""
import time

import account_common as ac

URL = "https://api.m.jd.com/api?functionId=bff_rightsCenter_userInfo&scene=userInfo"
BODY = ("appid=plus_business&functionId=bff_rightsCenter_userInfo"
        "&body=%7B%22scene%22%3A%22userInfo%22%7D&loginType=2&t=")
DEFAULT_UA = ("jdapp;iPhone;16.2.50;;;M/5.0;appBuild/171288;jdSupportDarkMode/0;"
              "lang/zh_CN;ctype/0;site/CN;ccy/CNY;elder/0;ef/1;")

OK_CODE = "1711000"
NOT_LOGIN_CODE = "F10002"


def query_nickname(cookie):
    """Valid cookie -> pin string. Expired -> None. Other errors propagate."""
    pin = ac.account_name(cookie)
    ua = ""
    try:
        profile = ac._profile_for_cookie(cookie)
        ua = getattr(profile, "user_agent", "") if profile else ""
    except Exception:
        ua = ""
    if not ua:
        ua = DEFAULT_UA
    headers = {
        "Cookie": cookie,
        "Accept": "*/*",
        "Connection": "close",
        "Referer": "https://pro.m.jd.com/",
        "Origin": "https://pro.m.jd.com",
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": ua,
        "Accept-Language": "zh-CN,zh-Hans;q=0.9",
    }
    body = BODY + str(int(time.time() * 1000))
    resp = ac.pool.post(URL, headers=headers, data=body, timeout=60).json()
    code = str(resp.get("code") or resp.get("retcode") or "")
    ac._login_retcodes[pin] = code
    if code == OK_CODE:
        return pin
    return None


def apply():
    ac.query_nickname = query_nickname
    sysmod = ac.__dict__.get("query_nickname")
    return sysmod is query_nickname
