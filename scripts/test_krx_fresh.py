#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""옛 파일명 호환용 — KRX 정규장 시세 테스트는 test_krx_naver.py 로 옮겼다.

워크플로우(.github/workflows/daily-update.yml)의 테스트 스텝이 이 파일명을 부르고 있고,
Pickle GitHub App 에는 workflows 권한이 없어 워크플로우 파일을 고칠 수 없어 남겨 둔다.
내용은 새 테스트(test_krx_naver.py, 24개)를 그대로 돌린다.

실행: python scripts/test_krx_fresh.py   (== python scripts/test_krx_naver.py)
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_krx_naver  # noqa: E402


if __name__ == "__main__":
    result = unittest.main(module=test_krx_naver, argv=[sys.argv[0]], exit=False,
                           verbosity=2).result
    sys.exit(0 if result.wasSuccessful() else 1)
