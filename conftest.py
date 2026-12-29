"""pytest 会话级配置：统一 offscreen 平台。

TEST-1：默认无显示环境（Linux CI / 云主机）下强制 offscreen，避免测试因无
X/Wayland 而失败。QApplication 单例冲突由各测试文件用
``QApplication.instance() or QApplication([])`` 惯用法自行复用，不在本文件创建。
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
