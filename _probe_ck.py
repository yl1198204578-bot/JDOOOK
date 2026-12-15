# -*- coding: utf-8 -*-
"""只做解析和登录校验，不跑任何任务。

用法：
  python -u _probe_ck.py                # 用 .env 里的 JD_COOKIE
  python -u _probe_ck.py a.curl b.curl  # 用指定抓包文件（多个会合并字段）
  python -u _probe_ck.py --no-login ... # 只解析，不发网络请求
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) or '.')

args = [item for item in sys.argv[1:] if item != "--no-login"]
do_login = "--no-login" not in sys.argv[1:]
if args:
    os.environ["JD_COOKIE"] = "&&".join(args)

import _boot  # noqa: F401  安装密文加载器
import account_common as ac

raw = os.environ.get("JD_COOKIE", "")
print("JD_COOKIE:", raw[:100])

profiles = ac.ready_accounts()
print("解析到账号数:", len(profiles))
for index, profile in enumerate(profiles, 1):
    print("--- 账号", index, profile.pt_pin, "---")
    print("缺字段(必需):", profile.missing() or "无")
    print("缺字段(条件):", profile.missing_conditional("wg_token") or "无")
    print("UA:", (profile.user_agent or "")[:70])
    print("uuid:", profile.uuid)
    print("eid_token 长度:", len(profile.eid_token or ""))
    print("d_brand:", profile.d_brand, "| d_model:", profile.d_model)
    print("os_version:", profile.os_version, "| build:", profile.build, "| clientVersion:", profile.client_version)
    print("area:", profile.area, "| lng:", profile.longitude, "| lat:", profile.latitude)
    print("密文字段:", profile.cipher_fields or "无")

if do_login:
    for index, profile in enumerate(profiles, 1):
        ok = ac.check_login(profile.cookie, index, profile.pt_pin)
        print("登录校验", profile.pt_pin, "=>", ok)
