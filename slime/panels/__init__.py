"""面板子系统：菜单 / 球内表单共用的协议与控制器。

- panel_protocol.PanelProtocol：菜单与表单共同实现的面板协议，
  states/shapes/eye/interaction 经 ``ctx.active_panel()`` 多态使用，
  无需区分当前是 SlimeMenu 还是 FormView。
- form_controller.FormController：球内表单的生命周期 / 复用 QLineEdit
  覆盖层 / 确认取消分流 / 跨线程同步（阶段 1.2 从 slime_ball 外迁）。

本子包为 Layer0（只依赖 typing / states 等更低层），不 import slime_ball。
"""

from .form_controller import FormController, ScriptTableDialog
from .panel_base import PanelBase
from .panel_protocol import PanelProtocol

__all__ = ["PanelProtocol", "PanelBase", "FormController", "ScriptTableDialog"]
