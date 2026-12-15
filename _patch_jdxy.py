# -*- coding: utf-8 -*-
"""京东校园：缩短浏览等待。

原逻辑：browse_wait() 取任务文案里的秒数，没有就用 DEFAULT_WAIT=5，
再加 BROWSE_EXTRA=2，默认要等 7 秒。这里改成固定等待（默认 1 秒）。

改法：包装 _boot.run，只在该脚本执行期间把 _boot.decrypt 换成会改写源码的版本，
不碰 _payload 里的密文，删掉本文件即恢复原状。
想改秒数：设环境变量 JDXY_BROWSE_WAIT=2（或 3），不用动代码。
"""
import os
import sys

import _boot

WAIT = int(os.environ.get("JDXY_BROWSE_WAIT") or 1)
TARGET = "jd_jdxy.py"

_OLD = "    return (max(found) if found else DEFAULT_WAIT) + BROWSE_EXTRA\n"
_NEW = "    return _JDXY_WAIT\n"
_ANCHOR = "DEFAULT_WAIT = 5\n"

_STATE = {"active": False, "done": False}


def fix_source(source):
    if _OLD not in source:
        return source
    if _ANCHOR not in source:
        return source
    source = source.replace(_ANCHOR, _ANCHOR + "_JDXY_WAIT = %d\n" % WAIT, 1)
    source = source.replace(_OLD, _NEW, 1)
    return source


def apply():
    if getattr(_boot, "_jdxy_patched", False):
        return True

    original_run = _boot.run
    original_decrypt = _boot.decrypt

    def decrypt(master, blob):
        data = original_decrypt(master, blob)
        if not _STATE["active"]:
            return data
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return data
        fixed = fix_source(text)
        if fixed == text:
            return data
        if not _STATE["done"]:
            _STATE["done"] = True
            sys.stderr.write("[等待补丁] 京东校园浏览等待改为 %d 秒\n" % WAIT)
        return fixed.encode("utf-8")

    def run(script_path):
        active = os.path.basename(str(script_path)).lower() == TARGET
        _STATE["active"] = active
        try:
            return original_run(script_path)
        finally:
            _STATE["active"] = False

    _boot.decrypt = decrypt
    _boot.run = run
    _boot._jdxy_patched = True
    return True
