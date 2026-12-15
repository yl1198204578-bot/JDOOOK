# -*- coding: utf-8 -*-
'''
new Env('京东特价种豆');
15 7,13 * * * jd_jdtjzd.py
版本：20261215
'''
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) or '.')
from _boot import run
run(__file__)
