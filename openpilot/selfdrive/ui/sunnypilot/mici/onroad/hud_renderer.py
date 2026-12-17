"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import raylib_nb as rl

from openpilot.selfdrive.ui.mici.onroad.hud_renderer import HudRenderer
from openpilot.selfdrive.ui.sunnypilot.onroad.blind_spot_indicators import BlindSpotIndicators
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.text_measure import measure_text_cached

# 12V 電圧表示のカスタム設定
VOLTAGE_OFFSET = 0.2         # 補正オフセット (V)
VOLTAGE_DECIMALS = 1         # 小数桁数 (1なら "14.2V"、2なら "14.23V")
VOLTAGE_WARN_LOW = 12.5      # これ未満で黄色 (V)
VOLTAGE_CRIT_LOW = 12.0      # これ未満で赤色 (V)
VOLTAGE_FONT_SIZE = 38       # 文字サイズ
VOLTAGE_MARGIN_X = 14        # 右端からの余白 (px)
VOLTAGE_MARGIN_Y = 14        # 上端からの余白 (px)
VOLTAGE_PAD_X = 12           # バッジ内側の左右余白 (px)
VOLTAGE_PAD_Y = 5            # バッジ内側の上下余白 (px)

VOLTAGE_BG_COLOR = rl.Color(0, 0, 0, 150)             # 半透明ブラック背景
VOLTAGE_COLOR_OK = rl.Color(255, 255, 255, 240)       # 12.5V以上: 白 (緑にしたいなら rl.Color(0, 255, 100, 255))
VOLTAGE_COLOR_WARN = rl.Color(255, 210, 0, 255)       # 12.0〜12.4V: 黄
VOLTAGE_COLOR_CRIT = rl.Color(255, 65, 65, 255)       # 12.0V未満: 赤
VOLTAGE_COLOR_NA = rl.Color(170, 170, 170, 200)       # 未受信時: グレー


class HudRendererSP(HudRenderer):
  def __init__(self):
    super().__init__()
    self.blind_spot_indicators = BlindSpotIndicators()
    self._sp_engaged: bool = False
    self._voltage_v: float | None = None

  def _update_state(self) -> None:
    super()._update_state()
    self.blind_spot_indicators.update()

    sp_engaged = ui_state.engaged
    if sp_engaged != self._sp_engaged:
      self._chestnut_fade_time = rl.get_time() if sp_engaged else 0
    self._sp_engaged = sp_engaged

    if ui_state.sm.alive.get("peripheralState", False):
      raw_mv = ui_state.sm["peripheralState"].voltage
      self._voltage_v = (raw_mv / 1000.0 + VOLTAGE_OFFSET) if raw_mv > 0 else None
    else:
      self._voltage_v = None

  def _draw_voltage(self, rect: rl.Rectangle) -> None:
    if self._voltage_v is None:
      text = "--.-V" if VOLTAGE_DECIMALS == 1 else "--.--V"
      color = VOLTAGE_COLOR_NA
    else:
      display_v = round(self._voltage_v, VOLTAGE_DECIMALS)
      text = f"{display_v:.{VOLTAGE_DECIMALS}f}V"
      if display_v < VOLTAGE_CRIT_LOW:
        color = VOLTAGE_COLOR_CRIT
      elif display_v < VOLTAGE_WARN_LOW:
        color = VOLTAGE_COLOR_WARN
      else:
        color = VOLTAGE_COLOR_OK

    text_size = measure_text_cached(self._font_semi_bold, text, VOLTAGE_FONT_SIZE)
    pill_w = text_size.x + VOLTAGE_PAD_X * 2
    pill_h = text_size.y + VOLTAGE_PAD_Y * 2

    # 右上に配置（右下にしたい場合は y = rect.y + rect.height - pill_h - 10 に変更）
    x = rect.x + rect.width - pill_w - VOLTAGE_MARGIN_X
    y = rect.y + VOLTAGE_MARGIN_Y

    pill_rect = rl.Rectangle(x, y, pill_w, pill_h)
    rl.draw_rectangle_rounded(pill_rect, 0.4, 8, VOLTAGE_BG_COLOR)
    rl.draw_text_ex(
      self._font_semi_bold,
      text,
      rl.Vector2(x + VOLTAGE_PAD_X, y + VOLTAGE_PAD_Y),
      VOLTAGE_FONT_SIZE,
      0,
      color,
    )

  def _render(self, rect: rl.Rectangle) -> None:
    super()._render(rect)
    self.blind_spot_indicators.render(rect)
    self._draw_voltage(rect)

  def left_blind_spot_detected(self) -> bool:
    return self.blind_spot_indicators.left_detected
