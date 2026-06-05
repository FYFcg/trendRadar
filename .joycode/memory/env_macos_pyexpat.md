---
name: 本机 macOS Python 3.12 pyexpat 损坏
description: >-
  brew Python 3.12.13 的 pyexpat 与系统 libexpat.1.dylib 不兼容，导致 xml.sax / feedparser
  / lxml 全部不可用
type: project
---

**事实**在 fengyifeng.7 这台 macOS 26.x（Tahoe）上，Homebrew 安装的 Python 3.12.13_2 启动时 `from pyexpat import *` 报 `Symbol not found: _XML_SetAllocTrackerActivationThreshold`。任何依赖 expat 的库（`xml.sax`、`feedparser`、`lxml` 等）都会失败。`pip install` 自身也会报同一错误。

**Why:** macOS 26 Tahoe 的 `/usr/lib/libexpat.1.dylib` 删除了 brew Python 编译时绑定的 `_XML_SetAllocTrackerActivationThreshold` 符号。

**How to apply:** 在本机做任何依赖 RSS / XML 解析的验证前，先确认是否能 `python -c "import xml.parsers.expat"`：
- 不能 → 跳过本机 RSS 抓取测试，仅做配置语法校验，结论以 CI/远端为准
- 不能 → 不要尝试 `pip install -U <任何 XML 相关包>`（pip 也会失败）
- 修复方式：用 pyenv 编译 Python 或 reinstall brew python 至更新版本（不在本任务范围）