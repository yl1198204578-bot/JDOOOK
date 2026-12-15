# -*- coding: utf-8 -*-
'''
new Env('京东秒杀');
18 5 * * * jd_jdms.py
版本：20261209
'''
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) or '.')
from _boot import run
run(__file__)
