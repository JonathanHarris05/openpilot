"""
Custom HUD & Home telemetry renderer for comma 4 (mici).
"""
from __future__ import annotations

import threading
import time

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

# ==============================================================================
# エンジン水温表示の共通設定（Bus 0 / 0x3B9 byte[5]）
# ==============================================================================
COOLANT_CAN_BUS = 0          # Bus 0 のみ参照（Bus 130 などのリターン重複を除外）
COOLANT_CAN_ID = 0x3B9       # 10進数 953
COOLANT_BYTE_INDEX = 5       # dat[5] (0始まりで6バイト目)
COOLANT_SIGNED = True        # True: 符号付きint8（氷点下対応）。未受信で0xFFが来て-1℃になるならFalseへ
COOLANT_MIN_VALID_C = -40    # 異常値ガード下限 (℃)
COOLANT_MAX_VALID_C = 127    # 異常値ガード上限 (℃)
COOLANT_STALE_SEC = 5.0      # 何秒間更新がなければ "--°C" に戻すか
COOLANT_UNIT = "°C"          # もし "°" が文字化けしたら "C" に変更

COOLANT_COLD_MAX = 40        # これ未満でシアン（冷間・暖機前）
COOLANT_OK_LOW = 70          # これ以上で緑（2ZR-FXE 適温ゾーン開始）
COOLANT_OK_HIGH = 95         # これ以下まで緑
COOLANT_WARN_HIGH = 104      # これ以下まで黄、105℃以上で赤

COOLANT_COLOR_COLD = rl.Color(90, 200, 255, 255)      # 40℃未満: シアン
COOLANT_COLOR_WARM = rl.Color(255, 255, 255, 240)     # 40〜69℃: 白
COOLANT_COLOR_OK = rl.Color(75, 235, 130, 255)        # 70〜95℃: 緑
COOLANT_COLOR_WARN = rl.Color(255, 210, 0, 255)       # 96〜104℃: 黄
COOLANT_COLOR_CRIT = rl.Color(255, 65, 65, 255)       # 105℃以上: 赤
COOLANT_COLOR_NA = rl.Color(170, 170, 170, 200)       # 未受信時: グレー

# ホーム画面（ZoomPilotロゴ画面）のレイアウト設定（今回はそのまま維持）
HOME_VOLTAGE_FONT_SIZE = 44
HOME_COOLANT_FONT_SIZE = 40
HOME_VOLTAGE_MARGIN_X = 8
HOME_BADGE_GAP_X = 10        # 水温バッジと電圧バッジの横間隔 (px)
HOME_VOLTAGE_PAD_X = 12
HOME_VOLTAGE_PAD_Y = 3
HOME_COOLANT_PAD_X = 10
HOME_COOLANT_PAD_Y = 3
HOME_BADGE_BG_COLOR = rl.Color(36, 36, 36, 220)

# 走行中HUD（onroad画面）のレイアウト設定（上＝水温大・下＝電圧小）
ONROAD_COOLANT_FONT_SIZE = 56    # 34 → 56 に拡大（もっとデカくするなら 64〜68）
ONROAD_VOLTAGE_FONT_SIZE = 24    # 38 → 24 に縮小
ONROAD_MARGIN_X = 12             # 右端からの余白 (px)
ONROAD_TOP_MARGIN_Y = 12         # 上端からの余白 (px)
ONROAD_BADGE_GAP_Y = 6           # 水温バッジと電圧バッジの縦間隔 (px)
ONROAD_COOLANT_PAD_X = 14
ONROAD_COOLANT_PAD_Y = 4
ONROAD_VOLTAGE_PAD_X = 8
ONROAD_VOLTAGE_PAD_Y = 3
ONROAD_COOLANT_TEXT_OFFSET_Y = 0 # バッジ内で文字が上下にズレて見えたら -2〜+2 で調整
ONROAD_VOLTAGE_TEXT_OFFSET_Y = 0
ONROAD_COOLANT_BG_COLOR = rl.Color(0, 0, 0, 150)  # 背景枠を消すなら最後の 150 を 0 に
ONROAD_VOLTAGE_BG_COLOR = rl.Color(0, 0, 0, 150)


class MyHud:
  def __init__(self) -> None:
    self._font: rl.Font | None = None
    self._extra_sm: messaging.SubMaster | None = None
    self._voltage_v: float | None = None

    self._coolant_c: float | None = None
    self._coolant_sample: tuple[float, float] | None = None  # (temp_c, monotonic_ts)
    self._can_lock = threading.Lock()
    self._can_thread_started = False

  def _get_font(self) -> rl.Font:
    if self._font is None:
      self._font = gui_app.font(FontWeight.SEMI_BOLD)
    return self._font

  def _start_can_worker(self) -> None:
    if self._can_thread_started:
      return
    with self._can_lock:
      if self._can_thread_started:
        return
      self._can_thread_started = True
      t = threading.Thread(target=self._can_worker_loop, name="my_hud_can", daemon=True)
      t.start()

  def _can_worker_loop(self) -> None:
    sock = None
    while True:
      try:
        if sock is None:
          sock = messaging.sub_sock("can", conflate=False)
          messaging.drain_sock_raw(sock)
        for msg in messaging.drain_sock(sock):
          for c in msg.can:
            if c.src == COOLANT_CAN_BUS and c.address == COOLANT_CAN_ID and len(c.dat) > COOLANT_BYTE_INDEX:
              raw = c.dat[COOLANT_BYTE_INDEX]
              temp_c = (raw - 256) if (COOLANT_SIGNED and raw >= 128) else raw
              if COOLANT_MIN_VALID_C <= temp_c <= COOLANT_MAX_VALID_C:
                self._coolant_sample = (float(temp_c), time.monotonic())
      except Exception:
        sock = None
        time.sleep(0.5)
        continue
      time.sleep(0.05)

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

  def _read_coolant_c(self) -> float | None:
    self._start_can_worker()
    sample = self._coolant_sample
    if sample is not None and (time.monotonic() - sample[1]) <= COOLANT_STALE_SEC:
      return sample[0]
    return None

  def update(self) -> None:
    self._voltage_v = self._read_voltage_v()
    self._coolant_c = self._read_coolant_c()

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

  def _format_coolant(self) -> tuple[str, rl.Color]:
    if self._coolant_c is None:
      return f"--{COOLANT_UNIT}", COOLANT_COLOR_NA

    display_c = round(self._coolant_c)
    text = f"{display_c}{COOLANT_UNIT}"
    if display_c < COOLANT_COLD_MAX:
      color = COOLANT_COLOR_COLD
    elif display_c < COOLANT_OK_LOW:
      color = COOLANT_COLOR_WARM
    elif display_c <= COOLANT_OK_HIGH:
      color = COOLANT_COLOR_OK
    elif display_c <= COOLANT_WARN_HIGH:
      color = COOLANT_COLOR_WARN
    else:
      color = COOLANT_COLOR_CRIT
    return text, color

  def _measure_badge(self, text: str, font_size: int, pad_x: int, pad_y: int) -> tuple[float, float]:
    font = self._get_font()
    text_size = measure_text_cached(font, text, font_size)
    return text_size.x + pad_x * 2, text_size.y + pad_y * 2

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
    text_offset_y: float = 0.0,
  ) -> tuple[float, float]:
    font = self._get_font()
    text_size = measure_text_cached(font, text, font_size)
    pill_w = text_size.x + pad_x * 2
    pill_h = text_size.y + pad_y * 2

    if bg_color.a > 0:
      pill_rect = rl.Rectangle(x, y, pill_w, pill_h)
      rl.draw_rectangle_rounded(pill_rect, roundness, 8, bg_color)
    rl.draw_text_ex(
      font,
      text,
      rl.Vector2(x + pad_x, y + pad_y + text_offset_y),
      font_size,
      0,
      color,
    )
    return pill_w, pill_h

  def render_home(self, home_layout) -> None:
    self.update()
    v_text, v_color = self._format_voltage()
    c_text, c_color = self._format_coolant()

    v_w, v_h = self._measure_badge(v_text, HOME_VOLTAGE_FONT_SIZE, HOME_VOLTAGE_PAD_X, HOME_VOLTAGE_PAD_Y)
    c_w, c_h = self._measure_badge(c_text, HOME_COOLANT_FONT_SIZE, HOME_COOLANT_PAD_X, HOME_COOLANT_PAD_Y)

    rect = home_layout.rect
    title_size = home_layout._openpilot_label.font_size if hasattr(home_layout, "_openpilot_label") else 88
    date_size = home_layout._date_label.font_size if hasattr(home_layout, "_date_label") else 36
    alerts_h = home_layout._alerts_pill.rect.height if hasattr(home_layout, "_alerts_pill") else 52

    safe_top = rect.y + title_size + date_size + 7
    safe_bottom = rect.y + rect.height - alerts_h - 4

    v_x = rect.x + rect.width - v_w - HOME_VOLTAGE_MARGIN_X
    v_y = safe_top + max(0.0, (safe_bottom - safe_top - v_h) / 2)
    self._draw_badge(
      v_text,
      v_color,
      HOME_VOLTAGE_FONT_SIZE,
      HOME_BADGE_BG_COLOR,
      v_x,
      v_y,
      HOME_VOLTAGE_PAD_X,
      HOME_VOLTAGE_PAD_Y,
    )

    c_x = v_x - HOME_BADGE_GAP_X - c_w
    c_y = safe_top + max(0.0, (safe_bottom - safe_top - c_h) / 2)
    self._draw_badge(
      c_text,
      c_color,
      HOME_COOLANT_FONT_SIZE,
      HOME_BADGE_BG_COLOR,
      c_x,
      c_y,
      HOME_COOLANT_PAD_X,
      HOME_COOLANT_PAD_Y,
    )

  def render_onroad(self, rect: rl.Rectangle) -> float:
    self.update()
    c_text, c_color = self._format_coolant()
    v_text, v_color = self._format_voltage()

    # 上段: 水温（大）
    c_w, _ = self._measure_badge(c_text, ONROAD_COOLANT_FONT_SIZE, ONROAD_COOLANT_PAD_X, ONROAD_COOLANT_PAD_Y)
    c_x = rect.x + rect.width - c_w - ONROAD_MARGIN_X
    c_y = rect.y + ONROAD_TOP_MARGIN_Y
    _, c_h = self._draw_badge(
      c_text,
      c_color,
      ONROAD_COOLANT_FONT_SIZE,
      ONROAD_COOLANT_BG_COLOR,
      c_x,
      c_y,
      ONROAD_COOLANT_PAD_X,
      ONROAD_COOLANT_PAD_Y,
      roundness=0.35,
      text_offset_y=ONROAD_COOLANT_TEXT_OFFSET_Y,
    )

    # 下段: 12V電圧（小）
    v_w, _ = self._measure_badge(v_text, ONROAD_VOLTAGE_FONT_SIZE, ONROAD_VOLTAGE_PAD_X, ONROAD_VOLTAGE_PAD_Y)
    v_x = rect.x + rect.width - v_w - ONROAD_MARGIN_X
    v_y = c_y + c_h + ONROAD_BADGE_GAP_Y
    _, v_h = self._draw_badge(
      v_text,
      v_color,
      ONROAD_VOLTAGE_FONT_SIZE,
      ONROAD_VOLTAGE_BG_COLOR,
      v_x,
      v_y,
      ONROAD_VOLTAGE_PAD_X,
      ONROAD_VOLTAGE_PAD_Y,
      roundness=0.4,
      text_offset_y=ONROAD_VOLTAGE_TEXT_OFFSET_Y,
    )
    return v_y + v_h


my_hud = MyHud()
