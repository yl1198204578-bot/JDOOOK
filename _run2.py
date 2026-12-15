# -*- coding: utf-8 -*-
"""Wrapper: apply the login-check patch, then run a target script via _boot.run.

Usage:
    python -u _run2.py jd_beans_7days_new.py
or  set JD_TARGET=jd_beans_7days_new.py and run:
    python -u _run2.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import _boot  # noqa: E402  (installs the payload importer)
import _patch_login  # noqa: E402
import _patch_author  # noqa: E402
import _patch_jdxy  # noqa: E402

_patch_login.apply()
_patch_author.apply()
_patch_jdxy.apply()

target = None
if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".py"):
    target = sys.argv[1]
else:
    target = os.environ.get("JD_TARGET") or "jd_beans_7days_new.py"

if not os.path.isabs(target):
    target = os.path.join(ROOT, target)
if not os.path.isfile(target):
    sys.stderr.write("target not found: %s\n" % target)
    raise SystemExit(2)

# reset argv so the target sees a clean command line
sys.argv = [target] + [a for a in sys.argv[1:] if a != sys.argv[1]]
_boot.run(target)
