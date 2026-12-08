# -*- coding: UTF-8 -*-
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "addon", "globalPlugins"))

import nvdaStubs  # noqa: E402

FAKE = nvdaStubs.install()
