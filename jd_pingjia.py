# -*- coding: utf-8 -*-
'''
new Env('自动评价');
30 9 * * * jd_pingjia.py
版本：20261208
'''
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) or '.')
from _boot import run
run(__file__)
