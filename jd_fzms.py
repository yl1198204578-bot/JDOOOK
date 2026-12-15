# -*- coding: utf-8 -*-
'''
new Env('服装美饰');
30 0 * * * jd_fzms.py
版本：20261213
'''
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) or '.')
from _boot import run
run(__file__)
