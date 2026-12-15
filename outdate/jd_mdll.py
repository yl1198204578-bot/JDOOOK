# -*- coding: utf-8 -*-
'''
new Env('美的浏览');
36 8 * * * jd_mdll.py
版本：20261120
'''
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))) or '.')
from _boot import run
run(__file__)
