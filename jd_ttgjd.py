# -*- coding: utf-8 -*-
'''
new Env('天天挂京豆');
42 5 * * * jd_ttgjd.py
版本：20261202
'''
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) or '.')
from _boot import run
run(__file__)
