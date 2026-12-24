"""
Custom HUD & Home telemetry renderer for comma 4 (mici).
"""
from __future__ import annotations

import threading
import time

import raylib_nb as rl

from openpilot.cereal import log, messaging
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.text_measure import measure_text_cached

AlertSize = log.SelfdriveState.AlertSize

# ==============================================================================
# CAN 裏スレッドのポーリング設定
# ==============================================================================
# 0x1C4 (約42Hz) を取りこぼさず低遅延で拾うための待機時間 (秒)
CAN_WORKER_SLEEP_SEC = 0.02  # 50Hz ポーリング（CPU負荷はほぼ誤差）

# ==============================================================================
# アラート（レーンチェンジ・警告メッセージ）表示中のふるまい設定
# ==============================================================================
# "hide": メッセージ表示中は隠す（おすすめ）
# "dim" : 半透明に薄くして残す
# "show": 常にそのまま表示
ONROAD_ALERT_MODE = "hide"
ONROAD_ALERT_HIDE_LEVEL = "any"  # "any" / "mid_or_full" / "full"
ONROAD_ALERT_DIM_ALPHA = 0.25    # "dim" 時の不透明度 (0.0〜1.0)

# ==============================================================================
# 12V 電圧表示の共通設定（ホーム画面で補機バッテリー監視用に表示）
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
COOLANT_CAN_BUS = 0
COOLANT_CAN_ID = 0x3B9       # 10進数 953
COOLANT_BYTE_INDEX = 5       # dat[5]
COOLANT_SIGNED = True        # True: 符号付きint8（氷点下対応）
COOLANT_MIN_VALID_C = -40
COOLANT_MAX_VALID_C = 127
COOLANT_STALE_SEC = 5.0
COOLANT_UNIT = "°C"

COOLANT_COLD_MAX = 40        # 40℃未満: シアン（冷間）
COOLANT_OK_LOW = 70          # 70〜95℃: 緑（2ZR-FXE 適温）
COOLANT_OK_HIGH = 95
COOLANT_WARN_HIGH = 104      # 96〜104℃: 黄、105℃以上: 赤

COOLANT_COLOR_COLD = rl.Color(90, 200, 255, 255)
COOLANT_COLOR_WARM = rl.Color(255, 255, 255, 240)
COOLANT_COLOR_OK = rl.Color(75, 235, 130, 255)
COOLANT_COLOR_WARN = rl.Color(255, 210, 0, 255)
COOLANT_COLOR_CRIT = rl.Color(255, 65, 65, 255)
COOLANT_COLOR_NA = rl.Color(170, 170, 170, 200)

# ==============================================================================
# HV バッテリー温度表示の共通設定（Bus 0 / 0x3CB byte[4], byte[5]は吸気温度）
# ==============================================================================
HV_BATT_CAN_BUS = 0
HV_BATT_CAN_ID = 0x3CB       # 10進数 971 (7バイト, 約10Hz)
HV_BATT_BYTE_INDEX = 4       # dat[4]: HVバッテリー温度
HV_BATT_SIGNED = True
HV_BATT_CHECK_CHECKSUM = True
HV_BATT_MIN_VALID_C = -40
HV_BATT_MAX_VALID_C = 100
HV_BATT_STALE_SEC = 5.0
HV_BATT_UNIT = "°"          # さらにスリムにするなら "°" に変更（約20px短縮）

# ホーム画面用のプレフィックス（従来どおり維持）
HOME_HV_BATT_PREFIX = "HV "

# 走行中HUD用のラベル形式（ここで一発切替できる！）:
# "icon"   : 自作の横型電池アイコン（−/＋入り・文字化けゼロ・おすすめ！）
# "mini"   : 小さくて少し薄い "HV" を数字の左に添える
# "prefix" : 通常の文字列プレフィックス（下の ONROAD_HV_BATT_PREFIX を使用）
# "none"   : ラベルなし（数字と単位だけ）
ONROAD_HV_BATT_LABEL_MODE = "icon"
ONROAD_HV_BATT_PREFIX = "B "     # "prefix" モード時の文字
ONROAD_HV_MINI_TEXT = "HV"       # "mini" モード時の文字
ONROAD_HV_MINI_FONT_SIZE = 16    # "mini" モード時の文字サイズ
ONROAD_HV_MINI_ALPHA = 0.80      # "mini" モード時の濃さ（少し落として数字を主役に）
ONROAD_HV_LABEL_GAP_X = 5        # アイコン／ミニHV と温度数字の隙間 (px)

HV_BATT_VERY_COLD_MAX = 5    # 5℃未満: 青
HV_BATT_COLD_MAX = 15        # 5〜14℃: シアン
HV_BATT_OK_HIGH = 35         # 15〜35℃: 緑
HV_BATT_WARN_HIGH = 44       # 36〜44℃: 黄、45℃以上: 赤

HV_BATT_COLOR_VERY_COLD = rl.Color(95, 150, 255, 255)
HV_BATT_COLOR_COLD = rl.Color(90, 200, 255, 255)
HV_BATT_COLOR_OK = rl.Color(75, 235, 130, 255)
HV_BATT_COLOR_WARN = rl.Color(255, 210, 0, 255)
HV_BATT_COLOR_CRIT = rl.Color(255, 65, 65, 255)
HV_BATT_COLOR_NA = rl.Color(170, 170, 170, 200)

# ==============================================================================
# エンジン回転数表示の設定（Bus 0 / 0x1C4 ENG1F07 byte[0:2]）
# ==============================================================================
RPM_CAN_BUS = 0
RPM_CAN_ID = 0x1C4           # 10進数 452 (8バイト, 約42.2Hz)
RPM_SCALE = 0.78125          # toyota_2017_ref_pt.dbc の NE1 係数 (実車HAとズレていたら 0.8 や 1.0 に調整)
RPM_CHECK_CHECKSUM = True
RPM_STALE_SEC = 2.0
RPM_EV_THRESHOLD = 10        # これ未満ならエンジン停止とみなして "EV" 表示
RPM_ROUND_STEP = 1           # 1rpm単位まで表示
RPM_DISPLAY_INTERVAL_SEC = 0.08  # 約12.5Hz（キビキビ: 0.05 / 生レート直結: 0.0）
RPM_FIXED_WIDTH = True       # 稼働中は4桁幅でバッジ幅を固定し横ブレ防止
RPM_UNIT = ""
RPM_MAX_VALID = 8000

# 2ZR-FXE の高効率ゾーンに合わせた色分け
RPM_EFFICIENT_LOW = 1500     # 1500〜2800rpm: 緑（BSFC高効率ゾーン）
RPM_EFFICIENT_HIGH = 2800
RPM_WARN_HIGH = 4000         # 2801〜4000rpm: 黄、4001rpm以上: 赤

RPM_COLOR_EV = rl.Color(90, 200, 255, 230)            # EV走行（停止中）: シアン
RPM_COLOR_LOW = rl.Color(255, 255, 255, 240)          # 暖機・低回転: 白
RPM_COLOR_EFFICIENT = rl.Color(75, 235, 130, 255)     # 高効率域: 緑
RPM_COLOR_WARN = rl.Color(255, 210, 0, 255)           # 中〜高負荷: 黄
RPM_COLOR_CRIT = rl.Color(255, 65, 65, 255)           # 高回転: 赤
RPM_COLOR_NA = rl.Color(170, 170, 170, 200)           # 未受信: グレー

# ==============================================================================
# 先行車との車間距離・車間時間 (THW) 表示の設定（radarState.leadOne）
# ==============================================================================
LEAD_HIDE_WHEN_NONE = True   # True: 前走車がいない時はバッジを隠す / False: "--m" 表示
LEAD_SHOW_THW = True         # True: 走行中は "28m 1.4s" のように車間時間(秒)も併記
LEAD_THW_MIN_SPEED_MPS = 4.0 # これ以上 (約14.4km/h以上) でTHWを計算・表示
LEAD_THW_CRIT = 1.0          # 1.0秒未満: 赤
LEAD_THW_WARN = 1.5          # 1.0〜1.4秒: 黄
LEAD_TTC_CRIT = 2.5          # 急接近 (衝突予測時間 2.5秒未満): 赤
LEAD_LOW_SPEED_WARN_M = 5.0  # 低速・停車時に 5m 未満で黄

LEAD_COLOR_OK = rl.Color(255, 255, 255, 240)
LEAD_COLOR_WARN = rl.Color(255, 210, 0, 255)
LEAD_COLOR_CRIT = rl.Color(255, 65, 65, 255)
LEAD_COLOR_NA = rl.Color(170, 170, 170, 180)

# ==============================================================================
# ホーム画面（ZoomPilotロゴ画面）のレイアウト設定（12V電圧を維持）
# ==============================================================================
HOME_SHOW_HV_BATT = True
HOME_COOLANT_FONT_SIZE = 38
HOME_HV_BATT_FONT_SIZE = 32
HOME_VOLTAGE_FONT_SIZE = 34
HOME_MARGIN_X = 8
HOME_BADGE_GAP_X = 8
HOME_COOLANT_PAD_X = 10
HOME_COOLANT_PAD_Y = 3
HOME_HV_BATT_PAD_X = 9
HOME_HV_BATT_PAD_Y = 3
HOME_VOLTAGE_PAD_X = 10
HOME_VOLTAGE_PAD_Y = 3
HOME_BADGE_BG_COLOR = rl.Color(36, 36, 36, 220)

# ==============================================================================
# 走行中HUD（onroad画面）のレイアウト設定
# ==============================================================================
# "vertical" : 右上縦3段（上＝水温大 → 中＝回転数大 → 下＝HV温度）横スリム・おすすめ
# "top_pair" : 上段＝回転数大＋水温大を横並び → 下段＝HV温度（縦コンパクト）
ONROAD_LAYOUT = "vertical"

# 車間距離の配置場所:
# "next_to_hv"   : HVバッテリー温度のすぐ左隣に横並び（前走車なし時は自動非表示）
# "bottom_right" : 画面右下に独立配置（右上を機関3項目だけでスッキリさせる）
# "hide"         : 車間距離を表示しない
ONROAD_LEAD_POS = "next_to_hv"

ONROAD_COOLANT_FONT_SIZE = 58    # エンジン水温（主役・大）
ONROAD_RPM_FONT_SIZE = 54        # エンジン回転数（水温とほぼ同じ大サイズ・4桁幅補正）
ONROAD_HV_BATT_FONT_SIZE = 36    # 26 → 36 に拡大（さらに大きくするなら 38〜40）
ONROAD_LEAD_FONT_SIZE = 22       # 車間距離 (28m 1.4s)

ONROAD_MARGIN_X = 10
ONROAD_TOP_MARGIN_Y = 8
ONROAD_BOTTOM_MARGIN_Y = 10      # "bottom_right" 時の画面下端からの余白
ONROAD_BADGE_GAP_Y = 5           # 上下のバッジ間隔 (px)
ONROAD_SUB_GAP_X = 6             # 横並び時の間隔 (px)

ONROAD_COOLANT_PAD_X = 12
ONROAD_COOLANT_PAD_Y = 2
ONROAD_RPM_PAD_X = 11
ONROAD_RPM_PAD_Y = 2
ONROAD_HV_BATT_PAD_X = 10
ONROAD_HV_BATT_PAD_Y = 2
ONROAD_LEAD_PAD_X = 8
ONROAD_LEAD_PAD_Y = 2

ONROAD_COOLANT_TEXT_OFFSET_Y = 0
ONROAD_RPM_TEXT_OFFSET_Y = 0
ONROAD_HV_BATT_TEXT_OFFSET_Y = 0
ONROAD_LEAD_TEXT_OFFSET_Y = 0

ONROAD_COOLANT_BG_COLOR = rl.Color(0, 0, 0, 150)
ONROAD_RPM_BG_COLOR = rl.Color(0, 0, 0, 150)
ONROAD_HV_BATT_BG_COLOR = rl.Color(0, 0, 0, 150)
ONROAD_LEAD_BG_COLOR = rl.Color(0, 0, 0, 150)


class MyHud:
  def __init__(self) -> None:
    self._font: rl.Font | None = None
    self._extra_sm: messaging.SubMaster | None = None
    self._extra_sm_checked = False

    self._voltage_v: float | None = None

    self._coolant_c: float | None = None
    self._coolant_sample: tuple[float, float] | None = None

    self._hv_batt_c: float | None = None
    self._hv_batt_sample: tuple[float, float] | None = None

    self._rpm: float | None = None
    self._rpm_sample: tuple[float, float] | None = None
    self._rpm_display_val: float | None = None
    self._rpm_display_ts: float = 0.0

    self._lead_d_rel: float | None = None
    self._lead_v_rel: float | None = None
    self._lead_thw: float | None = None

    self._can_lock = threading.Lock()
    self._can_thread_started = False

  def _get_font(self) -> rl.Font:
    if self._font is None:
      self._font = gui_app.font(FontWeight.SEMI_BOLD)
    return self._font

  def _ensure_extra_sm(self) -> None:
    # ui_state.sm に存在しないサービスだけを自動的に専用 SubMaster で購読する
    if not self._extra_sm_checked:
      self._extra_sm_checked = True
      needed = ["peripheralState", "radarState", "carState"]
      missing = [s for s in needed if s not in ui_state.sm.alive]
      if missing:
        self._extra_sm = messaging.SubMaster(missing)
    if self._extra_sm is not None:
      self._extra_sm.update(0)

  def _get_sm_for(self, service: str) -> messaging.SubMaster | None:
    if service in ui_state.sm.alive:
      return ui_state.sm
    if self._extra_sm is not None and service in self._extra_sm.alive:
      return self._extra_sm
    return None

  def _scale_alpha(self, color: rl.Color, factor: float) -> rl.Color:
    if factor >= 0.999:
      return color
    clamped = max(0.0, min(1.0, factor))
    return rl.Color(color.r, color.g, color.b, int(color.a * clamped))

  def _is_alert_active(self) -> bool:
    if ONROAD_ALERT_MODE == "show":
      return False
    if "selfdriveState" not in ui_state.sm.alive:
      return False
    if not ui_state.sm.alive.get("selfdriveState", False):
      return False
    try:
      size = ui_state.sm["selfdriveState"].alertSize
      if ONROAD_ALERT_HIDE_LEVEL == "full":
        return size == AlertSize.full
      if ONROAD_ALERT_HIDE_LEVEL == "mid_or_full":
        return size in (AlertSize.mid, AlertSize.full)
      return size != AlertSize.none
    except Exception:
      return False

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
          now = time.monotonic()
          for c in msg.can:
            if c.src == COOLANT_CAN_BUS and c.address == COOLANT_CAN_ID and len(c.dat) > COOLANT_BYTE_INDEX:
              raw = c.dat[COOLANT_BYTE_INDEX]
              temp_c = (raw - 256) if (COOLANT_SIGNED and raw >= 128) else raw
              if COOLANT_MIN_VALID_C <= temp_c <= COOLANT_MAX_VALID_C:
                self._coolant_sample = (float(temp_c), now)
            elif c.src == HV_BATT_CAN_BUS and c.address == HV_BATT_CAN_ID and len(c.dat) > HV_BATT_BYTE_INDEX:
              if HV_BATT_CHECK_CHECKSUM and len(c.dat) == 7:
                chk = (0x03 + 0xCB + 7 + sum(c.dat[:6])) & 0xFF
                if chk != c.dat[6]:
                  continue
              raw = c.dat[HV_BATT_BYTE_INDEX]
              temp_c = (raw - 256) if (HV_BATT_SIGNED and raw >= 128) else raw
              if HV_BATT_MIN_VALID_C <= temp_c <= HV_BATT_MAX_VALID_C:
                self._hv_batt_sample = (float(temp_c), now)
            elif c.src == RPM_CAN_BUS and c.address == RPM_CAN_ID and len(c.dat) >= 2:
              if RPM_CHECK_CHECKSUM and len(c.dat) == 8:
                chk = (0x01 + 0xC4 + 8 + sum(c.dat[:7])) & 0xFF
                if chk != c.dat[7]:
                  continue
              raw_rpm = int.from_bytes(c.dat[0:2], "big", signed=True)
              rpm = max(0.0, raw_rpm * RPM_SCALE)
              if rpm <= RPM_MAX_VALID:
                self._rpm_sample = (rpm, now)
      except Exception:
        sock = None
        time.sleep(0.5)
        continue
      time.sleep(CAN_WORKER_SLEEP_SEC)

  def _read_voltage_v(self) -> float | None:
    sm = self._get_sm_for("peripheralState")
    if sm is not None and sm.alive.get("peripheralState", False):
      raw_mv = sm["peripheralState"].voltage
      return (raw_mv / 1000.0 + VOLTAGE_OFFSET) if raw_mv > 0 else None
    return None

  def _read_coolant_c(self) -> float | None:
    self._start_can_worker()
    sample = self._coolant_sample
    if sample is not None and (time.monotonic() - sample[1]) <= COOLANT_STALE_SEC:
      return sample[0]
    return None

  def _read_hv_batt_c(self) -> float | None:
    self._start_can_worker()
    sample = self._hv_batt_sample
    if sample is not None and (time.monotonic() - sample[1]) <= HV_BATT_STALE_SEC:
      return sample[0]
    return None

  def _read_rpm(self) -> float | None:
    self._start_can_worker()
    now = time.monotonic()
    sample = self._rpm_sample
    if sample is None or (now - sample[1]) > RPM_STALE_SEC:
      self._rpm_display_val = None
      return None

    latest = sample[0]
    prev = self._rpm_display_val
    # EV⇔エンジン始動/停止の切り替わりは遅延ゼロで即反映、稼働中のみ間隔制御
    state_changed = (
      prev is None
      or (prev < RPM_EV_THRESHOLD) != (latest < RPM_EV_THRESHOLD)
    )
    if state_changed or RPM_DISPLAY_INTERVAL_SEC <= 0.0 or (now - self._rpm_display_ts) >= RPM_DISPLAY_INTERVAL_SEC:
      self._rpm_display_val = latest
      self._rpm_display_ts = now
    return self._rpm_display_val

  def _read_lead(self) -> tuple[float | None, float | None, float | None]:
    if ONROAD_LEAD_POS == "hide":
      return None, None, None
    sm_radar = self._get_sm_for("radarState")
    if sm_radar is None or not sm_radar.alive.get("radarState", False):
      return None, None, None
    try:
      lead = sm_radar["radarState"].leadOne
      if not lead.status:
        return None, None, None
      d_rel = float(lead.dRel)
      v_rel = float(lead.vRel)
      if d_rel < 0.0:
        return None, None, None

      thw = None
      sm_car = self._get_sm_for("carState")
      if sm_car is not None and sm_car.alive.get("carState", False):
        v_ego = float(sm_car["carState"].vEgo)
        if v_ego >= LEAD_THW_MIN_SPEED_MPS:
          thw = d_rel / v_ego
      return d_rel, v_rel, thw
    except Exception:
      return None, None, None

  def update(self) -> None:
    self._ensure_extra_sm()
    self._voltage_v = self._read_voltage_v()
    self._coolant_c = self._read_coolant_c()
    self._hv_batt_c = self._read_hv_batt_c()
    self._rpm = self._read_rpm()
    self._lead_d_rel, self._lead_v_rel, self._lead_thw = self._read_lead()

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

  def _format_hv_batt_value(self) -> tuple[str, rl.Color]:
    if self._hv_batt_c is None:
      return f"--{HV_BATT_UNIT}", HV_BATT_COLOR_NA

    display_c = round(self._hv_batt_c)
    text = f"{display_c}{HV_BATT_UNIT}"
    if display_c < HV_BATT_VERY_COLD_MAX:
      color = HV_BATT_COLOR_VERY_COLD
    elif display_c < HV_BATT_COLD_MAX:
      color = HV_BATT_COLOR_COLD
    elif display_c <= HV_BATT_OK_HIGH:
      color = HV_BATT_COLOR_OK
    elif display_c <= HV_BATT_WARN_HIGH:
      color = HV_BATT_COLOR_WARN
    else:
      color = HV_BATT_COLOR_CRIT
    return text, color

  def _format_hv_batt_home(self) -> tuple[str, rl.Color]:
    val_text, color = self._format_hv_batt_value()
    return f"{HOME_HV_BATT_PREFIX}{val_text}", color

  def _format_rpm(self) -> tuple[str, rl.Color]:
    if self._rpm is None:
      return "---", RPM_COLOR_NA
    if self._rpm < RPM_EV_THRESHOLD:
      return "EV", RPM_COLOR_EV

    step = max(1, RPM_ROUND_STEP)
    display_rpm = int(round(self._rpm / step) * step) if step > 1 else round(self._rpm)
    text = f"{display_rpm}{RPM_UNIT}"
    if display_rpm > RPM_WARN_HIGH:
      color = RPM_COLOR_CRIT
    elif display_rpm > RPM_EFFICIENT_HIGH:
      color = RPM_COLOR_WARN
    elif display_rpm >= RPM_EFFICIENT_LOW:
      color = RPM_COLOR_EFFICIENT
    else:
      color = RPM_COLOR_LOW
    return text, color

  def _format_lead(self) -> tuple[str | None, rl.Color]:
    if ONROAD_LEAD_POS == "hide":
      return None, LEAD_COLOR_NA
    if self._lead_d_rel is None:
      if LEAD_HIDE_WHEN_NONE:
        return None, LEAD_COLOR_NA
      return "--m", LEAD_COLOR_NA

    d_rel = self._lead_d_rel
    v_rel = self._lead_v_rel if self._lead_v_rel is not None else 0.0
    thw = self._lead_thw

    dist_str = f"{d_rel:.1f}m" if d_rel < 10.0 else f"{round(d_rel)}m"
    if LEAD_SHOW_THW and thw is not None:
      text = f"{dist_str} {min(thw, 9.9):.1f}s"
    else:
      text = dist_str

    # 急接近 (TTC) または 車間時間 (THW) で色分け
    ttc = (d_rel / (-v_rel)) if v_rel < -0.5 else 999.0
    if ttc < LEAD_TTC_CRIT or (thw is not None and thw < LEAD_THW_CRIT):
      color = LEAD_COLOR_CRIT
    elif (thw is not None and thw < LEAD_THW_WARN) or (thw is None and d_rel < LEAD_LOW_SPEED_WARN_M):
      color = LEAD_COLOR_WARN
    else:
      color = LEAD_COLOR_OK
    return text, color

  def _measure_badge(
    self,
    text: str,
    font_size: int,
    pad_x: int,
    pad_y: int,
    min_width: float = 0.0,
  ) -> tuple[float, float]:
    font = self._get_font()
    text_size = measure_text_cached(font, text, font_size)
    return max(text_size.x + pad_x * 2, min_width), text_size.y + pad_y * 2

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
    min_width: float = 0.0,
    align: str = "left",
  ) -> tuple[float, float]:
    font = self._get_font()
    text_size = measure_text_cached(font, text, font_size)
    pill_w = max(text_size.x + pad_x * 2, min_width)
    pill_h = text_size.y + pad_y * 2

    if bg_color.a > 0:
      pill_rect = rl.Rectangle(x, y, pill_w, pill_h)
      rl.draw_rectangle_rounded(pill_rect, roundness, 8, bg_color)

    if align == "right":
      text_x = x + pill_w - pad_x - text_size.x
    elif align == "center":
      text_x = x + (pill_w - text_size.x) / 2
    else:
      text_x = x + pad_x

    rl.draw_text_ex(
      font,
      text,
      rl.Vector2(text_x, y + pad_y + text_offset_y),
      font_size,
      0,
      color,
    )
    return pill_w, pill_h

  def _draw_battery_icon(
    self,
    x: float,
    y: float,
    w: float,
    h: float,
    color: rl.Color,
  ) -> None:
    # 横型バッテリーを4辺＋右端の＋端子＋内部の「− / ＋」で直接描く（完全中抜きで0に見えない）
    # 実機で動作確認済みの draw_rectangle_rounded のみ使用し、API差異を回避する
    cap_w = max(4.0, round(h * 0.20))
    cap_h = max(8.0, round(h * 0.48))
    body_w = max(18.0, w - cap_w)
    t = max(2.0, round(h * 0.10))

    # 外枠の4辺
    rl.draw_rectangle_rounded(rl.Rectangle(x, y, body_w, t), 0.0, 4, color)
    rl.draw_rectangle_rounded(rl.Rectangle(x, y + h - t, body_w, t), 0.0, 4, color)
    rl.draw_rectangle_rounded(rl.Rectangle(x, y, t, h), 0.0, 4, color)
    rl.draw_rectangle_rounded(rl.Rectangle(x + body_w - t, y, t, h), 0.0, 4, color)

    # 右端の＋端子
    cap_y = y + (h - cap_h) / 2
    rl.draw_rectangle_rounded(rl.Rectangle(x + body_w - 0.5, cap_y, cap_w + 0.5, cap_h), 0.35, 4, color)

    # 内部の「−」と「＋」（SOC残量ゲージと誤認させず、一目で電池と分かるようにする）
    inner_x = x + t
    inner_w = body_w - t * 2
    cy = y + h / 2
    bar_len = max(5.0, round(h * 0.30))

    # 左側: −
    minus_cx = inner_x + inner_w * 0.27
    rl.draw_rectangle_rounded(
      rl.Rectangle(minus_cx - bar_len / 2, cy - t / 2, bar_len, t),
      0.0,
      4,
      color,
    )

    # 右側: ＋
    plus_cx = inner_x + inner_w * 0.73
    rl.draw_rectangle_rounded(
      rl.Rectangle(plus_cx - bar_len / 2, cy - t / 2, bar_len, t),
      0.0,
      4,
      color,
    )
    rl.draw_rectangle_rounded(
      rl.Rectangle(plus_cx - t / 2, cy - bar_len / 2, t, bar_len),
      0.0,
      4,
      color,
    )

  def _layout_hv_onroad(self, val_text: str) -> dict:
    font = self._get_font()
    mode = ONROAD_HV_BATT_LABEL_MODE

    if mode == "prefix":
      full_text = f"{ONROAD_HV_BATT_PREFIX}{val_text}"
      full_size = measure_text_cached(font, full_text, ONROAD_HV_BATT_FONT_SIZE)
      return {
        "mode": "prefix",
        "text": full_text,
        "w": full_size.x + ONROAD_HV_BATT_PAD_X * 2,
        "h": full_size.y + ONROAD_HV_BATT_PAD_Y * 2,
      }

    val_size = measure_text_cached(font, val_text, ONROAD_HV_BATT_FONT_SIZE)
    if mode == "icon":
      icon_h = max(20.0, round(val_size.y * 0.56))
      cap_w = max(4.0, round(icon_h * 0.20))
      body_w = round(icon_h * 1.45)
      icon_w = body_w + cap_w
      label_w = icon_w + ONROAD_HV_LABEL_GAP_X + 1.0
      content_h = max(val_size.y, icon_h)
      return {
        "mode": "icon",
        "val_text": val_text,
        "val_size": val_size,
        "icon_w": icon_w,
        "icon_h": icon_h,
        "label_w": label_w,
        "content_h": content_h,
        "w": label_w + val_size.x + ONROAD_HV_BATT_PAD_X * 2,
        "h": content_h + ONROAD_HV_BATT_PAD_Y * 2,
      }

    if mode == "mini":
      mini_size = measure_text_cached(font, ONROAD_HV_MINI_TEXT, ONROAD_HV_MINI_FONT_SIZE)
      label_w = mini_size.x + ONROAD_HV_LABEL_GAP_X
      content_h = max(val_size.y, mini_size.y)
      return {
        "mode": "mini",
        "val_text": val_text,
        "val_size": val_size,
        "mini_size": mini_size,
        "label_w": label_w,
        "content_h": content_h,
        "w": label_w + val_size.x + ONROAD_HV_BATT_PAD_X * 2,
        "h": content_h + ONROAD_HV_BATT_PAD_Y * 2,
      }

    # "none": 数字と単位のみ
    return {
      "mode": "none",
      "text": val_text,
      "w": val_size.x + ONROAD_HV_BATT_PAD_X * 2,
      "h": val_size.y + ONROAD_HV_BATT_PAD_Y * 2,
    }

  def _draw_hv_onroad(
    self,
    layout: dict,
    color: rl.Color,
    bg_color: rl.Color,
    x: float,
    y: float,
  ) -> None:
    mode = layout["mode"]
    if mode in ("prefix", "none"):
      self._draw_badge(
        layout["text"],
        color,
        ONROAD_HV_BATT_FONT_SIZE,
        bg_color,
        x,
        y,
        ONROAD_HV_BATT_PAD_X,
        ONROAD_HV_BATT_PAD_Y,
        roundness=0.4,
        text_offset_y=ONROAD_HV_BATT_TEXT_OFFSET_Y,
      )
      return

    font = self._get_font()
    pill_w = layout["w"]
    pill_h = layout["h"]
    content_h = layout["content_h"]
    val_size = layout["val_size"]

    if bg_color.a > 0:
      rl.draw_rectangle_rounded(rl.Rectangle(x, y, pill_w, pill_h), 0.4, 8, bg_color)

    if mode == "icon":
      ix = x + ONROAD_HV_BATT_PAD_X
      iy = y + ONROAD_HV_BATT_PAD_Y + (content_h - layout["icon_h"]) / 2
      self._draw_battery_icon(ix, iy, layout["icon_w"], layout["icon_h"], color)
    elif mode == "mini":
      mini_size = layout["mini_size"]
      mx = x + ONROAD_HV_BATT_PAD_X
      my = y + ONROAD_HV_BATT_PAD_Y + (content_h - mini_size.y) / 2
      mini_color = self._scale_alpha(color, ONROAD_HV_MINI_ALPHA)
      rl.draw_text_ex(font, ONROAD_HV_MINI_TEXT, rl.Vector2(mx, my), ONROAD_HV_MINI_FONT_SIZE, 0, mini_color)

    vx = x + ONROAD_HV_BATT_PAD_X + layout["label_w"]
    vy = y + ONROAD_HV_BATT_PAD_Y + (content_h - val_size.y) / 2 + ONROAD_HV_BATT_TEXT_OFFSET_Y
    rl.draw_text_ex(font, layout["val_text"], rl.Vector2(vx, vy), ONROAD_HV_BATT_FONT_SIZE, 0, color)

  def render_home(self, home_layout) -> None:
    self.update()
    v_text, v_color = self._format_voltage()
    b_text, b_color = self._format_hv_batt_home()
    c_text, c_color = self._format_coolant()

    rect = home_layout.rect
    title_size = home_layout._openpilot_label.font_size if hasattr(home_layout, "_openpilot_label") else 88
    date_size = home_layout._date_label.font_size if hasattr(home_layout, "_date_label") else 36
    alerts_h = home_layout._alerts_pill.rect.height if hasattr(home_layout, "_alerts_pill") else 52

    safe_top = rect.y + title_size + date_size + 7
    safe_bottom = rect.y + rect.height - alerts_h - 4

    # 右から順に [水温] [HV温度] [12V電圧] と並べる
    cur_right = rect.x + rect.width - HOME_MARGIN_X

    v_w, v_h = self._measure_badge(v_text, HOME_VOLTAGE_FONT_SIZE, HOME_VOLTAGE_PAD_X, HOME_VOLTAGE_PAD_Y)
    v_x = cur_right - v_w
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
    cur_right = v_x - HOME_BADGE_GAP_X

    if HOME_SHOW_HV_BATT:
      b_w, b_h = self._measure_badge(b_text, HOME_HV_BATT_FONT_SIZE, HOME_HV_BATT_PAD_X, HOME_HV_BATT_PAD_Y)
      b_x = cur_right - b_w
      b_y = safe_top + max(0.0, (safe_bottom - safe_top - b_h) / 2)
      self._draw_badge(
        b_text,
        b_color,
        HOME_HV_BATT_FONT_SIZE,
        HOME_BADGE_BG_COLOR,
        b_x,
        b_y,
        HOME_HV_BATT_PAD_X,
        HOME_HV_BATT_PAD_Y,
      )
      cur_right = b_x - HOME_BADGE_GAP_X

    c_w, c_h = self._measure_badge(c_text, HOME_COOLANT_FONT_SIZE, HOME_COOLANT_PAD_X, HOME_COOLANT_PAD_Y)
    c_x = cur_right - c_w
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
    # アラート中も裏で値更新だけは続ける（消えた瞬間に最新値を出すため）
    self.update()

    alpha = 1.0
    if self._is_alert_active():
      if ONROAD_ALERT_MODE == "hide":
        return 0.0
      if ONROAD_ALERT_MODE == "dim":
        alpha = ONROAD_ALERT_DIM_ALPHA

    c_text, c_color = self._format_coolant()
    r_text, r_color = self._format_rpm()
    b_val_text, b_color = self._format_hv_batt_value()
    l_text, l_color = self._format_lead()

    c_color = self._scale_alpha(c_color, alpha)
    r_color = self._scale_alpha(r_color, alpha)
    b_color = self._scale_alpha(b_color, alpha)
    l_color = self._scale_alpha(l_color, alpha)

    c_bg = self._scale_alpha(ONROAD_COOLANT_BG_COLOR, alpha)
    r_bg = self._scale_alpha(ONROAD_RPM_BG_COLOR, alpha)
    b_bg = self._scale_alpha(ONROAD_HV_BATT_BG_COLOR, alpha)
    l_bg = self._scale_alpha(ONROAD_LEAD_BG_COLOR, alpha)

    right_edge = rect.x + rect.width - ONROAD_MARGIN_X

    # 1段目右: エンジン水温（大）
    c_w, _ = self._measure_badge(c_text, ONROAD_COOLANT_FONT_SIZE, ONROAD_COOLANT_PAD_X, ONROAD_COOLANT_PAD_Y)
    c_x = right_edge - c_w
    c_y = rect.y + ONROAD_TOP_MARGIN_Y
    _, c_h = self._draw_badge(
      c_text,
      c_color,
      ONROAD_COOLANT_FONT_SIZE,
      c_bg,
      c_x,
      c_y,
      ONROAD_COOLANT_PAD_X,
      ONROAD_COOLANT_PAD_Y,
      roundness=0.35,
      text_offset_y=ONROAD_COOLANT_TEXT_OFFSET_Y,
    )

    # エンジン稼働中（数字表示時）のみ4桁固定幅にして横ブレを防止
    r_is_numeric = r_text not in ("EV", "---")
    r_min_w = 0.0
    if RPM_FIXED_WIDTH and r_is_numeric:
      r_min_w, _ = self._measure_badge(f"8888{RPM_UNIT}", ONROAD_RPM_FONT_SIZE, ONROAD_RPM_PAD_X, ONROAD_RPM_PAD_Y)
    r_align = "right" if r_min_w > 0.0 else "left"

    r_w, r_h = self._measure_badge(
      r_text,
      ONROAD_RPM_FONT_SIZE,
      ONROAD_RPM_PAD_X,
      ONROAD_RPM_PAD_Y,
      min_width=r_min_w,
    )

    if ONROAD_LAYOUT == "top_pair":
      # 上段左: エンジン回転数（水温とほぼ同じ大サイズで横並び・縦中央揃え）
      r_x = c_x - ONROAD_SUB_GAP_X - r_w
      r_y = c_y + (c_h - r_h) / 2
      self._draw_badge(
        r_text,
        r_color,
        ONROAD_RPM_FONT_SIZE,
        r_bg,
        r_x,
        r_y,
        ONROAD_RPM_PAD_X,
        ONROAD_RPM_PAD_Y,
        roundness=0.35,
        text_offset_y=ONROAD_RPM_TEXT_OFFSET_Y,
        min_width=r_min_w,
        align=r_align,
      )
      hv_y = max(c_y + c_h, r_y + r_h) + ONROAD_BADGE_GAP_Y
    else:
      # "vertical" (デフォルト): 2段目にエンジン回転数（大）を右揃えで配置
      r_x = right_edge - r_w
      r_y = c_y + c_h + ONROAD_BADGE_GAP_Y
      _, r_h = self._draw_badge(
        r_text,
        r_color,
        ONROAD_RPM_FONT_SIZE,
        r_bg,
        r_x,
        r_y,
        ONROAD_RPM_PAD_X,
        ONROAD_RPM_PAD_Y,
        roundness=0.35,
        text_offset_y=ONROAD_RPM_TEXT_OFFSET_Y,
        min_width=r_min_w,
        align=r_align,
      )
      hv_y = r_y + r_h + ONROAD_BADGE_GAP_Y

    # 3段目右: HVバッテリー温度（アイコン or ミニHV or プレフィックス）
    hv_layout = self._layout_hv_onroad(b_val_text)
    b_w, b_h = hv_layout["w"], hv_layout["h"]
    b_x = right_edge - b_w
    self._draw_hv_onroad(hv_layout, b_color, b_bg, b_x, hv_y)
    bottom = hv_y + b_h

    # 車間距離（設定に応じて HV温度の左隣 / 右下独立 / 非表示）
    if l_text is not None:
      l_w, l_h = self._measure_badge(l_text, ONROAD_LEAD_FONT_SIZE, ONROAD_LEAD_PAD_X, ONROAD_LEAD_PAD_Y)
      if ONROAD_LEAD_POS == "bottom_right":
        l_x = right_edge - l_w
        l_y = rect.y + rect.height - l_h - ONROAD_BOTTOM_MARGIN_Y
      else:
        # "next_to_hv": HVバッテリー温度の左隣に縦中央揃え
        l_x = b_x - ONROAD_SUB_GAP_X - l_w
        l_y = hv_y + (b_h - l_h) / 2
      self._draw_badge(
        l_text,
        l_color,
        ONROAD_LEAD_FONT_SIZE,
        l_bg,
        l_x,
        l_y,
        ONROAD_LEAD_PAD_X,
        ONROAD_LEAD_PAD_Y,
        roundness=0.4,
        text_offset_y=ONROAD_LEAD_TEXT_OFFSET_Y,
      )
      bottom = max(bottom, l_y + l_h)

    return bottom


my_hud = MyHud()
