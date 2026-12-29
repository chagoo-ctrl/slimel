"""自启动子系统（Layer2）。

两块职责，刻意分开：

* **随主程序自启动（脚本层）**：``state`` / ``menu`` / ``host`` —— 脚本在
  ``pyproject.toml`` 里声明，主程序起来后按延迟拉起；
* **随系统开机启动（本体层）**：``boot`` —— 写 Windows ``HKCU\\...\\Run``，
  登录后由 Explorer 拉起主程序自己。零 Qt、可注入假注册表测试。

脚本侧规范见 ``slime/script/SCRIPT_GUIDE.md``；声明解析在
``slime/script/autostart_decl.py``（脚本引擎侧），本包不 import ``slime.script``。
"""

from .boot import SystemBootManager
from .host import AutostartHost
from .state import AutostartStateStore

__all__ = ["AutostartHost", "AutostartStateStore", "SystemBootManager"]
