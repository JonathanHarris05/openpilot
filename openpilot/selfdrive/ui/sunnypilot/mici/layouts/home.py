"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math

import raylib_nb as rl

from openpilot.selfdrive.ui.mici.layouts.home import MiciHomeLayout, HOME_PADDING
from openpilot.selfdrive.ui.sunnypilot.onroad.speed_assist_badge import LongitudinalIcon, SpeedAssistIcon
from openpilot.selfdrive.ui.ui_state import ui_state, ChestnutState
from openpilot.system.ui.lib.application import gui_app, FontWeight, TextAlignment
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets.label import UnifiedLabel, gui_label

MODEL_FONT_SIZE = 32
MODEL_ROW_HEIGHT = 48  # upstream's footer row
MODEL_ICON_GAP = 24
MODEL_COLOR = rl.Color(255, 255, 255, int(255 * 0.9 * 0.65))

# 12V 電圧表示のカスタム設定
VOLTAGE_OFFSET = 0.2         # 補正オフセット (V)
VOLTAGE_DECIMALS = 1         # 小数桁数 (1なら "12.4V"、2なら "12.42V")
VOLTAGE_WARN_LOW = 12.5      # これ未満で黄色 (V)
VOLTAGE_CRIT_LOW = 12.0      # これ未満で赤色 (V)
VOLTAGE_FONT_SIZE = 44       # 文字サイズ
VOLTAGE_PAD_X = 12           # バッジ内側の左右余白 (px)
VOLTAGE_PAD_Y = 3            # バッジ内側の上下余白 (px)

VOLTAGE_BG_COLOR = rl.Color(36, 36, 36, 220)          # 黒背景に馴染むダークグレーバッジ
VOLTAGE_COLOR_OK = rl.Color(255, 255, 255, 240)       # 12.5V以上: 白
VOLTAGE_COLOR_WARN = rl.Color(255, 210, 0, 255)       # 12.0〜12.4V: 黄
VOLTAGE_COLOR_CRIT = rl.Color(255, 65, 65, 255)       # 12.0V未満: 赤
VOLTAGE_COLOR_NA = rl.Color(170, 170, 170, 200)       # 未受信時: グレー


class MiciHomeLayoutSP(MiciHomeLayout):
  def __init__(self):
    super().__init__()
    self._openpilot_label = UnifiedLabel("zoompilot", font_size=88, font_weight=FontWeight.AUDIOWIDE, max_width=480, wrap_text=False)
    self._voltage_font = gui_app.font(FontWeight.SEMI_BOLD)
    # upstream's retired long press, which switched experimental mode, switches Set Speed Assist
    self.set_long_press_callback(ui_state.toggle_speed_assist)
    # after the network icon, where upstream showed experimental mode: alpha longitudinal, then
    # Set Speed Assist, each 40 px of ink like upstream's footer icons
    self._long_icon = LongitudinalIcon()
    self._long_icon.set_visible(lambda: ui_state.has_longitudinal_control)
    self._speed_assist_icon = SpeedAssistIcon()
    self._speed_assist_icon.set_visible(lambda: ui_state.speed_assist_active)
    for i, icon in enumerate((self._long_icon, self._speed_assist_icon)):
      self._status_bar_layout.add_widget(icon)
      self._status_bar_layout.widgets.insert(2 + i, self._status_bar_layout.widgets.pop())

  def _set_chestnut_visibility(self):
    usb_connected = ui_state.usb_connected
    usb_unknown = ui_state.usb_unknown
    chestnut_state = ui_state.chestnut_state
    loading = chestnut_state == ChestnutState.LOADING
    # ready, and only a swap window away: steady rather than the loading pulse,
    # dim rather than the solid green of a model that is driving
    waiting = chestnut_state == ChestnutState.WAITING

    # the port is known while Jetlink holds it, whatever enumerated
    failed = chestnut_state in (ChestnutState.UNCOMPILED, ChestnutState.FAILED)
    self._usb_icon.set_visible(usb_connected and usb_unknown and not ui_state.adb_blocked and not failed)
    self._chestnut_loading_icon.set_opacity(0.35 + 0.65 * (0.5 - 0.5 * math.cos(rl.get_time() * 6.0)))
    self._chestnut_loading_icon.set_visible(not usb_unknown and loading)
    self._chestnut_icon.set_opacity(0.5 if waiting else 1.0)
    self._chestnut_icon.set_visible(not usb_unknown and not loading and
                                    chestnut_state in (ChestnutState.READY, ChestnutState.ACTIVE,
                                                       ChestnutState.WAITING))
    # a failed chestnut drops its USB, the icon stays (as upstream)
    self._chestnut_failed_icon.set_visible(failed)

  def _render(self, rect):
    super()._render(rect)
    self._render_voltage()
    if ui_state.home_model_name:
      self._render_model_name(ui_state.home_model_name.lower())

  def _render_voltage(self):
    if ui_state.sm.alive.get("peripheralState", False):
      raw_mv = ui_state.sm["peripheralState"].voltage
      voltage_v = (raw_mv / 1000.0 + VOLTAGE_OFFSET) if raw_mv > 0 else None
    else:
      voltage_v = None

    if voltage_v is None:
      text = "--.-V" if VOLTAGE_DECIMALS == 1 else "--.--V"
      color = VOLTAGE_COLOR_NA
    else:
      display_v = round(voltage_v, VOLTAGE_DECIMALS)
      text = f"{display_v:.{VOLTAGE_DECIMALS}f}V"
      if display_v < VOLTAGE_CRIT_LOW:
        color = VOLTAGE_COLOR_CRIT
      elif display_v < VOLTAGE_WARN_LOW:
        color = VOLTAGE_COLOR_WARN
      else:
        color = VOLTAGE_COLOR_OK

    text_size = measure_text_cached(self._voltage_font, text, VOLTAGE_FONT_SIZE)
    pill_w = text_size.x + VOLTAGE_PAD_X * 2
    pill_h = text_size.y + VOLTAGE_PAD_Y * 2
    
    # バージョン1行目(ge-hudなど)の下端と、アラートバッジ(高さ52px)の上端のあいだに収める
    x = self.rect.x + self.rect.width - pill_w - HOME_PADDING
    safe_top = self.rect.y + self._openpilot_label.font_size + self._date_label.font_size + 7
    safe_bottom = self.rect.y + self.rect.height - self._alerts_pill.rect.height - 4
    y = safe_top + max(0, (safe_bottom - safe_top - pill_h) / 2)


    pill_rect = rl.Rectangle(x, y, pill_w, pill_h)
    rl.draw_rectangle_rounded(pill_rect, 0.4, 8, VOLTAGE_BG_COLOR)
    rl.draw_text_ex(
      self._voltage_font,
      text,
      rl.Vector2(x + VOLTAGE_PAD_X, y + VOLTAGE_PAD_Y),
      VOLTAGE_FONT_SIZE,
      0,
      color,
    )

  def _render_model_name(self, name: str):
    # right aligned in the footer between the last status icon (settings always shows) and the
    # alerts pill; it elides rather than overlap either
    last_icon = next(w for w in reversed(self._status_bar_layout.widgets) if w.is_visible)
    left = last_icon.rect.x + last_icon.rect.width + MODEL_ICON_GAP
    right = self.rect.x + self.rect.width - HOME_PADDING
    if self._alert_count_callback and self._alert_count_callback() > 0:
      right = self._alerts_pill.rect.x - HOME_PADDING
    if right > left:
      gui_label(rl.Rectangle(left, self.rect.y + self.rect.height - MODEL_ROW_HEIGHT, right - left, MODEL_ROW_HEIGHT),
                name, MODEL_FONT_SIZE, MODEL_COLOR, FontWeight.ROMAN, alignment=TextAlignment.RIGHT)
