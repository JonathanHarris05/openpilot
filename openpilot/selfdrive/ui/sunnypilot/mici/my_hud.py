"""
Custom HUD & Home telemetry renderer for comma 4 (mici).
"""
from __future__ import annotations

import raylib_nb as rl

from openpilot.cereal import messaging
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.text_measure import measure_text_cached

# ==============================================================================
# 12V 電圧表示の共通設定（ここを変えればホーム・走行中の両方に同時反映される）
# ==============================================================================
VOLTAGE_OFFSET = 0.2         # 補正オフセット (V)
VOLTAGE_DECIMALS = 1         # 小数桁数 (1なら "14.0V"、2なら "14.02V")
VOLTAGE_WARN_LOW = 12.5      # これ未満で黄色 (V)
VOLTAGE_CRIT_LOW = 12.0      # これ未満で赤色 (V)

VOLTAGE_COLOR_OK = rl.Color(255, 255, 255, 240)       # 12.5V以上: 白
VOLTAGE_COLOR_WARN = rl.Color(255, 210, 0, 255)       # 12.0〜12.4V: 黄
VOLTAGE_COLOR_CRIT = rl.Color(255, 65, 65, 255)       # 12.0V未満: 赤
VOLTAGE_COLOR_NA = rl.Color(170, 170, 170, 200)       # 未受信時: グレー

# ホーム画面（ZoomPilotロゴ画面）のレイアウト設定
HOME_VOLTAGE_FONT_SIZE = 44
HOME_VOLTAGE_MARGIN_X = 8
HOME_VOLTAGE_PAD_X = 12
HOME_VOLTAGE_PAD_Y = 3
HOME_VOLTAGE_BG_COLOR = rl.Color(36, 36, 36, 220)

# 走行中HUD（onroad画面）のレイアウト設定
ONROAD_VOLTAGE_FONT_SIZE = 38
ONROAD_VOLTAGE_MARGIN_X = 14
ONROAD_VOLTAGE_MARGIN_Y = 14
ONROAD_VOLTAGE_PAD_X = 12
ONROAD_VOLTAGE_PAD_Y = 5
ONROAD_VOLTAGE_BG_COLOR = rl.Color(0, 0, 0, 150)


class MyHud:
  def __init__(self) -> None:
    self._font: rl.Font | None = None
    self._extra_sm: messaging.SubMaster | None = None
    self._voltage_v: float | None = None
    # 将来ここに水温などの保持変数を追加（例: self._coolant_c: float | None = None）

  def _get_font(self) -> rl.Font:
    if self._font is None:
      self._font = gui_app.font(FontWeight.SEMI_BOLD)
    return self._font

  def _read_voltage_v(self) -> float | None:
    # ui_state.sm に peripheralState があれば優先使用。
    # 将来の本家アプデで ui_state.py を編集しなくても専用 SubMaster で自動取得する。
    if "peripheralState" in ui_state.sm.alive:
      sm = ui_state.sm
    else:
      if self._extra_sm is None:
        self._extra_sm = messaging.SubMaster(["peripheralState"])
      self._extra_sm.update(0)
      sm = self._extra_sm

    if sm.alive.get("peripheralState", False):
      raw_mv = sm["peripheralState"].voltage
      return (raw_mv / 1000.0 + VOLTAGE_OFFSET) if raw_mv > 0 else None
    return None

  def update(self) -> None:
    self._voltage_v = self._read_voltage_v()
    # 将来ここに水温などのデータ更新処理を追加

  def _format_voltage(self) -> tuple[str, rl.Color]:
    if self._voltage_v is None:
      text = "--.-V" if VOLTAGE_DECIMALS == 1 else "--.--V"
      return text, VOLTAGE_COLOR_NA

    display_v = round(self._voltage_v, VOLTAGE_DECIMALS)
    text = f"{display_v:.{VOLTAGE_DECIMALS}f}V"
    if display_v < VOLTAGE_CRIT_LOW:
      color = VOLTAGE_COLOR_CRIT
    elif display_v < VOLTAGE_WARN_LOW:
      color = VOLTAGE_COLOR_WARN
    else:
      color = VOLTAGE_COLOR_OK
    return text, color

  def _draw_badge(
    self,
    text: str,
    color: rl.Color,
    font_size: int,
    bg_color: rl.Color,
    x: float,
    y: float,
    pad_x: int,
    pad_y: int,
    roundness: float = 0.4,
  ) -> tuple[float, float]:
    font = self._get_font()
    text_size = measure_text_cached(font, text, font_size)
    pill_w = text_size.x + pad_x * 2
    pill_h = text_size.y + pad_y * 2

    pill_rect = rl.Rectangle(x, y, pill_w, pill_h)
    rl.draw_rectangle_rounded(pill_rect, roundness, 8, bg_color)
    rl.draw_text_ex(
      font,
      text,
      rl.Vector2(x + pad_x, y + pad_y),
      font_size,
      0,
      color,
    )
    return pill_w, pill_h

  def render_home(self, home_layout) -> None:
    self.update()
    text, color = self._format_voltage()
    font = self._get_font()
    text_size = measure_text_cached(font, text, HOME_VOLTAGE_FONT_SIZE)
    pill_w = text_size.x + HOME_VOLTAGE_PAD_X * 2
    pill_h = text_size.y + HOME_VOLTAGE_PAD_Y * 2

    rect = home_layout.rect
    title_size = home_layout._openpilot_label.font_size if hasattr(home_layout, "_openpilot_label") else 88
    date_size = home_layout._date_label.font_size if hasattr(home_layout, "_date_label") else 36
    alerts_h = home_layout._alerts_pill.rect.height if hasattr(home_layout, "_alerts_pill") else 52

    x = rect.x + rect.width - pill_w - HOME_VOLTAGE_MARGIN_X
    safe_top = rect.y + title_size + date_size + 7
    safe_bottom = rect.y + rect.height - alerts_h - 4
    y = safe_top + max(0.0, (safe_bottom - safe_top - pill_h) / 2)

    self._draw_badge(
      text,
      color,
      HOME_VOLTAGE_FONT_SIZE,
      HOME_VOLTAGE_BG_COLOR,
      x,
      y,
      HOME_VOLTAGE_PAD_X,
      HOME_VOLTAGE_PAD_Y,
    )

  def render_onroad(self, rect: rl.Rectangle) -> float:
    self.update()
    text, color = self._format_voltage()
    font = self._get_font()
    text_size = measure_text_cached(font, text, ONROAD_VOLTAGE_FONT_SIZE)
    pill_w = text_size.x + ONROAD_VOLTAGE_PAD_X * 2

    x = rect.x + rect.width - pill_w - ONROAD_VOLTAGE_MARGIN_X
    y = rect.y + ONROAD_VOLTAGE_MARGIN_Y

    _, pill_h = self._draw_badge(
      text,
      color,
      ONROAD_VOLTAGE_FONT_SIZE,
      ONROAD_VOLTAGE_BG_COLOR,
      x,
      y,
      ONROAD_VOLTAGE_PAD_X,
      ONROAD_VOLTAGE_PAD_Y,
    )
    # 電圧バッジの下端Y座標を返す（将来、水温バッジをすぐ下に並べるため）
    return y + pill_h


my_hud = MyHud()
