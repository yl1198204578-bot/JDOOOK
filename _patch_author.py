# -*- coding: utf-8 -*-
"""Python 3.7 兼容补丁。

问题：载荷里 author_tasks.py 模块级写了
    _daily_need: Optional[int] = None
而同一模块的函数里又写了
    global _daily_need, _daily_seen
CPython 3.7 的符号表对「已声明 global 的名字再做注解赋值」直接报
    SyntaxError: annotated name '_daily_need' can't be global
3.8 起才放宽。类型注解只是提示，删掉不改变任何行为。

做法：包装 _boot._PayloadLoader.exec_module，在 compile 之前把
「出现在 global 声明里的名字」的注解赋值改成普通赋值。只动行首、
且带缩进的行（类属性、函数内局部变量）不匹配，不会误伤。
"""
import re
import sys

import _boot

_ASSIGN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*[^=\n]+?(\s*=\s*.*)$", re.S)
_GLOBAL = re.compile(r"^\s*global\s+([A-Za-z_][\w\s,]*)$", re.M)


def _global_names(source):
    names = set()
    for block in _GLOBAL.findall(source):
        for part in block.split(","):
            name = part.strip()
            if name:
                names.add(name)
    return names


def fix_source(source):
    names = _global_names(source)
    if not names:
        return source
    changed = 0
    out = []
    for line in source.splitlines(True):
        matched = _ASSIGN.match(line)
        if matched and matched.group(1) in names:
            line = matched.group(1) + matched.group(2)
            changed += 1
        out.append(line)
    if changed:
        sys.stderr.write("[兼容补丁] 去掉 %d 处模块级注解赋值（Python 3.7）\n" % changed)
    return "".join(out)


def apply():
    loader = _boot._PayloadLoader
    if getattr(loader, "_py37_patched", False):
        return True

    original = loader.exec_module

    def exec_module(self, module):
        with open(self.blob_path, "rb") as handle:
            source = _boot.decrypt(_boot.KEY, handle.read()).decode("utf-8")
        source = fix_source(source)
        module.__file__ = self.origin
        exec(compile(source, self.origin, "exec"), module.__dict__)

    loader.exec_module = exec_module
    loader._py37_patched = True
    return original is not None
