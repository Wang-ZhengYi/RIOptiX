"""Standalone OptiX renderer GUI: select CSV, preview, render, pause and stop."""
from __future__ import annotations

import ctypes
import csv
import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageTk

from galaxy_scene import BELTOFORION_PRESETS, GalaxyParameters, generate_galaxy
from gpu_preview import GpuPreviewError, GpuRealtimePreview
from particle_cache import cache_matches_lod, prepare_particle_cache
from particle_import import (ParticleImportError, inspect_particle_source,
                             prepare_particle_source, sample_particle_source)

FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parents[1]
PORTABLE_LAYOUT = FROZEN and (APP_DIR / "bin" / "dm3dscatter_win.exe").exists()
if PORTABLE_LAYOUT:
    # Installed/portable RIOptiX layout.  All mandatory runtime files live
    # beside the GUI, so this folder can be copied or installed independently.
    ROOT = PROJECT = APP_DIR
    EXE = APP_DIR / "bin" / "dm3dscatter_win.exe"
    DEFAULT_CSV = APP_DIR / "config" / "camera_keyframes_template_4k120_full_particles.csv"
    FFMPEG = APP_DIR / "runtime" / "ffmpeg.exe"
    FULL_DATA_CANDIDATES = (
        APP_DIR / "data" / "particles_L250_full_density.bin",
        Path.home() / "Documents" / "RIOptiX" / "particles_L250_full_density.bin",
    )
else:
    # Standalone source-tree layout.
    ROOT = PROJECT = Path(__file__).resolve().parents[1]
    EXE = PROJECT / "renderer" / "build" / "Release" / "dm3dscatter_win.exe"
    DEFAULT_CSV = PROJECT / "config" / "camera_keyframes_template_4k120_full_particles.csv"
    FFMPEG = PROJECT / ".tools" / "ffmpeg" / "ffmpeg.exe"
    FULL_DATA_CANDIDATES = (
        PROJECT / "data" / "particles_L250_full_density.bin",
        Path.home() / "Documents" / "RIOptiX" / "particles_L250_full_density.bin",
    )
DATA = next((path for path in FULL_DATA_CANDIDATES if path.exists()), FULL_DATA_CANDIDATES[0])
DEFAULT_OUTPUT_DIR = Path.home() / "Videos" / "RIOptiX_videos"


def default_output_path() -> Path:
    """Create the per-launch, minute-stamped default requested by the UI."""
    return DEFAULT_OUTPUT_DIR / f"{time.strftime('%Y_%m_%d_%H_%M')}.mp4"


DEFAULT_OUTPUT = default_output_path()
WORK = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "RIOptiX"
HARDWARE_CONFIG = WORK / "hardware.json"
LANGUAGE_CONFIG = WORK / "ui_language.txt"
CONTROLLER_CONFIG = WORK / "controller.json"
SESSION_HISTORY = WORK / "session_history.json"
IMPORT_CACHE = WORK / "import_cache"
RECORDED_PATHS = Path.home() / "Documents" / "RIOptiX" / "paths"


class XInputGamepad(ctypes.Structure):
    _fields_ = [
        ("wButtons", ctypes.c_ushort), ("bLeftTrigger", ctypes.c_ubyte),
        ("bRightTrigger", ctypes.c_ubyte), ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short), ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


class XInputState(ctypes.Structure):
    _fields_ = [("dwPacketNumber", ctypes.c_ulong), ("Gamepad", XInputGamepad)]


class XInputVibration(ctypes.Structure):
    _fields_ = [("wLeftMotorSpeed", ctypes.c_ushort), ("wRightMotorSpeed", ctypes.c_ushort)]


XINPUT_DPAD_UP, XINPUT_DPAD_DOWN = 0x0001, 0x0002
XINPUT_DPAD_LEFT, XINPUT_DPAD_RIGHT = 0x0004, 0x0008
XINPUT_MENU, XINPUT_VIEW = 0x0010, 0x0020
XINPUT_L3, XINPUT_R3 = 0x0040, 0x0080
XINPUT_LB, XINPUT_RB = 0x0100, 0x0200
XINPUT_A, XINPUT_B, XINPUT_X, XINPUT_Y = 0x1000, 0x2000, 0x4000, 0x8000
XINPUT_LT_VIRTUAL, XINPUT_RT_VIRTUAL = 0x10000, 0x20000
BUTTON_CODES = {
    "A": XINPUT_A, "B": XINPUT_B, "X": XINPUT_X, "Y": XINPUT_Y,
    "LB": XINPUT_LB, "RB": XINPUT_RB, "LT": XINPUT_LT_VIRTUAL, "RT": XINPUT_RT_VIRTUAL,
    "L3": XINPUT_L3, "R3": XINPUT_R3, "菜单": XINPUT_MENU, "视图": XINPUT_VIEW,
    "十字上": XINPUT_DPAD_UP, "十字下": XINPUT_DPAD_DOWN,
    "十字左": XINPUT_DPAD_LEFT, "十字右": XINPUT_DPAD_RIGHT,
}
BUTTON_CHOICES = tuple(BUTTON_CODES)

ZH_EN = {
    "拖动时间轴或调整参数生成预览": "Move the camera or timeline for realtime preview",
    "中键旋转 · Shift+中键平移 · Ctrl+中键推拉 · 滚轮缩放": "MMB orbit · Shift+MMB pan · Ctrl+MMB dolly · Wheel zoom",
    "渲染预览": "Render preview", "等待渲染": "Ready", "● 开始渲染": "● Start render",
    "暂停": "Pause", "暂停渲染": "Pause render", "继续渲染": "Resume render", "停止": "Stop",
    "▶ 播放成片": "▶ Play video", "关闭窗口将停止当前任务": "Closing the window stops the active job",
    "摄像机  /  CAMERA": "CAMERA", "位置 X/Y/Z": "Position X/Y/Z", "目标 X/Y/Z": "Target X/Y/Z",
    "FOV(横)°": "FOV (horizontal) °", "焦段(mm)": "Focal (mm)", "翻滚°": "Roll °", "跳转": "Apply", "读取当前": "Read current",
    "上帝视角": "God view", "halo 近景": "Halo close-up", "＋设为关键帧": "+ Add keyframe",
    "清空自定义": "Clear custom", "W/A/S/D 移动 · Ctrl/Shift 升降 · ↑↓←→ 转视角 · Q/E 翻滚 · Z/C 加速": "W/A/S/D move · Ctrl/Shift lift · Arrows look · Q/E roll · Z/C boost",
    "显示参数  /  DISPLAY": "DISPLAY", "渲染模式": "Render mode", "网页一致": "Web parity",
    "结构点大小": "Structure size", "光斑锐度": "Glow sharpness", "远景辉光增强": "Far glow boost",
    "采样率": "Sampling", "点大小": "Point size", "暗化尺度": "Dark scale", "亮度下限": "Brightness floor",
    "不透明度": "Opacity", "可视距离": "View distance", "ISO": "ISO",
    "δ 透明阈值": "δ alpha cutoff", "颜色低百分位": "Color low percentile", "颜色高百分位": "Color high percentile",
    "alpha 曲线": "Alpha curve", "拖动橙色控制点": "Drag orange control points", "辉光强度": "Bloom strength",
    "辉光半径": "Bloom radius", "辉光阈值": "Bloom threshold", "高光压缩": "Highlight compression",
    "锐化": "Sharpen", "锐化半径": "Sharpen radius", "盒线框": "Box wireframe", "halo 标记": "Halo marker",
    "颜色  /  COLOR": "COLOR", "+ 添加锚点": "+ Add anchor", "周期复制  /  PERIODIC": "PERIODIC TILING",
    "X / Y / Z 层数": "X / Y / Z copies", "HALO 定位  /  HALO": "HALO LOCATION", "微调 X/Y/Z": "Adjust X/Y/Z",
    "路径参数（高级）  /  PATH": "PATH (ADVANCED)", "起始半径": "Start radius", "中段半径": "Mid radius",
    "上帝半径": "God-view radius", "螺旋圈数": "Orbit turns", "起始相位°": "Start phase °",
    "输出与交互  /  OUTPUT": "OUTPUT & INTERACTION", "路径模式": "Path mode", "关键帧 CSV": "Keyframe CSV",
    "打开会话 / 历史记录…": "Open session / history…", "启动仅选择数据 · CSV/视频可选": "Startup selects data only · CSV/video optional",
    "粒子数据": "Particle data", "视频保存": "Video output", "选择…": "Browse…", "渲染后端": "Render backend",
    "动态范围": "Dynamic range", "H.264 直放 · HDR 需 HEVC": "H.264 compatible · HDR requires HEVC",
    "自动预览": "Auto preview", "视频时长": "Duration", "导出当前帧…": "Export current frame…",
    "自动保存进度帧": "Save progress frames", "选择目录…": "Choose folder…",
    "启用 Xbox 手柄": "Enable Xbox gamepad", "预览全屏": "Fullscreen preview",
    "视角灵敏度": "Look sensitivity", "移动灵敏度": "Move sensitivity",
    "手柄设置  /  CONTROLLER": "CONTROLLER", "左摇杆死区": "Left-stick deadzone",
    "右摇杆死区": "Right-stick deadzone", "扳机死区": "Trigger deadzone",
    "响应曲线": "Response curve", "视角加速度": "Look acceleration",
    "移动加速度": "Move acceleration", "L3 视角加速": "L3 look boost",
    "R3 移动加速": "R3 move boost", "反转视角 X": "Invert look X",
    "反转视角 Y": "Invert look Y", "交换摇杆": "Swap sticks",
    "启用震动": "Enable vibration", "震动强度": "Vibration strength",
    "全屏分辨率": "Fullscreen resolution", "预览刷新率": "Preview refresh rate",
    "按键绑定": "Button bindings", "截图 / 确认": "Snapshot / confirm",
    "路径录制": "Path recording", "保存位置": "Save position",
    "返回位置 / 返回": "Recall position / back", "HUD 菜单": "HUD menu",
    "全屏切换": "Toggle fullscreen", "左翻滚": "Roll left", "右翻滚": "Roll right",
    "桌面原生": "Desktop native",
    "实时预览": "Realtime preview", "原生预览": "Native preview",
    "路径录制中": "Recording path", "路径已保存": "Path saved",
    "关键帧文件": "Keyframe file", "预设路径": "Preset path", "自由操作": "Free camera",
    "连续结构": "Continuous structure", "离散粒子": "Discrete particles", "Windows 兼容 · H.264": "Windows compatible · H.264",
    "场景  /  SCENE": "SCENE", "暗物质宇宙网": "Dark-matter cosmic web",
    "程序化星系": "Procedural galaxy", "星系参数  /  GALAXY": "GALAXY PARAMETERS",
    "星系观测  /  GALAXY VIEW": "GALAXY VIEW",
    "星族物理色 · 稳定密度波 · 可见闭合恒星轨道": "Physical stellar colours · Stable density wave · Closed stellar orbits",
    "星系半径": "Galaxy radius", "核球半径": "Bulge radius", "角偏移": "Angular offset",
    "内偏心率": "Inner eccentricity", "外偏心率": "Outer eccentricity",
    "椭圆扰动数": "Ellipse disturbances", "扰动衰减": "Disturbance damping",
    "基础温度": "Base temperature", "时间步长": "Time step", "尘埃尺寸": "Dust size",
    "采样倍率": "Sample multiplier", "介质细节倍率": "ISM detail multiplier",
    "旋臂数量": "Spiral arms", "旋臂倾角": "Arm pitch", "旋臂强度": "Arm strength",
    "暗物质": "Dark matter", "恒星": "Stars",
    "气体": "Gas", "尘埃": "Dust", "尘埃纤维": "Dust filaments",
    "盘面厚度": "Disc thickness", "恒星数量": "Stars",
    "气体数量": "Gas", "尘埃数量": "Dust", "HII 区数量": "HII regions",
    "恒星点大小": "Stellar point size", "弥散盘辉光": "Diffuse-disc glow",
    "密度波速度": "Pattern speed", "恒星轨道速度": "Stellar orbit speed",
    "动态旋转": "Animate", "网站预设": "Website preset",
    "重新生成": "Regenerate", "程序化生成 · 不需要数据文件": "Procedural · no data file required",
    "场景": "Scene",
}
EN_ZH = {english: chinese for chinese, english in ZH_EN.items()}
OPTION_EN = {key: ZH_EN[key] for key in ("关键帧文件", "预设路径", "自由操作", "连续结构", "离散粒子", "Windows 兼容 · H.264", "桌面原生", "暗物质宇宙网", "程序化星系")}


def load_hardware_profile() -> dict[str, object]:
    try:
        value = json.loads(HARDWARE_CONFIG.read_text(encoding="utf-8-sig"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


HARDWARE_PROFILE = load_hardware_profile()
DEFAULT_BACKEND = str(HARDWARE_PROFILE.get("recommended_backend", "optix")).lower()
if DEFAULT_BACKEND not in {"optix", "cuda"}:
    DEFAULT_BACKEND = "optix"
GPU_LABEL = str(HARDWARE_PROFILE.get("gpu_name", "")).strip()
BACKEND_LABEL = (f"{GPU_LABEL} · {DEFAULT_BACKEND.upper()} 已配置" if GPU_LABEL
                 else f"默认 {DEFAULT_BACKEND.upper()} · 失败自动回退")
PARTICLE_CACHE = WORK / "particle_cache"
PREVIEW = WORK / "current_frame.png"
EFFECTIVE_CSV = WORK / "gui_effective_keyframes.csv"
PREVIEW_CSV = WORK / "gui_preview_keyframes.csv"
PREVIEW_NEXT = WORK / "current_frame_next.png"
PREVIEW_VIDEO = WORK / "interactive_preview.mp4"
MODE_CSV = WORK / "gui_mode_keyframes.csv"
PROGRESS = re.compile(r"PROGRESS frame=(\d+) total=(\d+) percent=([\d.]+) elapsed=([\d.]+) fps=([\d.]+) eta=([\d.]+)")


def duration(value: float) -> str:
    value = max(0, int(value))
    hours, remainder = divmod(value, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


class OrangeSlider(tk.Canvas):
    """Compact, flat slider matching the orange controls in the web UI."""
    def __init__(self, parent: tk.Widget, variable: tk.Variable, low: float, high: float,
                 step: float, command=None, width: int = 220) -> None:
        super().__init__(parent, width=width, height=22, bg=parent.cget("background"), bd=0,
                         highlightthickness=0, cursor="hand2")
        self.variable, self.low, self.high, self.step, self.command = variable, low, high, step, command
        self.bind("<Configure>", lambda _event: self.draw())
        self.bind("<Button-1>", self.set_from_event)
        self.bind("<B1-Motion>", self.set_from_event)
        self.bind("<ButtonRelease-1>", lambda _event: self.command() if self.command else None)
        self.variable.trace_add("write", lambda *_args: self.draw())

    def set_from_event(self, event) -> None:
        width = max(20, self.winfo_width())
        ratio = max(0.0, min(1.0, (event.x - 8) / (width - 16)))
        value = self.low + ratio * (self.high - self.low)
        value = round(value / self.step) * self.step
        if isinstance(self.variable, tk.IntVar):
            value = int(round(value))
        self.variable.set(value)

    def draw(self) -> None:
        width, y = max(20, self.winfo_width()), 11
        ratio = (float(self.variable.get()) - self.low) / max(1e-9, self.high - self.low)
        ratio = max(0.0, min(1.0, ratio)); x = 8 + ratio * (width - 16)
        if not self.find_withtag("track"):
            self.create_line(8, y, width - 8, y, fill="#69717c", width=2, tags="track")
            self.create_line(8, y, x, y, fill="#ff9500", width=3, tags="fill")
            # Persistent items avoid invalidating the whole Tk toplevel while
            # a WGL child surface is swapping frames.
            self.create_oval(x - 10, y - 8, x + 10, y + 12, fill="#020305", outline="", tags="shadow1")
            self.create_oval(x - 8, y - 7, x + 8, y + 9, fill="#080a0d", outline="", tags="shadow2")
            self.create_oval(x - 7, y - 7, x + 7, y + 7, fill="#ff9500", outline="#ffc05a",
                             width=1, tags="knob")
        else:
            self.coords("track", 8, y, width - 8, y)
            self.coords("fill", 8, y, x, y)
            self.coords("shadow1", x - 10, y - 8, x + 10, y + 12)
            self.coords("shadow2", x - 8, y - 7, x + 8, y + 9)
            self.coords("knob", x - 7, y - 7, x + 7, y + 7)


class AlphaCurveEditor(tk.Canvas):
    """Direct-manipulation four-point opacity transfer curve."""
    def __init__(self, parent: tk.Widget, variables: tuple[tk.DoubleVar, ...], command=None,
                 width: int = 350, height: int = 138) -> None:
        super().__init__(parent, width=width, height=height, bg="#060b12", bd=0,
                         highlightbackground="#1d2d40", highlightthickness=1,
                         cursor="crosshair")
        self.variables = variables
        self.command = command
        self.active: int | None = None
        self.draw_pending: str | None = None
        self.margin_x, self.margin_top, self.margin_bottom = 14, 10, 22
        self.bind("<Configure>", lambda _event: self.draw())
        self.bind("<Button-1>", self.begin_drag)
        self.bind("<B1-Motion>", self.drag)
        self.bind("<ButtonRelease-1>", self.end_drag)
        for variable in variables:
            variable.trace_add("write", lambda *_args: self.draw())

    def points(self) -> list[tuple[float, float]]:
        x1, y0, y1, x2, y2, y3 = (float(variable.get()) for variable in self.variables)
        return [(0.0, y0), (x1, y1), (x2, y2), (1.0, y3)]

    def canvas_point(self, point: tuple[float, float]) -> tuple[float, float]:
        width = max(80, self.winfo_width()) - self.margin_x * 2
        height = max(60, self.winfo_height()) - self.margin_top - self.margin_bottom
        return (self.margin_x + point[0] * width,
                self.margin_top + (1.0 - point[1]) * height)

    def value_point(self, x: float, y: float) -> tuple[float, float]:
        width = max(80, self.winfo_width()) - self.margin_x * 2
        height = max(60, self.winfo_height()) - self.margin_top - self.margin_bottom
        return (max(0.0, min(1.0, (x - self.margin_x) / width)),
                max(0.0, min(1.0, 1.0 - (y - self.margin_top) / height)))

    def begin_drag(self, event) -> None:
        positions = [self.canvas_point(point) for point in self.points()]
        self.active = min(range(4), key=lambda index:
                          (positions[index][0] - event.x) ** 2 + (positions[index][1] - event.y) ** 2)
        self.drag(event)

    def drag(self, event) -> None:
        if self.active is None:
            return
        x, y = self.value_point(event.x, event.y)
        x1, y0, y1, x2, y2, y3 = self.variables
        if self.active == 0:
            y0.set(round(y, 3))
        elif self.active == 1:
            x1.set(round(max(.04, min(float(x2.get()) - .04, x)), 3)); y1.set(round(y, 3))
        elif self.active == 2:
            x2.set(round(max(float(x1.get()) + .04, min(.96, x)), 3)); y2.set(round(y, 3))
        else:
            y3.set(round(y, 3))

    def end_drag(self, _event) -> None:
        if self.active is not None and self.command:
            self.command()
        self.active = None

    @staticmethod
    def curve_value(points: list[tuple[float, float]], x: float) -> float:
        for index in range(3):
            left, right = points[index], points[index + 1]
            if x <= right[0] or index == 2:
                t = max(0.0, min(1.0, (x - left[0]) / max(1e-6, right[0] - left[0])))
                t = t * t * (3.0 - 2.0 * t)
                return left[1] + (right[1] - left[1]) * t
        return points[-1][1]

    def draw(self) -> None:
        if self.draw_pending is None:
            self.draw_pending = self.after_idle(self._draw_now)

    def _draw_now(self) -> None:
        self.draw_pending = None
        self.delete("all")
        width, height = max(80, self.winfo_width()), max(60, self.winfo_height())
        left, right = self.margin_x, width - self.margin_x
        top, bottom = self.margin_top, height - self.margin_bottom
        for index in range(5):
            x = left + (right - left) * index / 4
            y = top + (bottom - top) * index / 4
            self.create_line(x, top, x, bottom, fill="#142131", width=1)
            self.create_line(left, y, right, y, fill="#142131", width=1)
        points = self.points()
        for index, point in enumerate(points):
            x, _ = self.canvas_point(point)
            self.create_line(x, top, x, bottom, fill="#a53b73" if index in (1, 3) else "#6342a0",
                             width=2, dash=(4, 4))
        samples = []
        for index in range(181):
            x = index / 180.0
            samples.extend(self.canvas_point((x, self.curve_value(points, x))))
        self.create_line(*samples, fill="#2d1600", width=6, smooth=True)
        self.create_line(*samples, fill="#ff9500", width=3, smooth=True)
        for index, point in enumerate(points):
            x, y = self.canvas_point(point)
            self.create_oval(x - 6, y - 6, x + 6, y + 6, fill="#ff9500",
                             outline="#ffd18a", width=1, tags=f"point{index}")
            self.create_text(x, bottom + 11, text=f"{point[0]:.2f}", fill="#7187a4",
                             font=("Consolas", 7))
        self.create_text(left + 2, top + 2, anchor="nw", text=f"{points[0][1]:.2f}",
                         fill="#8fa8c5", font=("Consolas", 8))
        self.create_text(right - 2, top + 2, anchor="ne", text=f"{points[-1][1]:.2f}",
                         fill="#8fa8c5", font=("Consolas", 8))


class RenderWindow:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("RIOptiX")
        self.root.geometry("1120x850")
        self.root.minsize(900, 700)
        self.root.configure(bg="#080b12")
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Escape>", lambda _event: (self.fullscreen_preview_var.set(False), self.apply_preview_fullscreen()))
        try:
            saved_language = LANGUAGE_CONFIG.read_text(encoding="utf-8-sig").strip().lower()
        except OSError:
            saved_language = "zh"
        self.language_var = tk.StringVar(value="English" if saved_language == "en" else "中文")
        self.process: subprocess.Popen[str] | None = None
        self.mode, self.generation = "idle", 0
        self.events: queue.Queue[tuple[int, str]] = queue.Queue()
        self.csv_path: Path | None = None
        self.data_path: Path | None = None
        self.output_path: Path | None = None
        self.startup_cancelled = False
        self.scene_mode_var = tk.StringVar(value="暗物质宇宙网")
        self.galaxy_preset_var = tk.StringVar(value=BELTOFORION_PRESETS[0].name)
        self.galaxy_radius_var = tk.DoubleVar(value=13000.0)
        self.galaxy_core_var = tk.DoubleVar(value=4000.0)
        self.galaxy_angular_offset_var = tk.DoubleVar(value=.0004)
        self.galaxy_inner_ecc_var = tk.DoubleVar(value=.85)
        self.galaxy_outer_ecc_var = tk.DoubleVar(value=.95)
        self.galaxy_disturbances_var = tk.IntVar(value=2)
        self.galaxy_damping_var = tk.DoubleVar(value=40.0)
        self.galaxy_dark_matter_var = tk.BooleanVar(value=True)
        self.galaxy_temperature_var = tk.DoubleVar(value=4000.0)
        self.galaxy_timestep_var = tk.DoubleVar(value=100000.0)
        self.galaxy_dust_size_var = tk.DoubleVar(value=70.0)
        self.galaxy_thickness_var = tk.DoubleVar(value=300.0)
        self.galaxy_arms_var = tk.IntVar(value=2)
        self.galaxy_pitch_var = tk.DoubleVar(value=14.0)
        self.galaxy_arm_strength_var = tk.DoubleVar(value=.55)
        self.galaxy_sample_multiplier_var = tk.DoubleVar(value=1.0)
        self.galaxy_stars_var = tk.IntVar(value=400_000)
        self.galaxy_gas_var = tk.IntVar(value=80_000)
        self.galaxy_dust_var = tk.IntVar(value=60_000)
        self.galaxy_hii_var = tk.IntVar(value=180)
        self.galaxy_show_stars_var = tk.BooleanVar(value=True)
        self.galaxy_show_gas_var = tk.BooleanVar(value=True)
        self.galaxy_show_dust_var = tk.BooleanVar(value=True)
        self.galaxy_show_filaments_var = tk.BooleanVar(value=True)
        self.galaxy_show_hii_var = tk.BooleanVar(value=True)
        self.galaxy_pattern_var = tk.DoubleVar(value=.002)
        self.galaxy_orbit_speed_var = tk.DoubleVar(value=1.0)
        self.galaxy_animate_var = tk.BooleanVar(value=True)
        self.galaxy_seed_var = tk.IntVar(value=731947)
        self.galaxy_metadata: np.ndarray | None = None
        self.galaxy_orbits: np.ndarray | None = None
        self.galaxy_data_key: tuple[object, ...] | None = None
        self.galaxy_epoch = time.monotonic()
        self.active_scene_mode = "暗物质宇宙网"
        self.scene_visual_states: dict[str, dict[str, object]] = {}
        self.record_mode_var = tk.StringVar(value="自由操作")
        self.cam_x_var = tk.DoubleVar(value=188.36)
        self.cam_y_var = tk.DoubleVar(value=151.50)
        self.cam_z_var = tk.DoubleVar(value=163.26)
        self.tgt_x_var = tk.DoubleVar(value=193.0)
        self.tgt_y_var = tk.DoubleVar(value=152.0)
        self.tgt_z_var = tk.DoubleVar(value=149.0)
        self.cam_fov_var = tk.DoubleVar(value=60.0)
        self.cam_focal_var = tk.DoubleVar(value=31.0)
        self.cam_roll_var = tk.DoubleVar(value=0.0)
        self.halo_x_var = tk.DoubleVar(value=193.0)
        self.halo_y_var = tk.DoubleVar(value=152.0)
        self.halo_z_var = tk.DoubleVar(value=149.0)
        self.path_r0_var = tk.DoubleVar(value=12.5)
        self.path_rmid_var = tk.DoubleVar(value=120.0)
        self.path_rgod_var = tk.DoubleVar(value=420.0)
        self.path_turns_var = tk.DoubleVar(value=1.5)
        self.path_phase_var = tk.DoubleVar(value=40.0)
        self.mode_var = tk.StringVar(value="连续结构")
        self.web_parity_var = tk.BooleanVar(value=True)
        self.struct_var = tk.DoubleVar(value=2.5)
        self.glow_sharpness_var = tk.DoubleVar(value=5.0)
        self.far_glow_var = tk.DoubleVar(value=0.35)
        self.point_var = tk.DoubleVar(value=1.0)
        # Match the ZIP page's default 12.5% display sample.  The adaptive path
        # cache still preserves more source detail near the camera/filaments,
        # while this second stage keeps video VRAM and frame time bounded.
        self.sample_var = tk.DoubleVar(value=0.125)
        self.dark_var = tk.DoubleVar(value=800.0)
        self.floor_var = tk.DoubleVar(value=0.40)
        self.opacity_var = tk.DoubleVar(value=0.05)
        self.view_var = tk.DoubleVar(value=500.0)
        self.iso_var = tk.DoubleVar(value=80.0)
        self.delta_var = tk.DoubleVar(value=-0.2)
        self.color_low_var = tk.DoubleVar(value=15.0)
        self.color_high_var = tk.DoubleVar(value=99.99)
        self.alpha_x1_var = tk.DoubleVar(value=0.30)
        self.alpha_y0_var = tk.DoubleVar(value=0.04)
        self.alpha_y1_var = tk.DoubleVar(value=0.90)
        self.alpha_x2_var = tk.DoubleVar(value=0.65)
        self.alpha_y2_var = tk.DoubleVar(value=0.90)
        self.alpha_y3_var = tk.DoubleVar(value=0.41)
        self.bloom_strength_var = tk.DoubleVar(value=0.20)
        self.bloom_radius_var = tk.DoubleVar(value=0.40)
        self.bloom_threshold_var = tk.DoubleVar(value=0.49)
        self.highlight_compression_var = tk.DoubleVar(value=1.25)
        self.sharpen_var = tk.DoubleVar(value=0.40)
        self.sharpen_radius_var = tk.DoubleVar(value=2.0)
        self.box_wireframe_var = tk.BooleanVar(value=False)
        self.halo_marker_var = tk.BooleanVar(value=False)
        self.tile_x_var = tk.IntVar(value=3)
        self.tile_y_var = tk.IntVar(value=3)
        self.tile_z_var = tk.IntVar(value=3)
        self.frame_var = tk.IntVar(value=7200)
        self.backend_var = tk.StringVar(value=DEFAULT_BACKEND)
        self.dynamic_range_var = tk.StringVar(value="Windows 兼容 · H.264")
        self.resolution_var = tk.StringVar(value="3840x2160")
        self.fps_var = tk.IntVar(value=120)
        self.duration_var = tk.StringVar(value="120")
        self.auto_preview_var = tk.BooleanVar(value=True)
        self.export_frames_var = tk.BooleanVar(value=False)
        self.export_dir_var = tk.StringVar(value=str(Path.home() / "Pictures" / "InfiniteVoyageFrames"))
        self.colormap: list[tuple[float, str]] = [
            (0.00, "#00030a"), (0.12, "#031126"), (0.28, "#06274b"), (0.45, "#0b4773"),
            (0.62, "#176d9e"), (0.79, "#56a8d6"), (0.93, "#b9e4fb"), (1.00, "#ffffff"),
        ]
        # Dynamic visual columns may vary along the camera path.  Their first
        # CSV values seed the panel, but untouched controls must not flatten
        # the full keyframed curve.  A changed GUI control still wins.
        self.loaded_dynamic_values: dict[str, float] = {}
        self.dynamic_visual_overrides: set[str] = set()
        self.camera_override = False
        self.drag_mode: str | None = None
        self.drag_origin = (0, 0)
        self.drag_camera = self.drag_target = (0.0, 0.0, 0.0)
        self.timeline_playing = False
        self.timeline_timer: str | None = None
        self.free_keyframes: list[dict[str, float]] = []
        self._lens_sync = False
        self.preview_timer: str | None = None
        self.photo: tk.PhotoImage | None = None
        self.preview_source: Image.Image | None = None
        self.preview_resize_timer: str | None = None
        self.preview_mtime = 0
        self.preview_kind = "realtime"
        self.realtime_points: np.ndarray | None = None
        self.realtime_density: np.ndarray | None = None
        self.realtime_density_mean = 1.0
        self.realtime_log_reference: np.ndarray | None = None
        self.realtime_source_count = 0
        self.realtime_source: Path | None = None
        self.camera_lod_key: tuple[str, int, int] | None = None
        self.camera_lod_points = np.empty((0, 3), dtype=np.float32)
        self.camera_lod_focuses = np.empty((0, 3), dtype=np.float32)
        self.realtime_loading = False
        self.realtime_generation = 0
        self.realtime_last_presented_token = 0
        self.realtime_worker_active = False
        self.realtime_pending = False
        self.realtime_results: queue.Queue[tuple[int, Image.Image, float, bool]] = queue.Queue(maxsize=2)
        self.realtime_timer: str | None = None
        self.realtime_settle_timer: str | None = None
        self.realtime_last_launch = 0.0
        self.realtime_last_present = 0.0
        self.realtime_frame_ms = 24.0
        self.realtime_present_ms = 4.0
        self.realtime_display_fps = 0.0
        self.realtime_interactive_fps = 0.0
        # Interaction and settled preview intentionally share one complete
        # render profile.  The pending-frame scheduler coalesces camera events
        # without changing resolution, particle count or post processing.
        self.realtime_quality = 1.0
        self.realtime_interacting_until = 0.0
        self.gpu_preview: GpuRealtimePreview | None = None
        self.gpu_preview_failed = False
        self.gpu_preview_timer: str | None = None
        self.gpu_preview_data_key: tuple[int, int, int] | None = None
        self.gpu_preview_last_present = 0.0
        self.gpu_preview_fps = 0.0
        self.gpu_preview_started = 0.0
        self.gpu_preview_frame_count = 0
        self.gpu_preview_deadline = 0.0
        self.gpu_surface_visible = False
        self.preview_hud_last_update = 0.0
        self.preview_hud_text = ""
        self.gamepad_enabled_var = tk.BooleanVar(value=True)
        self.fullscreen_preview_var = tk.BooleanVar(value=False)
        self.gamepad_look_sensitivity_var = tk.DoubleVar(value=1.0)
        self.gamepad_move_sensitivity_var = tk.DoubleVar(value=1.0)
        self.gamepad_left_deadzone_var = tk.DoubleVar(value=.21)
        self.gamepad_right_deadzone_var = tk.DoubleVar(value=.21)
        self.gamepad_trigger_deadzone_var = tk.DoubleVar(value=.05)
        self.gamepad_response_curve_var = tk.DoubleVar(value=1.45)
        self.gamepad_look_acceleration_var = tk.DoubleVar(value=.25)
        self.gamepad_move_acceleration_var = tk.DoubleVar(value=.20)
        self.gamepad_look_boost_var = tk.DoubleVar(value=2.0)
        self.gamepad_move_boost_var = tk.DoubleVar(value=2.0)
        self.gamepad_invert_x_var = tk.BooleanVar(value=False)
        self.gamepad_invert_y_var = tk.BooleanVar(value=False)
        self.gamepad_swap_sticks_var = tk.BooleanVar(value=False)
        self.gamepad_vibration_var = tk.BooleanVar(value=True)
        self.gamepad_vibration_strength_var = tk.DoubleVar(value=.35)
        self.fullscreen_resolution_var = tk.StringVar(value="桌面原生")
        self.preview_refresh_rate_var = tk.IntVar(value=120)
        self.binding_vars = {
            "snapshot": tk.StringVar(value="A"), "record": tk.StringVar(value="Y"),
            "save": tk.StringVar(value="X"), "recall": tk.StringVar(value="B"),
            "hud": tk.StringVar(value="菜单"), "fullscreen": tk.StringVar(value="视图"),
            "roll_left": tk.StringVar(value="LB"), "roll_right": tk.StringVar(value="RB"),
        }
        self.gamepad_dll = None
        self.gamepad_connected = False
        self.gamepad_buttons = 0
        self.gamepad_last_poll = time.monotonic()
        self.gamepad_b_pressed_at = 0.0
        self.gamepad_b_menu_opened = False
        self.saved_positions: list[dict[str, object]] = []
        self.saved_recall_index = -1
        self.gamepad_hud_open = False
        self.gamepad_hud_editing = False
        self.gamepad_hud_index = 0
        self.gamepad_dpad_repeat_mask = 0
        self.gamepad_dpad_repeat_started = 0.0
        self.gamepad_dpad_repeat_last = 0.0
        self.keyboard_pressed: set[str] = set()
        self.keyboard_last_poll = time.monotonic()
        self.position_menu_open = False
        self.position_menu_index = 0
        self.path_recording = False
        self.path_record_started = 0.0
        self.path_record_last_sample = -1.0
        self.recorded_path: list[dict[str, object]] = []
        self.controller_save_timer: str | None = None
        self.gamepad_vibration_timer: str | None = None
        self.render_completed = self.render_total = self.render_chunk_size = 0
        self.csv_frame_start, self.csv_frame_end = 0.0, 14400.0
        self.csv_duration_seconds = 120.0
        self.render_source_start, self.render_source_end = 0.0, 14400.0
        self.render_stage = "idle"
        self.render_started = self.chunk_started = 0.0
        self.seconds_per_frame = 0.0
        self.paused = self.closing = False
        self.active_job: Path | None = None
        self.load_controller_config()
        self._build()
        self.install_controller_config_traces()
        self.cam_fov_var.trace_add("write", self.sync_focal_from_fov)
        if not self.show_session_picker(startup=True):
            self.startup_cancelled = True
            self.root.destroy()
            return
        if self.is_galaxy_mode():
            self.on_scene_mode_changed()
        elif self.csv_path:
            self.load_frame_range()
            self.load_panel_from_csv()
            self.read_current_camera(schedule=False)
        self.start_btn.configure(state="normal" if self.can_start_render() else "disabled")
        self.play_btn.configure(state="normal" if self.output_path and self.output_path.exists() else "disabled")
        self.initialize_gamepad()
        if self.fullscreen_preview_var.get():
            self.root.after(0, self.apply_preview_fullscreen)
        self.request_realtime_preview(immediate=True)
        self.root.after(100, self.poll)
        self.root.after(16, self.poll_gamepad)
        self.root.after(16, self.poll_keyboard_camera)

    def controller_variables(self) -> dict[str, tk.Variable]:
        values: dict[str, tk.Variable] = {
            "enabled": self.gamepad_enabled_var, "fullscreen": self.fullscreen_preview_var,
            "look_sensitivity": self.gamepad_look_sensitivity_var,
            "move_sensitivity": self.gamepad_move_sensitivity_var,
            "left_deadzone": self.gamepad_left_deadzone_var,
            "right_deadzone": self.gamepad_right_deadzone_var,
            "trigger_deadzone": self.gamepad_trigger_deadzone_var,
            "response_curve": self.gamepad_response_curve_var,
            "look_acceleration": self.gamepad_look_acceleration_var,
            "move_acceleration": self.gamepad_move_acceleration_var,
            "look_stick_boost": self.gamepad_look_boost_var,
            "move_stick_boost": self.gamepad_move_boost_var,
            "invert_x": self.gamepad_invert_x_var, "invert_y": self.gamepad_invert_y_var,
            "swap_sticks": self.gamepad_swap_sticks_var, "vibration": self.gamepad_vibration_var,
            "vibration_strength": self.gamepad_vibration_strength_var,
            "fullscreen_resolution": self.fullscreen_resolution_var,
            "preview_refresh_rate": self.preview_refresh_rate_var,
        }
        values.update({f"binding_{name}": variable for name, variable in self.binding_vars.items()})
        return values

    def load_controller_config(self) -> None:
        try:
            values = json.loads(CONTROLLER_CONFIG.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, TypeError):
            return
        if not isinstance(values, dict):
            return
        for key, variable in self.controller_variables().items():
            if key in values:
                try:
                    variable.set(values[key])
                except tk.TclError:
                    pass
        # A duplicate roll binding is mathematically ambiguous: pressing that
        # one bit would request left and right at the same time.  Older builds
        # could persist this state through the binding comboboxes.  Recover to
        # the documented Xbox shoulder layout instead of silently cancelling.
        if self.binding_vars["roll_left"].get() == self.binding_vars["roll_right"].get():
            self.binding_vars["roll_left"].set("LB")
            self.binding_vars["roll_right"].set("RB")

    def install_controller_config_traces(self) -> None:
        for variable in self.controller_variables().values():
            variable.trace_add("write", lambda *_args: self.schedule_controller_config_save())

    def schedule_controller_config_save(self) -> None:
        if self.closing:
            return
        if self.controller_save_timer:
            self.root.after_cancel(self.controller_save_timer)
        self.controller_save_timer = self.root.after(300, self.save_controller_config)

    def save_controller_config(self) -> None:
        self.controller_save_timer = None
        WORK.mkdir(parents=True, exist_ok=True)
        values = {key: variable.get() for key, variable in self.controller_variables().items()}
        building = CONTROLLER_CONFIG.with_suffix(".json.building")
        try:
            building.write_text(json.dumps(values, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(building, CONTROLLER_CONFIG)
        except OSError:
            pass

    def canonical_option(self, value: str) -> str:
        return EN_ZH.get(value, value)

    def localized_option(self, value: str) -> str:
        canonical = self.canonical_option(value)
        return OPTION_EN.get(canonical, canonical) if self.language_var.get() == "English" else canonical

    def translate_text(self, value: str) -> str:
        canonical = EN_ZH.get(value, value)
        if self.language_var.get() == "English":
            if canonical.endswith(" 帧") and canonical[:-2].replace(",", "").isdigit():
                return canonical[:-2] + " frames"
            if canonical.endswith(" 个") and canonical[:-2].isdigit():
                return canonical[:-2] + " keyframes"
            return ZH_EN.get(canonical, canonical)
        return canonical

    def apply_language(self, _event=None, persist: bool = True) -> None:
        def visit(widget: tk.Widget) -> None:
            try:
                current = str(widget.cget("text"))
                if current:
                    widget.configure(text=self.translate_text(current))
                if isinstance(widget, tk.Label) and int(widget.cget("width") or 0) == (11 if self.language_var.get() == "English" else 16):
                    widget.configure(width=16 if self.language_var.get() == "English" else 11)
            except (tk.TclError, TypeError):
                pass
            for child in widget.winfo_children():
                visit(child)
        visit(self.root)
        self.mode_box.configure(values=tuple(self.localized_option(value) for value in ("连续结构", "离散粒子")))
        self.workflow_box.configure(values=tuple(self.localized_option(value) for value in ("关键帧文件", "预设路径", "自由操作")))
        self.range_box.configure(values=(self.localized_option("Windows 兼容 · H.264"), "HDR10 · HEVC Main10"))
        self.scene_mode_box.configure(values=tuple(self.localized_option(value) for value in
                                                   ("暗物质宇宙网", "程序化星系")))
        self.fullscreen_resolution_box.configure(
            values=(self.localized_option("桌面原生"), "1280x720", "1920x1080", "2560x1440", "3840x2160"))
        self.mode_var.set(self.localized_option(self.mode_var.get()))
        self.record_mode_var.set(self.localized_option(self.record_mode_var.get()))
        self.dynamic_range_var.set(self.localized_option(self.dynamic_range_var.get()))
        self.fullscreen_resolution_var.set(self.localized_option(self.fullscreen_resolution_var.get()))
        self.scene_mode_var.set(self.localized_option(self.scene_mode_var.get()))
        try:
            self.preview.itemconfigure("placeholder", text=self.translate_text("拖动时间轴或调整参数生成预览"))
        except tk.TclError:
            pass
        if persist:
            WORK.mkdir(parents=True, exist_ok=True)
            LANGUAGE_CONFIG.write_text("en" if self.language_var.get() == "English" else "zh", encoding="utf-8")

    def _build(self) -> None:
        self.root.geometry("1600x920"); self.root.minsize(1180, 720)
        bg, stage_bg, panel_bg, card, line = "#05080d", "#010307", "#09101a", "#0d1622", "#1a2a3d"
        orange, cyan, text_fg, dim = "#ff9500", "#55d7ff", "#dce9f7", "#7187a4"
        self.root.configure(bg=bg)
        # ttk styles do not reach the native pop-down Listbox on Windows.
        self.root.option_add("*TCombobox*Listbox.background", "#02050a")
        self.root.option_add("*TCombobox*Listbox.foreground", text_fg)
        self.root.option_add("*TCombobox*Listbox.selectBackground", orange)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#02050a")
        style = ttk.Style(self.root); style.theme_use("clam")
        style.configure("TButton", background="#101b29", foreground=text_fg, bordercolor="#263951", padding=6, relief="flat")
        style.map("TButton", foreground=[("active", cyan)], bordercolor=[("active", cyan)], background=[("active", "#142337")])
        style.configure("Accent.TButton", background="#3a1d12", foreground="#ffd3a1", bordercolor="#a75c1b", padding=8)
        style.map("Accent.TButton", background=[("active", "#583018")], bordercolor=[("active", orange)])
        style.configure("Render.Horizontal.TProgressbar", troughcolor="#121a26", background=orange,
                        bordercolor="#2d4057", lightcolor="#ffb13b", darkcolor="#c66d00", thickness=14)
        style.configure("TCombobox", fieldbackground="#02050a", background="#02050a", foreground=text_fg,
                        selectbackground="#02050a", selectforeground=text_fg, arrowcolor=orange,
                        bordercolor="#20344a", lightcolor="#20344a", darkcolor="#20344a")
        style.map("TCombobox",
                  fieldbackground=[("readonly", "#02050a"), ("disabled", "#02050a")],
                  background=[("readonly", "#02050a"), ("disabled", "#02050a")],
                  foreground=[("readonly", text_fg), ("disabled", "#7187a4")],
                  selectbackground=[("readonly", "#02050a"), ("disabled", "#02050a")],
                  selectforeground=[("readonly", text_fg), ("disabled", "#7187a4")])
        style.configure("TCheckbutton", background=card, foreground=text_fg,
                        focuscolor=card, borderwidth=0, padding=2)
        style.map("TCheckbutton", background=[("active", card), ("disabled", card)],
                  foreground=[("active", cyan), ("disabled", dim)])
        style.configure("TEntry", fieldbackground="#07101a", foreground=text_fg, bordercolor="#20344a", insertcolor=cyan)

        self.csv_var = tk.StringVar(value=""); self.data_var = tk.StringVar(value="")
        self.output_var = tk.StringVar(value=str(DEFAULT_OUTPUT))
        app = tk.Frame(self.root, bg=bg); app.pack(fill="both", expand=True)
        self.app_shell = app
        left = tk.Frame(app, bg=stage_bg, highlightbackground=line, highlightthickness=1); left.pack(side="left", fill="both", expand=True)
        self.left_shell = left
        side_shell = tk.Frame(app, bg=panel_bg, width=455, highlightbackground=line, highlightthickness=1)
        self.side_shell = side_shell
        side_shell.pack(side="right", fill="y"); side_shell.pack_propagate(False)
        side_canvas = tk.Canvas(side_shell, bg=panel_bg, bd=0, highlightthickness=0)
        side_scroll = ttk.Scrollbar(side_shell, orient="vertical", command=side_canvas.yview)
        side_canvas.configure(yscrollcommand=side_scroll.set)
        side_scroll.pack(side="right", fill="y"); side_canvas.pack(side="left", fill="both", expand=True)
        side = tk.Frame(side_canvas, bg=panel_bg)
        side_window = side_canvas.create_window((0, 0), window=side, anchor="nw")
        side.bind("<Configure>", lambda _event: side_canvas.configure(scrollregion=side_canvas.bbox("all")))
        side_canvas.bind("<Configure>", lambda event: side_canvas.itemconfigure(side_window, width=event.width))
        side_canvas.bind("<Enter>", lambda _event: side_canvas.bind_all(
            "<MouseWheel>", lambda event: side_canvas.yview_scroll(int(-event.delta / 120), "units")))
        side_canvas.bind("<Leave>", lambda _event: side_canvas.unbind_all("<MouseWheel>"))

        viewport = tk.Frame(left, bg=stage_bg)
        self.viewport = viewport
        viewport.pack(fill="both", expand=True)
        self.preview = tk.Canvas(viewport, bg=stage_bg, bd=0, highlightthickness=0)
        self.preview.pack(fill="both", expand=True)
        self.gpu_surface = tk.Frame(viewport, bg=stage_bg, takefocus=True)

        def bind_preview_input(widget) -> None:
            widget.bind("<Configure>", self.schedule_preview_resize)
            widget.bind("<ButtonPress-1>", lambda event: self.begin_camera_drag(event, "orbit"))
            widget.bind("<B1-Motion>", self.drag_camera_view)
            widget.bind("<ButtonRelease-1>", self.end_camera_drag)
            widget.bind("<ButtonPress-3>", lambda event: self.begin_camera_drag(event, "pan"))
            widget.bind("<B3-Motion>", self.drag_camera_view)
            widget.bind("<ButtonRelease-3>", self.end_camera_drag)
            widget.bind("<ButtonPress-2>", self.begin_blender_drag)
            widget.bind("<B2-Motion>", self.drag_camera_view)
            widget.bind("<ButtonRelease-2>", self.end_camera_drag)
            widget.bind("<MouseWheel>", self.zoom_camera)
            widget.bind("<Button-4>", lambda event: self.zoom_camera(event, 120))
            widget.bind("<Button-5>", lambda event: self.zoom_camera(event, -120))
            widget.bind("<Button-1>", lambda _event, target=widget: target.focus_set(), add="+")
            widget.bind("<KeyPress>", self.camera_keypress)
            widget.bind("<KeyRelease>", self.camera_keyrelease)
            widget.bind("<FocusOut>", lambda _event: self.keyboard_pressed.clear())

        bind_preview_input(self.preview)
        bind_preview_input(self.gpu_surface)
        self.preview.create_text(20, 20, anchor="nw", text="拖动时间轴或调整参数生成预览",
                                 fill=dim, font=("Microsoft YaHei UI", 11), tags="placeholder")
        hud = tk.Label(viewport, text=f"{self.backend_var.get().upper()} · GPU REALTIME · -- FPS",
                       fg="#55d7ff", bg="#07101a", font=("Consolas", 9, "bold"),
                       padx=10, pady=5, highlightbackground="#1a334a", highlightthickness=1)
        self.preview_hud = hud
        hud.place(x=12, y=12)
        self.state = tk.Label(viewport, text="", fg=orange, bg="#07101a",
                              font=("FangSong", 11, "bold"), padx=13, pady=6,
                              highlightbackground="#1a334a", highlightthickness=1)
        # A native WGL child window is always above the Tk canvas.  Keep the
        # controller menus in a sibling widget so the full gamepad workflow is
        # still visible while the realtime image is rendered by the GPU.
        self.gpu_controller_overlay = tk.Frame(
            viewport, bg="#07101a", highlightbackground="#2d526f", highlightthickness=2,
        )
        controller_head = tk.Frame(self.gpu_controller_overlay, bg="#0b1725", padx=14, pady=8)
        controller_head.pack(fill="x")
        self.gpu_controller_title = tk.Label(
            controller_head, text="", anchor="w", fg="#ffad33", bg="#0b1725",
            font=("Consolas", 12, "bold"),
        )
        self.gpu_controller_title.pack(fill="x")
        self.gpu_controller_mode = tk.Label(
            controller_head, text="", anchor="w", fg="#55d7ff", bg="#0b1725",
            font=("Consolas", 8, "bold"),
        )
        self.gpu_controller_mode.pack(fill="x", pady=(2, 0))
        self.gpu_controller_accent = tk.Frame(self.gpu_controller_overlay, bg="#ff9500", height=2)
        self.gpu_controller_accent.pack(fill="x")
        self.gpu_controller_rows = tk.Frame(self.gpu_controller_overlay, bg="#07101a", padx=9, pady=7)
        self.gpu_controller_rows.pack(fill="both", expand=True)
        self.gpu_controller_row_widgets: list[tuple[tk.Frame, tk.Frame, tk.Label, tk.Label]] = []
        self.gpu_controller_row_signature: tuple[str, ...] = ()
        self.gpu_controller_panel_mode: str | None = None
        self.gpu_controller_footer = tk.Label(
            self.gpu_controller_overlay, text="", anchor="w", fg="#7187a4", bg="#09131f",
            font=("Microsoft YaHei UI", 8), padx=13, pady=7,
        )
        self.gpu_controller_footer.pack(fill="x")

        timeline = tk.Frame(left, bg=panel_bg, highlightbackground="#24364c", highlightthickness=1); timeline.pack(fill="x")
        self.timeline_panel = timeline
        self.preview_btn = ttk.Button(timeline, text="渲染预览", command=self.start_preview); self.preview_btn.pack(side="left", padx=(10, 6), pady=8)
        self.path_play_btn = tk.Button(timeline, text="▶", command=self.toggle_timeline_playback, bg="#141b25", fg=text_fg, bd=0, padx=10)
        self.path_play_btn.pack(side="left")
        tk.Button(timeline, text="⏮", command=self.reset_timeline, bg="#141b25", fg=text_fg, bd=0, padx=10).pack(side="left")
        self.timeline_slider = OrangeSlider(timeline, self.frame_var, 0, 14400, 10,
                                            self.on_timeline_changed, 700)
        self.timeline_slider.pack(side="left", fill="x", expand=True, padx=8)
        tk.Label(timeline, textvariable=self.frame_var, fg="#8fa8d8", bg=panel_bg, width=7, font=("Consolas", 10)).pack(side="left", padx=8)
        progress_panel = tk.Frame(left, bg="#08111c", highlightbackground="#2a4058", highlightthickness=1)
        self.progress_panel = progress_panel
        progress_panel.pack(fill="x")
        progress_head = tk.Frame(progress_panel, bg="#08111c"); progress_head.pack(fill="x", padx=12, pady=(7, 3))
        tk.Label(progress_head, text="RENDER PROGRESS", fg="#ffb13b", bg="#08111c",
                 font=("Consolas", 8, "bold")).pack(side="left")
        self.metrics = tk.Label(progress_head, text="等待渲染", fg="#8fa8c5", bg="#08111c",
                                font=("Consolas", 9)); self.metrics.pack(side="right")
        self.progress = ttk.Progressbar(progress_panel, style="Render.Horizontal.TProgressbar",
                                        maximum=100, mode="determinate")
        self.progress.pack(fill="x", padx=12, pady=(0, 8), ipady=3)

        bottom = tk.Frame(left, bg=panel_bg, highlightbackground=line, highlightthickness=1); bottom.pack(fill="x")
        self.bottom_panel = bottom
        self.start_btn = ttk.Button(bottom, text="● 开始渲染", style="Accent.TButton", command=self.start_render); self.start_btn.pack(side="left", padx=10, pady=8)
        self.pause_btn = ttk.Button(bottom, text="暂停", command=self.toggle_pause, state="disabled"); self.pause_btn.pack(side="left", padx=4)
        self.stop_btn = ttk.Button(bottom, text="停止", command=self.stop, state="disabled"); self.stop_btn.pack(side="left", padx=4)
        self.play_btn = ttk.Button(bottom, text="▶ 播放成片", command=self.play_output, state="disabled")
        self.play_btn.pack(side="left", padx=4)
        tk.Label(bottom, text="关闭窗口将停止当前任务", fg=dim, bg=panel_bg,
                 font=("Microsoft YaHei UI", 9)).pack(side="right", padx=12)

        def section(title: str, expanded: bool = True) -> tk.Frame:
            box = tk.Frame(side, bg=card, highlightbackground=line, highlightthickness=1)
            box.pack(fill="x", padx=10, pady=(9, 0))
            head = tk.Frame(box, bg=card); head.pack(fill="x", padx=7, pady=(3, 2))
            arrow = tk.Label(head, text="▾" if expanded else "▸", fg="#607894", bg=card,
                             font=("Consolas", 9), width=2)
            arrow.pack(side="right")
            title_label = tk.Label(head, text=title, fg=orange, bg=card, anchor="w",
                                   font=("Microsoft YaHei UI", 10, "bold"))
            title_label.pack(side="left", fill="x", expand=True, padx=3, pady=3)
            body = tk.Frame(box, bg=card)
            if expanded:
                body.pack(fill="x", padx=9, pady=(0, 7))
            def toggle(_event=None, panel=body, marker=arrow) -> None:
                if panel.winfo_manager():
                    panel.pack_forget(); marker.configure(text="▸")
                else:
                    panel.pack(fill="x", padx=9, pady=(0, 7)); marker.configure(text="▾")
            for widget in (head, arrow, title_label):
                widget.bind("<Button-1>", toggle)
                widget.configure(cursor="hand2")
            return body
        def slider(parent: tk.Frame, label: str, variable: tk.Variable, low: float, high: float,
                   resolution: float, command=None, dynamic_key: str | None = None) -> tk.Frame:
            row = tk.Frame(parent, bg=card); row.pack(fill="x", pady=1)
            tk.Label(row, text=label, width=11, anchor="w", fg="#8192b0", bg=card).pack(side="left")
            def commit() -> None:
                if dynamic_key:
                    self.dynamic_visual_overrides.add(dynamic_key)
                (command or self.schedule_preview)()
            OrangeSlider(row, variable, low, high, resolution, commit, 205).pack(side="left", fill="x", expand=True)
            value = tk.Label(row, width=7, anchor="e", fg="#91a9d4", bg=card, font=("Consolas", 9))
            value.pack(side="right")
            def refresh(*_args, widget=value, var=variable, step=resolution) -> None:
                number = float(var.get())
                step_text = f"{step:.8f}".rstrip("0")
                precision = min(6, len(step_text.partition(".")[2])) if "." in step_text else 0
                widget.configure(text=(f"{number:.{precision}f}".rstrip("0").rstrip(".")
                                       if precision else f"{number:g}"))
            variable.trace_add("write", refresh); refresh()
            return row

        brand = tk.Frame(side, bg=panel_bg); brand.pack(fill="x", padx=13, pady=(13, 2))
        tk.Label(brand, text="RIOptiX", fg=text_fg, bg=panel_bg, font=("Segoe UI", 17, "bold")).pack(side="left")
        self.brand_mode_label = tk.Label(brand, text="INFINITE VOYAGE", fg=cyan, bg=panel_bg,
                                         font=("Consolas", 8))
        self.brand_mode_label.pack(side="left", padx=9, pady=(7, 0))
        language_box = ttk.Combobox(brand, textvariable=self.language_var, values=("中文", "English"),
                                    state="readonly", width=9)
        language_box.pack(side="right", pady=(1, 0)); language_box.bind("<<ComboboxSelected>>", self.apply_language)

        scene_panel = section("场景  /  SCENE", True)
        scene_row = tk.Frame(scene_panel, bg=card); scene_row.pack(fill="x", pady=2)
        tk.Label(scene_row, text="场景", width=11, anchor="w", fg="#8192b0", bg=card).pack(side="left")
        self.scene_mode_box = ttk.Combobox(
            scene_row, textvariable=self.scene_mode_var,
            values=("暗物质宇宙网", "程序化星系"), state="readonly", width=22,
        )
        self.scene_mode_box.pack(side="left", fill="x", expand=True)
        self.scene_mode_box.bind("<<ComboboxSelected>>", self.on_scene_mode_changed)

        galaxy_panel = section("星系参数  /  GALAXY", True)
        tk.Label(galaxy_panel, text="Beltoforion 密度波 · 真实尺度(pc) · RIOptiX 3D 辉光",
                 fg="#58718e", bg=card, anchor="w", font=("Microsoft YaHei UI", 8)).pack(
                     fill="x", pady=(0, 4))
        preset_row = tk.Frame(galaxy_panel, bg=card); preset_row.pack(fill="x", pady=2)
        tk.Label(preset_row, text="网站预设", width=11, anchor="w", fg="#8192b0", bg=card).pack(side="left")
        preset_box = ttk.Combobox(preset_row, textvariable=self.galaxy_preset_var,
                                  values=tuple(item.name for item in BELTOFORION_PRESETS),
                                  state="readonly", width=18)
        preset_box.pack(side="left", fill="x", expand=True)
        preset_box.bind("<<ComboboxSelected>>", self.apply_galaxy_preset)
        slider(galaxy_panel, "星系半径", self.galaxy_radius_var, 5000, 30000, 100,
               self.regenerate_galaxy)
        slider(galaxy_panel, "核球半径", self.galaxy_core_var, 500, 15000, 100,
               self.regenerate_galaxy)
        slider(galaxy_panel, "角偏移", self.galaxy_angular_offset_var, .0001, .0012, .00002,
               self.regenerate_galaxy)
        slider(galaxy_panel, "内偏心率", self.galaxy_inner_ecc_var, .4, 1.5, .01,
               self.regenerate_galaxy)
        slider(galaxy_panel, "外偏心率", self.galaxy_outer_ecc_var, .4, 1.5, .01,
               self.regenerate_galaxy)
        slider(galaxy_panel, "椭圆扰动数", self.galaxy_disturbances_var, 0, 6, 1,
               self.regenerate_galaxy)
        slider(galaxy_panel, "扰动衰减", self.galaxy_damping_var, 0, 120, 1,
               self.regenerate_galaxy)
        slider(galaxy_panel, "基础温度", self.galaxy_temperature_var, 1000, 10000, 100,
               self.regenerate_galaxy)
        slider(galaxy_panel, "时间步长", self.galaxy_timestep_var, 1000, 500000, 1000,
               self.regenerate_galaxy)
        slider(galaxy_panel, "尘埃尺寸", self.galaxy_dust_size_var, 20, 140, 1,
               self.regenerate_galaxy)
        slider(galaxy_panel, "盘面厚度", self.galaxy_thickness_var, 20, 1200, 10,
               self.regenerate_galaxy)
        slider(galaxy_panel, "旋臂数量", self.galaxy_arms_var, 1, 6, 1,
               self.regenerate_galaxy)
        slider(galaxy_panel, "旋臂倾角", self.galaxy_pitch_var, 5, 35, .5,
               self.regenerate_galaxy)
        slider(galaxy_panel, "旋臂强度", self.galaxy_arm_strength_var, 0, 1, .01,
               self.regenerate_galaxy)
        slider(galaxy_panel, "恒星数量", self.galaxy_stars_var, 10_000, 1_500_000, 10_000,
               self.regenerate_galaxy)
        slider(galaxy_panel, "介质细节倍率", self.galaxy_sample_multiplier_var, .25, 4, .25,
               self.regenerate_galaxy)
        slider(galaxy_panel, "气体数量", self.galaxy_gas_var, 0, 300_000, 5000,
               self.regenerate_galaxy)
        slider(galaxy_panel, "尘埃数量", self.galaxy_dust_var, 0, 300_000, 5000,
               self.regenerate_galaxy)
        slider(galaxy_panel, "HII 区数量", self.galaxy_hii_var, 0, 10_000, 100,
               self.regenerate_galaxy)
        slider(galaxy_panel, "密度波速度", self.galaxy_pattern_var, -.10, .10, .002,
               self.schedule_preview)
        slider(galaxy_panel, "恒星轨道速度", self.galaxy_orbit_speed_var, 0, 4, .1,
               self.schedule_preview)
        galaxy_flags = tk.Frame(galaxy_panel, bg=card); galaxy_flags.pack(fill="x", pady=(5, 0))
        ttk.Checkbutton(galaxy_flags, text="暗物质", variable=self.galaxy_dark_matter_var,
                        command=self.regenerate_galaxy).pack(side="left")
        ttk.Checkbutton(galaxy_flags, text="动态旋转", variable=self.galaxy_animate_var,
                        command=self.toggle_galaxy_animation).pack(side="left", padx=(8, 0))
        ttk.Button(galaxy_flags, text="重新生成", command=self.regenerate_galaxy).pack(side="left", padx=8)
        self.galaxy_count_label = tk.Label(galaxy_flags, text="", fg="#55d7ff", bg=card,
                                           font=("Consolas", 8))
        self.galaxy_count_label.pack(side="right")
        material_flags = tk.Frame(galaxy_panel, bg=card); material_flags.pack(fill="x", pady=(5, 0))
        for label, variable in (("恒星", self.galaxy_show_stars_var), ("气体", self.galaxy_show_gas_var),
                                ("尘埃", self.galaxy_show_dust_var), ("尘埃纤维", self.galaxy_show_filaments_var),
                                ("HII", self.galaxy_show_hii_var)):
            ttk.Checkbutton(material_flags, text=label, variable=variable,
                            command=self.regenerate_galaxy).pack(side="left", padx=(0, 5))

        camera_panel = section("摄像机  /  CAMERA", True)
        def vector_row(parent: tk.Frame, label: str, variables: tuple[tk.Variable, ...], command) -> None:
            row = tk.Frame(parent, bg=card); row.pack(fill="x", pady=2)
            tk.Label(row, text=label, width=11, anchor="w", fg="#8192b0", bg=card).pack(side="left")
            for variable in variables:
                entry = ttk.Entry(row, textvariable=variable, width=7); entry.pack(side="left", padx=(0, 3))
                entry.bind("<Return>", lambda _event, fn=command: fn())
            ttk.Button(row, text="跳转", width=5, command=command).pack(side="left", padx=(2, 0))
        vector_row(camera_panel, "位置 X/Y/Z", (self.cam_x_var, self.cam_y_var, self.cam_z_var), self.apply_camera_inputs)
        vector_row(camera_panel, "目标 X/Y/Z", (self.tgt_x_var, self.tgt_y_var, self.tgt_z_var), self.apply_camera_inputs)
        slider(camera_panel, "FOV(横)°", self.cam_fov_var, 20, 110, 1, self.apply_camera_inputs)
        slider(camera_panel, "焦段(mm)", self.cam_focal_var, 12, 105, 1, self.apply_focal_input)
        slider(camera_panel, "翻滚°", self.cam_roll_var, -180, 180, 1, self.apply_camera_inputs)
        cam_buttons = tk.Frame(camera_panel, bg=card); cam_buttons.pack(fill="x", pady=(5, 1))
        ttk.Button(cam_buttons, text="读取当前", command=self.read_current_camera).pack(side="left")
        ttk.Button(cam_buttons, text="上帝视角", command=self.camera_god_view).pack(side="left", padx=4)
        ttk.Button(cam_buttons, text="halo 近景", command=self.camera_halo_view).pack(side="left")
        key_buttons = tk.Frame(camera_panel, bg=card); key_buttons.pack(fill="x", pady=(4, 0))
        ttk.Button(key_buttons, text="＋设为关键帧", command=self.capture_camera_keyframe).pack(side="left")
        ttk.Button(key_buttons, text="清空自定义", command=self.clear_camera_keyframes).pack(side="left", padx=4)
        self.camera_keyframe_label = tk.Label(key_buttons, text="0 个", fg="#55d7ff", bg=card, font=("Consolas", 8))
        self.camera_keyframe_label.pack(side="left", padx=5)
        tk.Label(camera_panel, text="W/A/S/D 移动 · Ctrl/Shift 升降 · ↑↓←→ 转视角 · Q/E 翻滚 · Z/C 加速",
                 fg="#58718e", bg=card, anchor="w", font=("Microsoft YaHei UI", 8)).pack(fill="x", pady=(5, 0))

        display = section("显示参数  /  DISPLAY")
        mode_row = tk.Frame(display, bg=card); mode_row.pack(fill="x", pady=2)
        tk.Label(mode_row, text="渲染模式", width=11, anchor="w", fg="#8192b0", bg=card).pack(side="left")
        self.mode_box = ttk.Combobox(mode_row, textvariable=self.mode_var, values=("连续结构", "离散粒子"), state="readonly", width=17)
        self.mode_box.pack(side="left"); self.mode_box.bind("<<ComboboxSelected>>", lambda _e: self.schedule_preview())
        ttk.Checkbutton(mode_row, text="网页一致", variable=self.web_parity_var,
                        command=self.schedule_preview).pack(side="left", padx=(10, 0))
        slider(display, "结构点大小", self.struct_var, 1, 14, .5, dynamic_key="structsize")
        slider(display, "光斑锐度", self.glow_sharpness_var, 1, 10, .1, dynamic_key="glowsharp")
        slider(display, "远景辉光增强", self.far_glow_var, 0, 2.0, .05, dynamic_key="farglow")
        slider(display, "采样率", self.sample_var, .05, 1, .05)
        slider(display, "点大小", self.point_var, .4, 6, .1, dynamic_key="ptsize")
        slider(display, "暗化尺度", self.dark_var, 10, 2500, 10, dynamic_key="dark")
        slider(display, "亮度下限", self.floor_var, 0, 1, .01, dynamic_key="floor")
        slider(display, "不透明度", self.opacity_var, .05, 1, .01, dynamic_key="opacity")
        slider(display, "可视距离", self.view_var, 100, 5000, 50, dynamic_key="viewrange")
        slider(display, "ISO", self.iso_var, 1, 400, 1, dynamic_key="iso")
        slider(display, "δ 透明阈值", self.delta_var, -.95, 2, .05)
        slider(display, "颜色低百分位", self.color_low_var, 0, 40, .5)
        slider(display, "颜色高百分位", self.color_high_var, 60, 100, .01)
        curve_title = tk.Frame(display, bg=card); curve_title.pack(fill="x", pady=(5, 2))
        tk.Label(curve_title, text="alpha 曲线", fg="#8192b0", bg=card).pack(side="left")
        tk.Label(curve_title, text="拖动橙色控制点", fg="#58718e", bg=card,
                 font=("Microsoft YaHei UI", 8)).pack(side="right")
        self.alpha_curve = AlphaCurveEditor(
            display,
            (self.alpha_x1_var, self.alpha_y0_var, self.alpha_y1_var,
             self.alpha_x2_var, self.alpha_y2_var, self.alpha_y3_var),
            self.schedule_preview,
        )
        self.alpha_curve.pack(fill="x", pady=(0, 4))
        slider(display, "辉光强度", self.bloom_strength_var, 0, 1.5, .05, dynamic_key="bloomstrength")
        slider(display, "辉光半径", self.bloom_radius_var, 0, 1, .05, dynamic_key="bloomradius")
        slider(display, "辉光阈值", self.bloom_threshold_var, 0, 1, .01, dynamic_key="bloomthreshold")
        slider(display, "高光压缩", self.highlight_compression_var, .5, 3, .05, dynamic_key="highlightcompression")
        slider(display, "锐化", self.sharpen_var, 0, 1.5, .05, dynamic_key="sharpen")
        slider(display, "锐化半径", self.sharpen_radius_var, 1, 4, 1, dynamic_key="sharpenradius")
        flags = tk.Frame(display, bg=card); flags.pack(fill="x", pady=(4, 0))
        ttk.Checkbutton(flags, text="盒线框", variable=self.box_wireframe_var,
                        command=self.schedule_preview).pack(side="left")
        ttk.Checkbutton(flags, text="halo 标记", variable=self.halo_marker_var,
                        command=self.schedule_preview).pack(side="left", padx=12)

        galaxy_visual = section("星系观测  /  GALAXY VIEW", True)
        tk.Label(galaxy_visual,
                 text="星族物理色 · 稳定密度波 · 可见闭合恒星轨道",
                 fg="#58718e", bg=card, anchor="w", font=("Microsoft YaHei UI", 8)).pack(
                     fill="x", pady=(0, 4))
        slider(galaxy_visual, "恒星点大小", self.point_var, .4, 3.0, .05,
               dynamic_key="ptsize")
        slider(galaxy_visual, "不透明度", self.opacity_var, .05, 1, .01,
               dynamic_key="opacity")
        slider(galaxy_visual, "可视距离", self.view_var, 20, 200, 2,
               dynamic_key="viewrange")
        slider(galaxy_visual, "ISO", self.iso_var, 1, 400, 1, dynamic_key="iso")
        slider(galaxy_visual, "光斑锐度", self.glow_sharpness_var, 1, 10, .1,
               dynamic_key="glowsharp")
        slider(galaxy_visual, "弥散盘辉光", self.far_glow_var, 0, 2.0, .05,
               dynamic_key="farglow")
        slider(galaxy_visual, "辉光强度", self.bloom_strength_var, 0, 1.5, .05,
               dynamic_key="bloomstrength")
        slider(galaxy_visual, "辉光半径", self.bloom_radius_var, 0, 1, .05,
               dynamic_key="bloomradius")
        slider(galaxy_visual, "辉光阈值", self.bloom_threshold_var, 0, 1, .01,
               dynamic_key="bloomthreshold")
        slider(galaxy_visual, "高光压缩", self.highlight_compression_var, .5, 3, .05,
               dynamic_key="highlightcompression")
        slider(galaxy_visual, "锐化", self.sharpen_var, 0, 1.5, .05,
               dynamic_key="sharpen")

        colors = section("颜色  /  COLOR", False)
        self.color_bar = tk.Canvas(colors, height=24, bg="#03070c", highlightbackground="#263951", highlightthickness=1)
        self.color_bar.pack(fill="x", pady=(1, 6)); self.color_bar.bind("<Configure>", lambda _event: self.draw_color_bar())
        self.color_anchor_frame = tk.Frame(colors, bg=card); self.color_anchor_frame.pack(fill="x")
        ttk.Button(colors, text="+ 添加锚点", command=self.add_color_anchor).pack(anchor="w", pady=(5, 0))
        self.render_color_anchors()

        periodic = section("周期复制  /  PERIODIC", False)
        row = tk.Frame(periodic, bg=card); row.pack(fill="x")
        tk.Label(row, text="X / Y / Z 层数", fg="#8192b0", bg=card).pack(side="left")
        for var in (self.tile_x_var, self.tile_y_var, self.tile_z_var):
            tile_box = tk.Spinbox(row, values=(1, 3, 5), width=4, textvariable=var, state="readonly",
                                  command=self.schedule_preview, bg="#02050a", readonlybackground="#02050a",
                                  disabledbackground="#02050a", fg=text_fg, disabledforeground=dim,
                                  selectbackground="#02050a", selectforeground=text_fg,
                                  buttonbackground="#18202b", relief="flat")
            tile_box.pack(side="left", padx=3)
            var.set(3)

        halo_panel = section("HALO 定位  /  HALO", False)
        self.halo_coord_label = tk.Label(halo_panel, text="", fg="#ff6b9f", bg=card,
                                         anchor="w", font=("Consolas", 9))
        self.halo_coord_label.pack(fill="x", pady=(0, 4))
        vector_row(halo_panel, "微调 X/Y/Z", (self.halo_x_var, self.halo_y_var, self.halo_z_var), self.apply_halo_inputs)
        self.sync_halo_label()

        path_panel = section("路径参数（高级）  /  PATH", False)
        slider(path_panel, "起始半径", self.path_r0_var, 1, 30, .5)
        slider(path_panel, "中段半径", self.path_rmid_var, 20, 200, 2)
        slider(path_panel, "上帝半径", self.path_rgod_var, 260, 700, 5)
        slider(path_panel, "螺旋圈数", self.path_turns_var, .5, 6, .5)
        slider(path_panel, "起始相位°", self.path_phase_var, 0, 360, 5)

        output = section("输出与交互  /  OUTPUT")
        session_row = tk.Frame(output, bg=card); session_row.pack(fill="x", pady=(0, 6))
        ttk.Button(session_row, text="打开会话 / 历史记录…", command=self.show_session_picker).pack(side="left")
        tk.Label(session_row, text="启动仅选择数据 · CSV/视频可选", fg=dim, bg=card).pack(side="left", padx=8)
        workflow_row = tk.Frame(output, bg=card); workflow_row.pack(fill="x", pady=(0, 6))
        tk.Label(workflow_row, text="路径模式", width=11, anchor="w", fg="#8192b0", bg=card).pack(side="left")
        self.workflow_box = ttk.Combobox(workflow_row, textvariable=self.record_mode_var,
                                         values=("关键帧文件", "预设路径", "自由操作"), state="readonly", width=17)
        self.workflow_box.pack(side="left")
        self.workflow_box.bind("<<ComboboxSelected>>", self.on_record_mode_changed)
        for label, variable, chooser in (("关键帧 CSV", self.csv_var, self.choose_csv),
                                          ("粒子数据", self.data_var, self.choose_data),
                                          ("视频保存", self.output_var, self.choose_output)):
            path_row = tk.Frame(output, bg=card); path_row.pack(fill="x", pady=(0, 5))
            if label == "粒子数据":
                self.particle_data_row = path_row
            tk.Label(path_row, text=label, width=11, anchor="w", fg="#8192b0", bg=card).pack(side="left")
            ttk.Entry(path_row, textvariable=variable, width=31).pack(side="left", fill="x", expand=True)
            ttk.Button(path_row, text="选择…", width=7, command=chooser).pack(side="left", padx=(5, 0))
        backend_row = tk.Frame(output, bg=card); backend_row.pack(fill="x", pady=(0, 6))
        self.output_backend_row = backend_row
        tk.Label(backend_row, text="渲染后端", width=11, anchor="w", fg="#8192b0", bg=card).pack(side="left")
        ttk.Combobox(backend_row, textvariable=self.backend_var, values=("optix", "cuda"),
                     state="readonly", width=14).pack(side="left")
        tk.Label(backend_row, text=BACKEND_LABEL, fg=dim, bg=card).pack(side="left", padx=7)
        range_row = tk.Frame(output, bg=card); range_row.pack(fill="x", pady=(0, 6))
        tk.Label(range_row, text="动态范围", width=11, anchor="w", fg="#8192b0", bg=card).pack(side="left")
        self.range_box = ttk.Combobox(range_row, textvariable=self.dynamic_range_var,
                                      values=("Windows 兼容 · H.264", "HDR10 · HEVC Main10"),
                                      state="readonly", width=22)
        self.range_box.pack(side="left")
        tk.Label(range_row, text="H.264 直放 · HDR 需 HEVC", fg=dim, bg=card).pack(side="left", padx=7)
        format_row = tk.Frame(output, bg=card); format_row.pack(fill="x")
        ttk.Combobox(format_row, textvariable=self.resolution_var, values=("1280x720", "1920x1080", "2560x1440", "3840x2160"), state="readonly", width=14).pack(side="left")
        fps_box = ttk.Combobox(format_row, textvariable=self.fps_var,
                               values=(15, 24, 25, 30, 60, 120), state="readonly", width=6)
        fps_box.pack(side="left", padx=6)
        self.fps_var.set(120)
        fps_box.bind("<<ComboboxSelected>>", lambda _event: self.update_timing_summary())
        tk.Label(format_row, text="fps", fg=dim, bg=card).pack(side="left")
        ttk.Checkbutton(format_row, text="自动预览", variable=self.auto_preview_var).pack(side="left", padx=8)
        timing_row = tk.Frame(output, bg=card); timing_row.pack(fill="x", pady=(7, 0))
        tk.Label(timing_row, text="视频时长", width=11, anchor="w", fg="#8192b0", bg=card).pack(side="left")
        duration_entry = ttk.Entry(timing_row, textvariable=self.duration_var, width=9)
        duration_entry.pack(side="left")
        duration_entry.bind("<KeyRelease>", lambda _event: self.update_timing_summary())
        duration_entry.bind("<FocusOut>", lambda _event: self.update_timing_summary())
        tk.Label(timing_row, text="s", fg=dim, bg=card).pack(side="left", padx=(4, 10))
        self.frame_count_label = tk.Label(timing_row, text="14,400 帧", fg=cyan, bg=card,
                                          font=("Consolas", 9))
        self.frame_count_label.pack(side="left")
        export_row = tk.Frame(output, bg=card); export_row.pack(fill="x", pady=(7, 0))
        ttk.Button(export_row, text="导出当前帧…", command=self.export_current_frame).pack(side="left")
        ttk.Checkbutton(export_row, text="自动保存进度帧", variable=self.export_frames_var,
                        command=self.toggle_frame_export).pack(side="left", padx=(8, 3))
        ttk.Button(export_row, text="选择目录…", command=self.choose_export_dir).pack(side="left")
        controller_panel = section("手柄设置  /  CONTROLLER", False)
        gamepad_row = tk.Frame(controller_panel, bg=card); gamepad_row.pack(fill="x", pady=(2, 4))
        ttk.Checkbutton(gamepad_row, text="启用 Xbox 手柄", variable=self.gamepad_enabled_var).pack(side="left")
        ttk.Checkbutton(gamepad_row, text="预览全屏", variable=self.fullscreen_preview_var,
                        command=self.apply_preview_fullscreen).pack(side="left", padx=(10, 0))
        self.gamepad_status = tk.Label(gamepad_row, text="XINPUT · 等待连接", fg=dim, bg=card,
                                       font=("Consolas", 8))
        self.gamepad_status.pack(side="right")
        slider(controller_panel, "视角灵敏度", self.gamepad_look_sensitivity_var, .2, 3.0, .05,
               self.schedule_controller_config_save)
        slider(controller_panel, "移动灵敏度", self.gamepad_move_sensitivity_var, .2, 3.0, .05,
               self.schedule_controller_config_save)
        slider(controller_panel, "左摇杆死区", self.gamepad_left_deadzone_var, 0, .45, .01,
               self.schedule_controller_config_save)
        slider(controller_panel, "右摇杆死区", self.gamepad_right_deadzone_var, 0, .45, .01,
               self.schedule_controller_config_save)
        slider(controller_panel, "扳机死区", self.gamepad_trigger_deadzone_var, 0, .40, .01,
               self.schedule_controller_config_save)
        slider(controller_panel, "响应曲线", self.gamepad_response_curve_var, .60, 3.0, .05,
               self.schedule_controller_config_save)
        slider(controller_panel, "视角加速度", self.gamepad_look_acceleration_var, 0, 2.0, .05,
               self.schedule_controller_config_save)
        slider(controller_panel, "移动加速度", self.gamepad_move_acceleration_var, 0, 2.0, .05,
               self.schedule_controller_config_save)
        slider(controller_panel, "L3 视角加速", self.gamepad_look_boost_var, 1.0, 4.0, .1,
               self.schedule_controller_config_save)
        slider(controller_panel, "R3 移动加速", self.gamepad_move_boost_var, 1.0, 4.0, .1,
               self.schedule_controller_config_save)
        option_flags = tk.Frame(controller_panel, bg=card); option_flags.pack(fill="x", pady=(5, 2))
        for label, variable in (("反转视角 X", self.gamepad_invert_x_var),
                                ("反转视角 Y", self.gamepad_invert_y_var),
                                ("交换摇杆", self.gamepad_swap_sticks_var)):
            ttk.Checkbutton(option_flags, text=label, variable=variable).pack(side="left", padx=(0, 8))
        vibration_row = tk.Frame(controller_panel, bg=card); vibration_row.pack(fill="x", pady=(1, 2))
        ttk.Checkbutton(vibration_row, text="启用震动", variable=self.gamepad_vibration_var).pack(side="left")
        tk.Label(vibration_row, text="震动强度", width=11, anchor="w", fg="#8192b0", bg=card).pack(side="left", padx=(10, 0))
        OrangeSlider(vibration_row, self.gamepad_vibration_strength_var, 0, 1, .05,
                     self.schedule_controller_config_save, 105).pack(side="left", fill="x", expand=True)

        display_row = tk.Frame(controller_panel, bg=card); display_row.pack(fill="x", pady=(5, 2))
        tk.Label(display_row, text="全屏分辨率", width=11, anchor="w", fg="#8192b0", bg=card).pack(side="left")
        resolution_box = ttk.Combobox(
            display_row, textvariable=self.fullscreen_resolution_var,
            values=("桌面原生", "1280x720", "1920x1080", "2560x1440", "3840x2160"),
            state="readonly", width=13,
        )
        self.fullscreen_resolution_box = resolution_box
        resolution_box.pack(side="left")
        resolution_box.bind("<<ComboboxSelected>>", lambda _event: self.request_realtime_preview(immediate=True))
        tk.Label(display_row, text="预览刷新率", fg="#8192b0", bg=card).pack(side="left", padx=(8, 3))
        refresh_box = ttk.Combobox(display_row, textvariable=self.preview_refresh_rate_var,
                                   values=(30, 60, 75, 90, 120, 144, 165, 240),
                                   state="readonly", width=5)
        refresh_box.pack(side="left")
        tk.Label(display_row, text="Hz", fg=dim, bg=card).pack(side="left", padx=(3, 0))

        tk.Label(controller_panel, text="按键绑定", fg=orange, bg=card, anchor="w",
                 font=("Microsoft YaHei UI", 9, "bold")).pack(fill="x", pady=(8, 3))
        binding_rows = (
            ("截图 / 确认", "snapshot"), ("路径录制", "record"),
            ("保存位置", "save"), ("返回位置 / 返回", "recall"),
            ("HUD 菜单", "hud"), ("全屏切换", "fullscreen"),
            ("左翻滚", "roll_left"), ("右翻滚", "roll_right"),
        )
        for index in range(0, len(binding_rows), 2):
            binding_row = tk.Frame(controller_panel, bg=card); binding_row.pack(fill="x", pady=1)
            for label, action in binding_rows[index:index + 2]:
                tk.Label(binding_row, text=label, width=13, anchor="w", fg="#8192b0", bg=card).pack(side="left")
                ttk.Combobox(binding_row, textvariable=self.binding_vars[action], values=BUTTON_CHOICES,
                             state="readonly", width=9).pack(side="left", padx=(0, 8))
        tk.Label(controller_panel,
                 text="摇杆推得越远，旋转和移动越快；设置会自动保存。",
                 fg="#58718e", bg=card, anchor="w", font=("Microsoft YaHei UI", 8)).pack(fill="x", pady=(5, 0))
        self.log = tk.Text(side, height=5, bg="#080c12", fg="#7787a3", relief="flat", font=("Consolas", 8))
        self.log.pack(fill="both", expand=True, padx=10, pady=10); self.log.configure(state="disabled")
        self.sidebar_sections = {
            "scene": scene_panel.master, "galaxy": galaxy_panel.master,
            "camera": camera_panel.master, "display": display.master,
            "galaxy_visual": galaxy_visual.master, "colors": colors.master,
            "periodic": periodic.master, "halo": halo_panel.master,
            "path": path_panel.master, "output": output.master,
            "controller": controller_panel.master,
        }
        self.apply_scene_ui_layout()
        self.apply_language(persist=False)

    def apply_scene_ui_layout(self) -> None:
        """Show a scene-specific control stack without rebuilding its widgets."""
        if not hasattr(self, "sidebar_sections"):
            return
        galaxy = self.is_galaxy_mode()
        order = (("scene", "galaxy", "camera", "galaxy_visual", "output", "controller")
                 if galaxy else
                 ("scene", "camera", "display", "colors", "periodic", "halo", "path",
                  "output", "controller"))
        for box in self.sidebar_sections.values():
            box.pack_forget()
        for name in order:
            self.sidebar_sections[name].pack(
                fill="x", padx=10, pady=(9, 0), before=self.log)
        if hasattr(self, "particle_data_row"):
            if galaxy:
                self.particle_data_row.pack_forget()
            elif not self.particle_data_row.winfo_manager():
                self.particle_data_row.pack(
                    fill="x", pady=(0, 5), before=self.output_backend_row)
        self.brand_mode_label.configure(
            text="GALACTIC DYNAMICS" if galaxy else "INFINITE VOYAGE",
            fg="#ffb13b" if galaxy else "#55d7ff",
        )

    @staticmethod
    def _smooth(a: float, b: float, value: float) -> float:
        t = max(0.0, min(1.0, (value - a) / max(1e-9, b - a)))
        return t * t * (3.0 - 2.0 * t)

    @staticmethod
    def _norm(vector: tuple[float, float, float]) -> tuple[float, float, float]:
        length = math.sqrt(sum(value * value for value in vector)) or 1.0
        return tuple(value / length for value in vector)

    @staticmethod
    def _cross(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
        return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])

    @classmethod
    def _rotate_vector(cls, vector: tuple[float, float, float],
                       axis: tuple[float, float, float], angle: float) -> tuple[float, float, float]:
        """Rotate a direction around a camera-local axis (Rodrigues)."""
        unit_axis = cls._norm(axis)
        cosine, sine = math.cos(angle), math.sin(angle)
        cross = cls._cross(unit_axis, vector)
        dot = sum(unit_axis[index] * vector[index] for index in range(3))
        return tuple(vector[index] * cosine + cross[index] * sine +
                     unit_axis[index] * dot * (1.0 - cosine) for index in range(3))

    @classmethod
    def camera_local_basis(cls, forward: tuple[float, float, float],
                           roll_degrees: float) -> tuple[tuple[float, float, float],
                                                         tuple[float, float, float],
                                                         tuple[float, float, float]]:
        """Return forward/right/up exactly as seen in the rolled viewport."""
        forward = cls._norm(forward)
        right = cls._cross(forward, (0.0, 1.0, 0.0))
        if math.sqrt(sum(value * value for value in right)) < 1e-7:
            right = cls._cross(forward, (0.0, 0.0, 1.0))
        right = cls._norm(right)
        up = cls._norm(cls._cross(right, forward))
        roll = math.radians(float(roll_degrees))
        cosine, sine = math.cos(roll), math.sin(roll)
        rolled_right = tuple(right[index] * cosine + up[index] * sine for index in range(3))
        rolled_up = tuple(up[index] * cosine - right[index] * sine for index in range(3))
        return forward, cls._norm(rolled_right), cls._norm(rolled_up)

    @classmethod
    def camera_roll_from_basis(cls, forward: tuple[float, float, float],
                               desired_right: tuple[float, float, float]) -> float:
        """Encode a transported local right axis back into the camera roll."""
        _forward, base_right, base_up = cls.camera_local_basis(forward, 0.0)
        desired_right = cls._norm(desired_right)
        cosine = sum(desired_right[index] * base_right[index] for index in range(3))
        sine = sum(desired_right[index] * base_up[index] for index in range(3))
        return cls.wrap_camera_roll(math.degrees(math.atan2(sine, cosine)))

    def camera_values(self) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        return ((self.cam_x_var.get(), self.cam_y_var.get(), self.cam_z_var.get()),
                (self.tgt_x_var.get(), self.tgt_y_var.get(), self.tgt_z_var.get()))

    def set_camera_values(self, camera: tuple[float, float, float], target: tuple[float, float, float],
                          schedule: bool = True) -> None:
        for variable, value in zip((self.cam_x_var, self.cam_y_var, self.cam_z_var), camera): variable.set(round(value, 5))
        for variable, value in zip((self.tgt_x_var, self.tgt_y_var, self.tgt_z_var), target): variable.set(round(value, 5))
        self.camera_override = True
        if schedule: self.schedule_preview()

    def sync_focal_from_fov(self, *_args) -> None:
        if self._lens_sync: return
        self._lens_sync = True
        try:
            fov = max(1.0, min(179.0, float(self.cam_fov_var.get())))
            self.cam_focal_var.set(round(18.0 / math.tan(math.radians(fov) / 2.0), 2))
        finally:
            self._lens_sync = False

    def dynamic_visual_variables(self) -> tuple[tuple[str, tk.Variable], ...]:
        """Per-frame CSV controls; untouched fields follow the timeline."""
        return (
            ("ptsize", self.point_var), ("structsize", self.struct_var),
            ("dark", self.dark_var), ("floor", self.floor_var),
            ("opacity", self.opacity_var), ("viewrange", self.view_var),
            ("iso", self.iso_var),
            ("glowsharp", self.glow_sharpness_var), ("farglow", self.far_glow_var),
            ("bloomstrength", self.bloom_strength_var), ("bloomradius", self.bloom_radius_var),
            ("bloomthreshold", self.bloom_threshold_var),
            ("highlightcompression", self.highlight_compression_var),
            ("sharpen", self.sharpen_var), ("sharpenradius", self.sharpen_radius_var),
        )

    def apply_focal_input(self) -> None:
        if not self._lens_sync:
            self._lens_sync = True
            try:
                focal = max(1.0, float(self.cam_focal_var.get()))
                self.cam_fov_var.set(round(math.degrees(2.0 * math.atan(18.0 / focal)), 2))
            finally:
                self._lens_sync = False
        self.apply_camera_inputs()

    def apply_camera_inputs(self) -> None:
        self.camera_override = True
        self.schedule_preview()

    def read_current_camera(self, schedule: bool = True) -> None:
        try:
            source = Path(self.csv_var.get()) if hasattr(self, "csv_var") else self.csv_path
            _fields, rows, numeric = self.load_effective_table(source)
            frame = float(self.frame_var.get())
            current_camera, current_target = self.camera_values()
            camera = tuple(self._catmull(numeric.get(axis, []), frame) if axis in numeric else current_camera[i]
                           for i, axis in enumerate(("x", "y", "z")))
            target = tuple(self._catmull(numeric.get(axis, []), frame) if axis in numeric else current_target[i]
                           for i, axis in enumerate(("tx", "ty", "tz")))
            self.set_camera_values(camera, target, False); self.camera_override = False
            if "fov" in numeric: self.cam_fov_var.set(round(self._catmull(numeric["fov"], frame), 3))
            elif "focal" in numeric: self.cam_focal_var.set(round(self._catmull(numeric["focal"], frame), 3)); self.apply_focal_input(); self.camera_override = False
            if "roll" in numeric: self.cam_roll_var.set(round(self._catmull(numeric["roll"], frame), 3))
            for key, variable in self.dynamic_visual_variables():
                if key in numeric and key not in self.dynamic_visual_overrides:
                    variable.set(round(self._catmull(numeric[key], frame), 4))
            first = rows[0]
            halo = tuple(float(first.get(axis) or current) for axis, current in zip(("halox", "haloy", "haloz"),
                                                                                   (self.halo_x_var.get(), self.halo_y_var.get(), self.halo_z_var.get())))
            for variable, value in zip((self.halo_x_var, self.halo_y_var, self.halo_z_var), halo): variable.set(value)
            if hasattr(self, "halo_coord_label"): self.sync_halo_label()
            if schedule: self.schedule_preview()
        except (OSError, ValueError, KeyError, tk.TclError):
            return

    def load_panel_from_csv(self) -> None:
        try:
            with Path(self.csv_var.get()).open("r",encoding="utf-8-sig",newline="") as source:
                first=next(csv.DictReader(source))
            colors=[value.strip().lower() for value in str(first.get("color") or "").split("|") if value.strip()]
            positions=[float(value) for value in str(first.get("colorpos") or "").split("|") if value.strip()]
            if len(colors)>=2:
                if len(positions)!=len(colors): positions=[index/(len(colors)-1) for index in range(len(colors))]
                else:
                    lo,hi=positions[0],positions[-1]; span=max(1e-9,hi-lo);positions=[(value-lo)/span for value in positions]
                self.colormap=list(zip(positions,colors));self.render_color_anchors()
            visual_mapping=(
                ("delta_cutoff",self.delta_var),("colorlow",self.color_low_var),("colorhigh",self.color_high_var),
                ("alphax1",self.alpha_x1_var),("alphay0",self.alpha_y0_var),("alphay1",self.alpha_y1_var),
                ("alphax2",self.alpha_x2_var),("alphay2",self.alpha_y2_var),("alphay3",self.alpha_y3_var),
            )
            for key,variable in visual_mapping:
                if first.get(key) not in (None,""): variable.set(float(first[key]))
            self.loaded_dynamic_values={}
            for key,variable in self.dynamic_visual_variables():
                raw = first.get(key)
                if key == "iso" and raw in (None, ""):
                    # Read old presets once, but expose the value as the current
                    # ISO from now on instead of retaining ceiling semantics.
                    raw = first.get("iso_max") or first.get("isomax")
                if raw not in (None,""):
                    value=float(raw);variable.set(value);self.loaded_dynamic_values[key]=value
            self.dynamic_visual_overrides.clear()
            if first.get("mode") not in (None,""):
                self.mode_var.set(self.localized_option("连续结构" if float(first["mode"])>=.5 else "离散粒子"))
            if first.get("webparity") not in (None,""):
                self.web_parity_var.set(float(first["webparity"])>=.5)
            for key,variable in (("tilex",self.tile_x_var),("tiley",self.tile_y_var),("tilez",self.tile_z_var)):
                if first.get(key) not in (None,""): variable.set(int(round(float(first[key]))))
            for key,variable in (("boxwire",self.box_wireframe_var),("halomarker",self.halo_marker_var)):
                if first.get(key) not in (None,""): variable.set(float(first[key])>=.5)
            if hasattr(self,"alpha_curve"): self.alpha_curve.draw()
            mapping=(("r0",self.path_r0_var),("rmid",self.path_rmid_var),("rgod",self.path_rgod_var),("turns",self.path_turns_var),("th0",self.path_phase_var))
            for key,variable in mapping:
                if first.get(key) not in (None,""): variable.set(float(first[key]))
            for key,variable in (("halox",self.halo_x_var),("haloy",self.halo_y_var),("haloz",self.halo_z_var)):
                if first.get(key) not in (None,""): variable.set(float(first[key]))
            self.sync_halo_label()
        except (OSError,StopIteration,TypeError,ValueError):
            return

    def camera_god_view(self) -> None:
        distance = self.path_rgod_var.get() / math.sqrt(3.0)
        target = (125.0, 125.0, 125.0)
        self.set_camera_values(tuple(value + distance for value in target), target)
        self.cam_fov_var.set(45.0)

    def camera_halo_view(self) -> None:
        halo = (self.halo_x_var.get(), self.halo_y_var.get(), self.halo_z_var.get())
        distance = (self.path_r0_var.get() + 3.0) / math.sqrt(3.0)
        self.set_camera_values(tuple(value + distance for value in halo), halo)

    def apply_halo_inputs(self) -> None:
        self.sync_halo_label(); self.schedule_preview()

    def capture_camera_keyframe(self) -> None:
        camera,target=self.camera_values(); frame=float(self.frame_var.get())
        captured={"frame":frame,"x":camera[0],"y":camera[1],"z":camera[2],"tx":target[0],"ty":target[1],"tz":target[2],"fov":self.cam_fov_var.get(),"roll":self.cam_roll_var.get(),"iso":self.iso_var.get()}
        self.free_keyframes=[row for row in self.free_keyframes if abs(row["frame"]-frame)>1e-6];self.free_keyframes.append(captured);self.free_keyframes.sort(key=lambda row:row["frame"])
        self.camera_keyframe_label.configure(text=f"{len(self.free_keyframes)} 个");self.camera_override=True;self.schedule_preview()

    def clear_camera_keyframes(self) -> None:
        self.free_keyframes.clear();self.camera_keyframe_label.configure(text="0 个");self.schedule_preview()

    def sync_halo_label(self) -> None:
        if hasattr(self, "halo_coord_label"):
            self.halo_coord_label.configure(text=f"halo = ({self.halo_x_var.get():.2f}, {self.halo_y_var.get():.2f}, {self.halo_z_var.get():.2f}) Mpc/h")

    @staticmethod
    def _synthetic_web_sample() -> tuple[np.ndarray, np.ndarray]:
        """Small deterministic cosmic-web fallback used while disk data is loading."""
        rng = np.random.default_rng(250)
        nodes = rng.uniform(0.0, 250.0, (72, 3)).astype(np.float32)
        points: list[np.ndarray] = []
        weights: list[np.ndarray] = []
        edges: set[tuple[int, int]] = set()
        for index, node in enumerate(nodes):
            delta = nodes - node
            delta -= np.round(delta / 250.0) * 250.0
            nearest = np.argsort(np.sum(delta * delta, axis=1))[1:4]
            for other in nearest:
                edge = tuple(sorted((index, int(other))))
                if edge in edges:
                    continue
                edges.add(edge)
                direction = delta[other]
                t = np.linspace(0.0, 1.0, 320, dtype=np.float32)[:, None]
                filament = np.mod(node + direction * t + rng.normal(0.0, .38, (len(t), 3)), 250.0)
                points.append(filament.astype(np.float32))
                weights.append((.28 + .48 * (1.0 - np.abs(t[:, 0] * 2.0 - 1.0))).astype(np.float32))
        for node in nodes:
            cloud = np.mod(node + rng.normal(0.0, 1.7, (220, 3)), 250.0)
            points.append(cloud.astype(np.float32))
            weights.append(rng.uniform(.72, 1.0, len(cloud)).astype(np.float32))
        return np.concatenate(points), np.concatenate(weights)

    def active_uploaded_camera_lod(self) -> tuple[np.ndarray, np.ndarray]:
        """Return camera/focus samples only from a valid user-selected CSV."""
        empty = np.empty((0, 3), dtype=np.float32)
        if self.canonical_option(self.record_mode_var.get()) != "关键帧文件" or not self.csv_path:
            return empty, empty
        try:
            path = self.csv_path.resolve()
            stat = path.stat()
            key = (str(path), int(stat.st_mtime_ns), int(stat.st_size))
            if key != self.camera_lod_key:
                self.validate_camera_csv(path)
                self.camera_lod_points, self.camera_lod_focuses = self.camera_path(path)
                self.camera_lod_key = key
            return self.camera_lod_points, self.camera_lod_focuses
        except (OSError, ValueError):
            self.camera_lod_key = None
            self.camera_lod_points, self.camera_lod_focuses = empty, empty
            return empty, empty

    def _preview_particle_source(self) -> Path | None:
        try:
            source = Path(self.data_var.get()).expanduser()
        except (AttributeError, TypeError):
            return None
        if source.name.endswith("_full_density.bin"):
            prepared = PARTICLE_CACHE / f"{source.stem}_path_lod.bin"
            camera_points, focus_points = self.active_uploaded_camera_lod()
            if prepared.is_file() and cache_matches_lod(
                    prepared, source,
                    camera_points if len(camera_points) else None,
                    focus_points if len(focus_points) else None):
                return prepared
            companion = source.with_name(source.name.replace("_full_density.bin", "_density.bin"))
            if companion.is_file():
                return companion
        return source if source.is_file() else None

    def is_galaxy_mode(self) -> bool:
        return self.canonical_option(self.scene_mode_var.get()) == "程序化星系"

    def galaxy_parameters(self) -> GalaxyParameters:
        return GalaxyParameters(
            radius=self.galaxy_radius_var.get(), core_radius=self.galaxy_core_var.get(),
            angular_offset=self.galaxy_angular_offset_var.get(),
            core_eccentricity=self.galaxy_inner_ecc_var.get(),
            edge_eccentricity=self.galaxy_outer_ecc_var.get(),
            ellipse_disturbances=self.galaxy_disturbances_var.get(),
            disturbance_damping=self.galaxy_damping_var.get(),
            dark_matter=self.galaxy_dark_matter_var.get(),
            base_temperature=self.galaxy_temperature_var.get(),
            time_step_years=self.galaxy_timestep_var.get(),
            dust_render_size=self.galaxy_dust_size_var.get(),
            disk_sigma=self.galaxy_thickness_var.get(), arms=self.galaxy_arms_var.get(),
            pitch_angle_deg=self.galaxy_pitch_var.get(),
            arm_strength=self.galaxy_arm_strength_var.get(),
            stars=self.galaxy_stars_var.get(),
            sample_multiplier=self.galaxy_sample_multiplier_var.get(),
            gas=self.galaxy_gas_var.get(), dust=self.galaxy_dust_var.get(),
            hii_regions=self.galaxy_hii_var.get(), seed=self.galaxy_seed_var.get(),
            show_stars=self.galaxy_show_stars_var.get(), show_gas=self.galaxy_show_gas_var.get(),
            show_dust=self.galaxy_show_dust_var.get(),
            show_filaments=self.galaxy_show_filaments_var.get(), show_hii=self.galaxy_show_hii_var.get(),
            pattern_speed=self.galaxy_pattern_var.get(),
        ).normalized()

    def galaxy_parameters_key(self) -> tuple[object, ...]:
        p = self.galaxy_parameters()
        return (p.radius, p.core_radius, p.angular_offset, p.core_eccentricity,
                p.edge_eccentricity, p.ellipse_disturbances, p.disturbance_damping,
                p.dark_matter, p.base_temperature, p.time_step_years,
                p.dust_render_size, p.disk_sigma, p.arms, p.pitch_angle_deg,
                p.arm_strength, p.stars, p.sample_multiplier,
                p.gas, p.dust, p.hii_regions, p.hii_particles, p.show_stars, p.show_gas,
                p.show_dust, p.show_filaments, p.show_hii, p.seed)

    def apply_galaxy_preset(self, _event=None) -> None:
        p = GalaxyParameters.from_preset(self.galaxy_preset_var.get())
        self.galaxy_radius_var.set(p.radius); self.galaxy_core_var.set(p.core_radius)
        self.galaxy_angular_offset_var.set(p.angular_offset)
        self.galaxy_inner_ecc_var.set(p.core_eccentricity)
        self.galaxy_outer_ecc_var.set(p.edge_eccentricity)
        self.galaxy_disturbances_var.set(p.ellipse_disturbances)
        self.galaxy_damping_var.set(p.disturbance_damping)
        self.galaxy_dark_matter_var.set(p.dark_matter)
        self.galaxy_temperature_var.set(p.base_temperature)
        self.galaxy_dust_size_var.set(p.dust_render_size)
        self.galaxy_arms_var.set(p.arms); self.galaxy_pitch_var.set(p.pitch_angle_deg)
        self.galaxy_arm_strength_var.set(p.arm_strength)
        self.regenerate_galaxy()

    def regenerate_galaxy(self) -> None:
        self.galaxy_data_key = None
        if self.is_galaxy_mode():
            self.realtime_points = self.realtime_density = self.galaxy_metadata = None
            self.galaxy_orbits = None
            self.gpu_preview_data_key = None
            self.request_realtime_preview(immediate=True)

    def toggle_galaxy_animation(self) -> None:
        self.galaxy_epoch = time.monotonic()
        self.schedule_preview()

    def capture_scene_visual_state(self) -> dict[str, object]:
        camera, target = self.camera_values()
        return {
            "camera": camera, "target": target, "fov": self.cam_fov_var.get(),
            "roll": self.cam_roll_var.get(), "view": self.view_var.get(),
            "point": self.point_var.get(), "opacity": self.opacity_var.get(),
            "iso": self.iso_var.get(), "bloom_strength": self.bloom_strength_var.get(),
            "bloom_radius": self.bloom_radius_var.get(),
            "bloom_threshold": self.bloom_threshold_var.get(),
            "render_mode": self.canonical_option(self.mode_var.get()),
        }

    def restore_scene_visual_state(self, state: dict[str, object]) -> None:
        self.set_camera_values(tuple(state["camera"]), tuple(state["target"]), False)
        self.cam_fov_var.set(state["fov"]); self.cam_roll_var.set(state["roll"])
        self.view_var.set(state["view"]); self.point_var.set(state["point"])
        self.opacity_var.set(state["opacity"]); self.iso_var.set(state["iso"])
        self.bloom_strength_var.set(state["bloom_strength"])
        self.bloom_radius_var.set(state["bloom_radius"])
        self.bloom_threshold_var.set(state["bloom_threshold"])
        self.mode_var.set(self.localized_option(str(state["render_mode"])))

    def on_scene_mode_changed(self, _event=None) -> None:
        self.stop(silent=True)
        next_scene = self.canonical_option(self.scene_mode_var.get())
        if next_scene != self.active_scene_mode:
            self.scene_visual_states[self.active_scene_mode] = self.capture_scene_visual_state()
            self.active_scene_mode = next_scene
            self.gamepad_hud_index = 0
        galaxy = next_scene == "程序化星系"
        self.apply_scene_ui_layout()
        self.invalidate_preview_cache(reload_particles=True)
        self.galaxy_metadata = None
        self.galaxy_orbits = None
        self.galaxy_data_key = None
        self.galaxy_epoch = time.monotonic()
        saved = self.scene_visual_states.get(next_scene)
        if saved:
            self.restore_scene_visual_state(saved)
        elif galaxy:
            radius_kpc = self.galaxy_radius_var.get() / 1000.0
            self.set_camera_values((0.0, radius_kpc * 1.28, radius_kpc * 1.42),
                                   (0.0, 0.0, 0.0), False)
            self.view_var.set(max(100.0, radius_kpc * 4.5))
            self.point_var.set(.85)
            self.opacity_var.set(.64)
            self.iso_var.set(145.0)
            self.bloom_strength_var.set(.52)
            self.bloom_radius_var.set(.46)
            self.bloom_threshold_var.set(.48)
            self.mode_var.set(self.localized_option("离散粒子"))
        self.start_btn.configure(state="normal" if self.can_start_render() else "disabled")
        self.request_realtime_preview(immediate=True)

    @staticmethod
    def _load_realtime_particles(source: Path, focus_points: np.ndarray | None = None) -> tuple[
            np.ndarray, np.ndarray, float, np.ndarray, int]:
        """Build a deterministic representative with CSV focus regions when present."""
        if source.suffix.lower() == ".bin":
            with source.open("rb") as handle:
                count = int.from_bytes(handle.read(4), "little", signed=True)
            if count <= 0 or source.stat().st_size < 4 + count * 16:
                raise ValueError("invalid particle preview source")
            records = np.memmap(source, dtype="<f4", mode="r", offset=4, shape=(count, 4))
            representative_count = min(count, 900_000)
            rng = np.random.default_rng(20260826)
            if representative_count < count:
                base_indices = np.sort(rng.choice(count, representative_count, replace=False))
            else:
                base_indices = np.arange(count, dtype=np.int64)
            local_indices: list[np.ndarray] = []
            block_size = 500_000
            focuses = (np.asarray(focus_points, dtype=np.float32).reshape(-1, 3)
                       if focus_points is not None else np.empty((0, 3), dtype=np.float32))
            focuses = focuses[np.all(np.isfinite(focuses), axis=1)]
            focus_mod = np.mod(focuses, 250.0)
            density_sum = 0.0
            density_count = 0
            # Use the same deterministic full-source percentile sample as the
            # native CUDA/OptiX particle builder.  Computing the colour range
            # from the randomly selected realtime representatives made the
            # cyan/white balance drift between interactive and final frames.
            reference_step = max(1, count // 200_000)
            log_reference_blocks: list[np.ndarray] = []
            for start in range(0, count, block_size):
                block = np.asarray(records[start:min(count, start + block_size)])
                valid_density = np.isfinite(block[:, 3]) & (block[:, 3] > 0.0)
                if np.any(valid_density):
                    density_sum += float(np.sum(block[valid_density, 3], dtype=np.float64))
                    density_count += int(np.count_nonzero(valid_density))
                first_reference = (-start) % reference_step
                reference_density = np.maximum(
                    np.asarray(block[first_reference::reference_step, 3], dtype=np.float32),
                    np.float32(1e-12))
                if len(reference_density):
                    log_reference_blocks.append(np.log(reference_density).astype(np.float32))
                if len(focus_mod):
                    periodic_positions = np.mod(block[:, :3], 250.0)
                    focus_distance2 = np.full(len(block), np.inf, dtype=np.float32)
                    for focus in focus_mod:
                        delta = np.abs(periodic_positions - focus)
                        delta = np.minimum(delta, 250.0 - delta)
                        focus_distance2 = np.minimum(
                            focus_distance2, np.einsum("ij,ij->i", delta, delta))
                    local = np.flatnonzero(np.all(np.isfinite(block[:, :3]), axis=1) &
                                                 (focus_distance2 <= 10.0 ** 2))
                    if len(local):
                        local_indices.append(local.astype(np.int64) + start)
            if local_indices:
                base_indices = np.unique(np.concatenate((base_indices, *local_indices)))
            sample = np.asarray(records[base_indices])
            sample = sample[np.isfinite(sample).all(axis=1)]
            positions, raw_density = sample[:, :3], sample[:, 3]
            log_reference = np.sort(np.concatenate(log_reference_blocks))
            density_mean = density_sum / max(1, density_count)
            metadata_path = source.with_suffix(".json")
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8-sig"))
                override = float(metadata.get("mean_density", 0.0))
                if np.isfinite(override) and override > 0.0:
                    density_mean = override
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                pass
            source_count = count
        else:
            positions, raw_density = sample_particle_source(source)
            positive = np.asarray(raw_density)[np.asarray(raw_density) > 0]
            density_mean = float(np.mean(positive, dtype=np.float64)) if len(positive) else 1.0
            source_count = len(positions)
            reference_step = max(1, len(raw_density) // 200_000)
            log_reference = np.sort(np.log(np.maximum(
                np.asarray(raw_density[::reference_step], dtype=np.float32),
                np.float32(1e-12))))
        density = np.maximum(np.asarray(raw_density, dtype=np.float32), np.float32(1e-12))
        points = np.ascontiguousarray(np.mod(positions, 250.0), dtype=np.float32)
        return points, density, max(1e-12, float(density_mean)), log_reference, int(source_count)

    def ensure_realtime_data(self) -> None:
        if self.is_galaxy_mode():
            key = self.galaxy_parameters_key()
            if (self.realtime_points is not None and self.galaxy_metadata is not None and
                    self.galaxy_orbits is not None and
                    self.galaxy_data_key == key):
                return
            if self.realtime_loading:
                return
            self.realtime_loading = True
            parameters = self.galaxy_parameters()

            def load_galaxy() -> None:
                try:
                    scene = generate_galaxy(parameters)
                    self.realtime_points = scene.positions
                    self.realtime_density = scene.brightness
                    self.galaxy_metadata = scene.metadata
                    self.galaxy_orbits = scene.orbits
                    self.realtime_density_mean = float(np.mean(scene.brightness))
                    self.realtime_log_reference = np.sort(np.log(np.maximum(
                        scene.brightness[::max(1, len(scene.brightness) // 200_000)], 1e-12)))
                    self.realtime_source_count = scene.particle_count
                    self.realtime_source = None
                    self.galaxy_data_key = key
                    self.gpu_preview_data_key = None
                    self.events.put((self.generation,
                                     f"__GALAXY_READY__{scene.particle_count}"))
                except (ValueError, MemoryError) as exc:
                    self.events.put((self.generation, f"程序化星系生成失败：{exc}"))
                finally:
                    self.realtime_loading = False
                    self.realtime_pending = True

            threading.Thread(target=load_galaxy, name="RIOptiX-galaxy-data", daemon=True).start()
            return
        source = self._preview_particle_source()
        if self.realtime_points is None:
            self.realtime_points, self.realtime_density = self._synthetic_web_sample()
            self.realtime_source_count = len(self.realtime_points)
            positive = self.realtime_density[self.realtime_density > 0]
            self.realtime_density_mean = float(np.mean(positive)) if len(positive) else 1.0
            self.realtime_log_reference = np.sort(np.log(np.maximum(positive, 1e-12)))
        if source is None or source == self.realtime_source or self.realtime_loading:
            return
        self.realtime_loading = True
        _camera_points, focus_points = self.active_uploaded_camera_lod()

        def load() -> None:
            try:
                (self.realtime_points, self.realtime_density, self.realtime_density_mean,
                 self.realtime_log_reference, self.realtime_source_count) = self._load_realtime_particles(
                    source, focus_points if len(focus_points) else None)
                self.realtime_source = source
                self.galaxy_metadata = None
                self.galaxy_orbits = None
            except (OSError, ValueError, MemoryError, ParticleImportError):
                pass
            finally:
                self.realtime_loading = False
                self.realtime_pending = True

        threading.Thread(target=load, name="RIOptiX-realtime-data", daemon=True).start()

    @staticmethod
    def _hex_rgb_unit(value: str) -> tuple[float, float, float]:
        value = value.lstrip("#")
        try:
            return tuple(int(value[index:index + 2], 16) / 255.0 for index in (0, 2, 4))
        except (ValueError, IndexError):
            return (0.15, 0.55, 0.85)

    @staticmethod
    def _render_realtime_frame(width: int, height: int, camera: tuple[float, float, float],
                               target: tuple[float, float, float], settings: dict[str, object],
                               points: np.ndarray, density: np.ndarray) -> Image.Image:
        # Free-camera motion and its settled image use the same width cap.  The
        # high-detail cap keeps thin web structure through viewport upscaling.
        high_detail = bool(settings.get("high_detail", False))
        motion_mode = bool(settings.get("motion_mode", False))
        maximum_width_cap = 1440.0 if high_detail else 1080.0
        width_cap = max(256.0, min(maximum_width_cap,
                                   float(settings.get("preview_width_cap", 640.0))))
        scale = min(1.0, width_cap / max(1, width))
        render_width = max(256, int(width * scale))
        render_height = max(144, int(height * scale))
        aspect = render_width / max(1.0, render_height)
        cam = np.asarray(camera, dtype=np.float32)
        forward = np.asarray(target, dtype=np.float32) - cam
        distance = float(np.linalg.norm(forward))
        far_geometry_u = max(0.0, min(1.0, (distance - 70.0) / 430.0))
        far_geometry = far_geometry_u * far_geometry_u * (3.0 - 2.0 * far_geometry_u)
        forward /= max(distance, 1e-6)
        world_up = np.asarray((0.0, 1.0, 0.0), dtype=np.float32)
        right = np.cross(forward, world_up)
        if float(np.linalg.norm(right)) < 1e-5:
            right = np.asarray((1.0, 0.0, 0.0), dtype=np.float32)
        right /= max(float(np.linalg.norm(right)), 1e-6)
        up = np.cross(right, forward)
        roll = math.radians(float(settings["roll"]))
        rolled_right = right * math.cos(roll) + up * math.sin(roll)
        rolled_up = up * math.cos(roll) - right * math.sin(roll)

        requested_sample_fraction = max(.05, min(1.0, float(settings["sample"])))
        # A free view uses the loaded representatives for geometric continuity
        # both during and after movement, even when final-render sampling is
        # low. Brightness still honours that control via source-count energy.
        preview_sample_fraction = (1.0 if high_detail and not motion_mode
                                   else requested_sample_fraction)
        stride = max(1, int(round(1.0 / preview_sample_fraction)))
        points = points[::stride]
        density = density[::stride]
        point_budget = max(4_096, int(settings.get("point_budget", 120_000)))
        if high_detail and not motion_mode:
            # Long-range web views need more representatives than halo closeups
            # because their thin ridges cover many more screen pixels.
            point_budget = int(round(point_budget * (1.0 + .75 * far_geometry)))
        if len(points) > point_budget:
            # Stable coverage of the seeded representative set avoids temporal
            # sparkle and keeps halo-core samples instead of selecting a new
            # random subset on every camera frame.
            keep = np.linspace(0, len(points) - 1, point_budget, dtype=np.int64)
            points, density = points[keep], density[keep]
        effective_source_count = max(1.0, float(settings.get("source_particle_count", len(points))) *
                                     requested_sample_fraction)
        # A representative stands for particles at nearby sub-pixel positions.
        # Sub-linear compensation restores surface brightness without turning
        # every retained point into an isolated saturated star.
        representation_ratio = effective_source_count / max(1, len(points))
        if high_detail:
            # Keep representative-particle compensation from crushing nearby
            # halo cores into a single white plate.  Bloom supplies the broad
            # halo while this layer preserves filament and sub-halo detail.
            representation_gain = max(1.0, min(16.0, representation_ratio ** .55))
        else:
            representation_gain = max(1.0, min(60.0, representation_ratio ** .82))
        relative = points - cam
        relative -= np.round(relative / 250.0) * 250.0
        view_z = relative @ forward
        distance_squared = np.einsum("ij,ij->i", relative, relative)
        density_mean_setting = settings.get("density_mean")
        density_mean = max(1e-12, float(density_mean_setting) if density_mean_setting is not None
                           else float(np.mean(density)))
        web_parity = bool(settings.get("web_parity", False))
        density_cutoff = -np.inf if web_parity else (1.0 + float(settings["delta"])) * density_mean
        view_range = float(settings["viewrange"])
        visible = ((view_z > .05) & (distance_squared < view_range * view_range) &
                   (density >= density_cutoff))
        if not np.any(visible):
            return Image.new("RGB", (width, height), "#01050b")
        relative = relative[visible]
        z = view_z[visible]
        distances = np.sqrt(distance_squared[visible])
        raw_density = density[visible]
        lmin_setting, lmax_setting = settings.get("density_lmin"), settings.get("density_lmax")
        lmin = (float(lmin_setting) if lmin_setting is not None else
                float(np.log(max(1e-12, float(np.percentile(raw_density, 2))))))
        lmax = (float(lmax_setting) if lmax_setting is not None else
                float(np.log(max(1e-12, float(np.percentile(raw_density, 98))))))
        values = np.clip((np.log(np.maximum(raw_density, 1e-12)) - lmin) /
                         max(1e-9, lmax - lmin), 0.0, 1.0)
        tan_half = math.tan(math.radians(float(settings["fov"])) * .5)
        screen_x = (relative @ rolled_right) / np.maximum(z * tan_half, 1e-5)
        screen_y = (relative @ rolled_up) / np.maximum(z * tan_half / aspect, 1e-5)
        inside = (np.abs(screen_x) <= 1.03) & (np.abs(screen_y) <= 1.03)
        if not np.any(inside):
            return Image.new("RGB", (width, height), "#01050b")
        screen_x, screen_y, z = screen_x[inside], screen_y[inside], z[inside]
        values, distances = values[inside], distances[inside]
        px = np.clip(((screen_x * .5 + .5) * (render_width - 1)).astype(np.int32), 0, render_width - 1)
        py = np.clip(((.5 - screen_y * .5) * (render_height - 1)).astype(np.int32), 0, render_height - 1)
        flat = py * render_width + px

        color_stops = settings["colors"]
        positions = np.asarray([item[0] for item in color_stops], dtype=np.float32)
        colors = np.asarray([item[1] for item in color_stops], dtype=np.float32)
        color_values = values if web_parity else np.sqrt(values)
        mapped = np.column_stack([np.interp(color_values, positions, colors[:, channel]) for channel in range(3)])
        alpha_x = np.asarray((0.0, float(settings["alpha_x1"]), float(settings["alpha_x2"]), 1.0))
        alpha_y = np.asarray((float(settings["alpha_y0"]), float(settings["alpha_y1"]),
                              float(settings["alpha_y2"]), float(settings["alpha_y3"])))
        segment = np.minimum(2, np.searchsorted(alpha_x[1:], values, side="left"))
        x0, x1 = alpha_x[segment], alpha_x[segment + 1]
        alpha_u = np.clip((values - x0) / np.maximum(1e-6, x1 - x0), 0.0, 1.0)
        alpha_u = alpha_u * alpha_u * (3.0 - 2.0 * alpha_u)
        alpha = alpha_y[segment] + (alpha_y[segment + 1] - alpha_y[segment]) * alpha_u
        if web_parity:
            alpha = np.maximum(alpha, .04 + values * (.90 - .04))
        floor = max(0.0, min(1.0, float(settings["floor"])))
        attenuation = np.clip(1.0 - distances / max(1.0, float(settings["dark"])), 0.0, 1.0)
        attenuation = attenuation * attenuation * (3.0 - 2.0 * attenuation)
        brightness = floor + (1.0 - floor) * attenuation
        exposure = max(0.0, float(settings["iso"]) / 100.0)
        mapped *= (brightness * exposure)[:, None]
        weight = alpha * max(0.0, float(settings["opacity"])) * representation_gain

        pixel_count = render_width * render_height
        accumulated_weight = np.bincount(flat, weights=weight, minlength=pixel_count).reshape(
            render_height, render_width).astype(np.float32)
        accumulated_color = np.empty((render_height, render_width, 3), dtype=np.float32)
        for channel in range(3):
            accumulated_color[..., channel] = np.bincount(
                flat, weights=mapped[:, channel] * weight, minlength=pixel_count).reshape(
                    render_height, render_width)
        inverse_weight = np.divide(1.0, accumulated_weight, out=np.zeros_like(accumulated_weight),
                                   where=accumulated_weight > 1e-7)
        coverage = 1.0 - np.exp(-accumulated_weight)
        compressed_weight = coverage if web_parity else np.log1p(accumulated_weight)
        linear = accumulated_color * inverse_weight[..., None] * compressed_weight[..., None]
        median_depth = max(.5, float(np.median(z))) if len(z) else 1.0
        base_point_size = (float(settings["structsize"]) if bool(settings["continuous"]) else
                           float(settings["pointsize"]))
        if bool(settings["continuous"]):
            max_point_size = 14.0 if high_detail else 60.0
        else:
            max_point_size = 14.0
        projected_size = max(.5, min(max_point_size,
                                     base_point_size * (render_height / (2.0 * tan_half)) / median_depth))
        # CUDA splats write their unnormalised radial kernel into every covered
        # pixel.  PIL's Gaussian filter is energy-normalised, so compensate by
        # the analytical kernel area before tone mapping.
        if high_detail:
            splat_energy = max(1.0, min(8.0, .035 * projected_size * projected_size))
        else:
            splat_energy = max(1.0, min(60.0, .15 * projected_size * projected_size))
        linear *= splat_energy
        compression = max(.35, float(settings["compression"]))
        positive_linear = np.maximum(linear, 0.0)
        if high_detail:
            # A Reinhard shoulder rolls highlights off gradually, retaining
            # density variation inside bright halo cores instead of clipping
            # the whole region to white before bloom is applied.
            rgb = positive_linear / (positive_linear + compression * 1.10)
        else:
            rgb = 1.0 - np.exp(-positive_linear / compression)
        if web_parity:
            rgb *= 1.45
        rgb = np.clip(rgb, 0.0, 1.0)
        base = Image.fromarray((rgb * 255.0).astype(np.uint8), "RGB")
        point_size = max(.2, float(settings["pointsize"]))
        fast_mode = bool(settings.get("fast_mode", False))
        if not bool(settings["continuous"]) and point_size >= 1.35 and not fast_mode:
            kernel = min(7, max(3, int(point_size * 1.8) | 1))
            base = base.filter(ImageFilter.MaxFilter(kernel))
        if bool(settings["continuous"]):
            if high_detail:
                structure_blur = max(.12, min(.75, projected_size * (.030 if motion_mode else .045)))
                # Preserve the one-pixel density core and add the smooth kernel
                # as a second layer.  Blurring the core itself made every
                # filament soft; this two-scale composite keeps edges legible.
                structure_layer = base.filter(ImageFilter.GaussianBlur(structure_blur))
                structure_layer = ImageEnhance.Brightness(structure_layer).enhance(.62)
                base = ImageChops.screen(base, structure_layer)
            else:
                structure_blur = max(.20, min(3.5, projected_size * (.14 if motion_mode else .17)))
                if structure_blur >= .18:
                    base = base.filter(ImageFilter.GaussianBlur(structure_blur))
            # Representative particles leave sub-pixel gaps that do not exist
            # in the full OptiX framebuffer.  A compact screen-space density
            # reconstruction restores that missing coverage without changing
            # void boundaries or relying on temporal accumulation.
            if high_detail:
                near_coverage_radius = max(.85, min(2.20, projected_size * .120))
                coverage_radius = near_coverage_radius * (1.0 - far_geometry) + 1.90 * far_geometry
                coverage_strength = (.72 + .55 * min(1.0, max(0.0, float(settings["far_glow"])))
                                     + 2.20 * far_geometry)
                base_gain = 1.00
            else:
                coverage_radius = max(.45, min(2.2, projected_size * .075))
                coverage_strength = .55 + 1.25 * max(0.0, float(settings["far_glow"]))
                base_gain = 1.55
            coverage_layer = base.filter(ImageFilter.GaussianBlur(coverage_radius))
            coverage_layer = ImageEnhance.Brightness(coverage_layer).enhance(coverage_strength)
            if high_detail and far_geometry > .02:
                coverage_layer = coverage_layer.filter(ImageFilter.UnsharpMask(
                    radius=1, percent=int(round(80 + 80 * far_geometry)), threshold=1))
            base = ImageChops.screen(base, coverage_layer)
            base = ImageEnhance.Brightness(base).enhance(base_gain)
        threshold = float(settings["bloom_threshold"])
        far_boost = float(settings["far_glow"]) * min(1.0, max(0.0, (distance - 60.0) / 260.0))
        native_radius = 1.0 + 7.0 * float(settings["bloom_radius"]) + min(2.0, distance / 220.0)
        radius = (native_radius * render_width / 1920.0 /
                  max(.45, float(settings["glow_sharpness"]) / 5.0))
        if high_detail:
            # A wide bloom is useful around nearby haloes; at long range it
            # must contract so thin web ridges are not merged into soft fog.
            radius *= .72 * (1.0 - .36 * far_geometry)
        if motion_mode:
            # Preserve the same bloom model while limiting its screen-space
            # radius at reduced interaction resolution.
            radius *= .72
        if fast_mode:
            # PIL's point LUT executes in C and is much cheaper than allocating
            # three full floating-point bloom arrays on every mouse/gamepad tick.
            threshold_byte = max(0, min(254, int(threshold * 255.0)))
            bloom_lut = [0 if value <= threshold_byte else
                         min(255, round((value - threshold_byte) * 255 / max(1, 255 - threshold_byte)))
                         for value in range(256)]
            bloom = base.point(bloom_lut * len(base.getbands()))
        else:
            luminance = np.asarray(base, dtype=np.float32).mean(axis=2) / 255.0
            bloom_array = np.asarray(base, dtype=np.float32) * np.clip(
                (luminance - threshold) / max(.02, 1.0 - threshold), 0.0, 1.0)[..., None]
            bloom = Image.fromarray(np.clip(bloom_array, 0, 255).astype(np.uint8), "RGB")
        bloom = bloom.filter(ImageFilter.GaussianBlur(radius))
        bloom = ImageEnhance.Brightness(bloom).enhance(.8 + 2.6 * (float(settings["bloom_strength"]) + far_boost))
        base = ImageChops.screen(base, bloom)
        if float(settings["sharpen"]) > .02 and not fast_mode:
            if high_detail:
                sharpened = base.filter(ImageFilter.UnsharpMask(
                    radius=max(1, int(round(float(settings["sharpen_radius"]) * .55))),
                    percent=190, threshold=2))
                sharpen_amount = min(1.0, max(.60, float(settings["sharpen"])))
            else:
                sharpened = base.filter(ImageFilter.UnsharpMask(
                    radius=max(1, int(float(settings["sharpen_radius"]))), percent=110, threshold=3))
                sharpen_amount = min(1.0, float(settings["sharpen"]))
            base = Image.blend(base, sharpened, sharpen_amount)
        overlay = ImageDraw.Draw(base, "RGBA")
        if bool(settings["box_wire"]):
            corners = np.asarray([(x, y, z) for x in (0.0, 250.0) for y in (0.0, 250.0)
                                  for z in (0.0, 250.0)], dtype=np.float32)
            projected: list[tuple[float, float] | None] = []
            for corner in corners:
                rel = corner - cam
                cz = float(rel @ forward)
                if cz <= .05:
                    projected.append(None); continue
                nx = float(rel @ rolled_right) / max(cz * tan_half, 1e-5)
                ny = float(rel @ rolled_up) / max(cz * tan_half / aspect, 1e-5)
                projected.append(((nx * .5 + .5) * render_width, (.5 - ny * .5) * render_height))
            for first in range(8):
                for bit in (1, 2, 4):
                    second = first ^ bit
                    if first < second and projected[first] and projected[second]:
                        overlay.line((*projected[first], *projected[second]), fill=(70, 125, 175, 90), width=1)
        if bool(settings["halo_marker"]):
            halo = np.asarray(settings["halo"], dtype=np.float32) - cam
            halo -= np.round(halo / 250.0) * 250.0
            halo_z = float(halo @ forward)
            if halo_z > .05:
                hx = float(halo @ rolled_right) / max(halo_z * tan_half, 1e-5)
                hy = float(halo @ rolled_up) / max(halo_z * tan_half / aspect, 1e-5)
                if abs(hx) <= 1 and abs(hy) <= 1:
                    cx, cy = (hx * .5 + .5) * render_width, (.5 - hy * .5) * render_height
                    overlay.ellipse((cx - 11, cy - 11, cx + 11, cy + 11), outline=(85, 215, 255, 220), width=2)
                    overlay.line((cx - 17, cy, cx + 17, cy), fill=(85, 215, 255, 150), width=1)
                    overlay.line((cx, cy - 17, cx, cy + 17), fill=(85, 215, 255, 150), width=1)
        if high_detail and not motion_mode:
            upscale = Image.Resampling.LANCZOS
        else:
            upscale = (Image.Resampling.NEAREST if bool(settings.get("fast_upscale", False))
                       else Image.Resampling.BILINEAR)
        return base.resize((max(1, width), max(1, height)), upscale)

    def realtime_settings(self) -> dict[str, object]:
        colors = [(float(position), self._hex_rgb_unit(color)) for position, color in sorted(self.colormap)]
        reference = self.realtime_log_reference
        color_low = 2.0 if self.web_parity_var.get() else self.color_low_var.get()
        color_high = 98.0 if self.web_parity_var.get() else self.color_high_var.get()
        if reference is not None and len(reference):
            last = len(reference) - 1
            low_index = max(0, min(last, int(math.floor(last * color_low / 100.0))))
            high_index = max(low_index, min(last, int(math.ceil(last * color_high / 100.0))))
            density_lmin, density_lmax = float(reference[low_index]), float(reference[high_index])
            if density_lmax - density_lmin < 1e-9:
                density_lmax = density_lmin + 1.0
        else:
            density_lmin, density_lmax = 0.0, 1.0
        galaxy_mode = self.is_galaxy_mode()
        galaxy_time = ((time.monotonic() - self.galaxy_epoch)
                       if galaxy_mode and self.galaxy_animate_var.get() else 0.0)
        return {
            "fov": self.cam_fov_var.get(), "roll": self.cam_roll_var.get(),
            "viewrange": self.view_var.get(), "iso": self.iso_var.get(),
            "opacity": self.opacity_var.get(), "structsize": self.struct_var.get(),
            "pointsize": self.point_var.get(), "sample": self.sample_var.get(),
            "floor": self.floor_var.get(), "delta": self.delta_var.get(),
            "dark": self.dark_var.get(), "box_wire": self.box_wireframe_var.get(),
            "glow_sharpness": self.glow_sharpness_var.get(), "far_glow": self.far_glow_var.get(),
            "compression": self.highlight_compression_var.get(),
            "bloom_strength": self.bloom_strength_var.get(), "bloom_radius": self.bloom_radius_var.get(),
            "bloom_threshold": self.bloom_threshold_var.get(), "sharpen": self.sharpen_var.get(),
            "sharpen_radius": self.sharpen_radius_var.get(),
            "alpha_x1": self.alpha_x1_var.get(), "alpha_x2": self.alpha_x2_var.get(),
            "alpha_y0": self.alpha_y0_var.get(), "alpha_y1": self.alpha_y1_var.get(),
            "alpha_y2": self.alpha_y2_var.get(), "alpha_y3": self.alpha_y3_var.get(),
            "continuous": self.canonical_option(self.mode_var.get()) == "连续结构", "colors": colors,
            "high_detail": self.canonical_option(self.record_mode_var.get()) == "自由操作",
            "web_parity": self.web_parity_var.get(),
            "density_mean": self.realtime_density_mean,
            "density_lmin": density_lmin, "density_lmax": density_lmax,
            "source_particle_count": max(len(self.realtime_points) if self.realtime_points is not None else 0,
                                         self.realtime_source_count),
            "halo_marker": self.halo_marker_var.get(),
            "halo": (self.halo_x_var.get(), self.halo_y_var.get(), self.halo_z_var.get()),
            "preview_width_cap": self.realtime_preview_width_cap(),
            "galaxy_mode": galaxy_mode, "galaxy_time": galaxy_time,
            "galaxy_pattern_speed": self.galaxy_pattern_var.get(),
            "galaxy_orbit_speed": self.galaxy_orbit_speed_var.get(),
            "galaxy_perturb_n": self.galaxy_disturbances_var.get(),
            "galaxy_perturb_damping": self.galaxy_damping_var.get(),
        }

    @staticmethod
    def adaptive_preview_profile(base_width_cap: int, quality: float, interactive: bool,
                                 high_detail: bool = False) -> dict[str, object]:
        """Use one visual and computational profile during and after motion."""
        del quality, interactive
        width_cap = (min(1440, int(round(base_width_cap * (4.0 / 3.0))))
                     if high_detail else int(base_width_cap))
        point_budget = 750_000 if high_detail else 300_000
        return {
            "preview_width_cap": width_cap,
            "point_budget": point_budget,
            "fast_mode": False,
            "motion_mode": False,
            "fast_upscale": False,
        }

    def mark_preview_interaction(self) -> None:
        """Track interaction for the HUD without switching preview quality."""
        self.realtime_interacting_until = time.monotonic() + .18
        if self.realtime_settle_timer:
            self.root.after_cancel(self.realtime_settle_timer)
        self.realtime_settle_timer = self.root.after(210, self._settle_realtime_preview)

    def _settle_realtime_preview(self) -> None:
        self.realtime_settle_timer = None
        remaining = self.realtime_interacting_until - time.monotonic()
        if remaining > 0:
            self.realtime_settle_timer = self.root.after(max(1, round(remaining * 1000)),
                                                         self._settle_realtime_preview)
            return
        self.request_realtime_preview(immediate=True)

    def tune_realtime_quality(self, elapsed_ms: float) -> None:
        """Adapt work to the selected refresh target without changing visual settings."""
        total_ms = max(float(elapsed_ms), self.realtime_present_ms)
        self.realtime_frame_ms = self.realtime_frame_ms * .82 + total_ms * .18
        target_ms = float(self.preview_refresh_ms())
        target_rate = 1000.0 / max(1.0, target_ms)
        presentation_is_slow = (self.realtime_display_fps > 0 and
                                self.realtime_display_fps < target_rate * .82)
        if self.realtime_frame_ms > target_ms * .90 or presentation_is_slow:
            self.realtime_quality = max(.08, self.realtime_quality * .87)
        elif (self.realtime_frame_ms < target_ms * .60 and
              (self.realtime_display_fps <= 0 or self.realtime_display_fps > target_rate * .94)):
            self.realtime_quality = min(1.0, self.realtime_quality + .035)

    def cancel_native_preview(self) -> None:
        if self.mode != "preview":
            return
        process = self.process
        if process and process.poll() is None:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        self.generation += 1
        self.process, self.mode = None, "idle"
        self.stop_btn.configure(state="disabled")
        self.preview_btn.configure(state="normal")
        self.state.place_forget()

    def update_preview_hud(self, realtime: bool = True, fps: float | None = None,
                           gpu: bool = True, status: str | None = None,
                           force: bool = False) -> None:
        """Update the single upper-left status strip without repaint churn."""
        now = time.monotonic()
        if not force and fps is not None and now - self.preview_hud_last_update < .25:
            return
        backend = self.backend_var.get().upper()
        if status:
            text = f"{backend} · {status}"
        elif realtime:
            text = f"{backend} · {'GPU' if gpu else 'CPU'} REALTIME · {max(0.0, fps or 0.0):.0f} FPS"
        else:
            text = f"{backend} · NATIVE"
        if text == self.preview_hud_text:
            return
        self.preview_hud_text = text
        self.preview_hud_last_update = now
        color = "#55d7ff" if (fps is None or fps >= 30.0) else "#ffb13b"
        self.preview_hud.configure(text=text, fg=color)

    def _show_gpu_surface(self, visible: bool) -> None:
        if visible == self.gpu_surface_visible:
            return
        self.gpu_surface_visible = visible
        if visible:
            self.gpu_surface.place(x=0, y=0, relwidth=1.0, relheight=1.0)
            # The OpenGL surface is a sibling, not a copied Tk image. Keep the
            # lightweight status and interaction labels above it.
            for overlay in (self.preview_hud, self.state, self.gpu_controller_overlay):
                try:
                    overlay.lift()
                except tk.TclError:
                    pass
            self.draw_gamepad_overlay()
        else:
            self.gpu_surface.place_forget()
            self.gpu_controller_overlay.place_forget()

    def _gpu_preview_allowed(self) -> bool:
        # Diagnostic overlays are deliberately kept on the mature CPU path.
        # They are opt-in and do not affect the normal high-throughput GPU
        # structure preview; disabling them switches back to GPU immediately.
        return not (bool(self.box_wireframe_var.get()) or bool(self.halo_marker_var.get()))

    def _ensure_gpu_preview(self) -> bool:
        if self.gpu_preview is not None:
            return True
        if self.gpu_preview_failed or self.closing:
            return False
        try:
            self._show_gpu_surface(True)
            self.root.update_idletasks()
            self.gpu_preview = GpuRealtimePreview(self.gpu_surface)
            return True
        except (GpuPreviewError, OSError, tk.TclError) as exc:
            self.gpu_preview_failed = True
            self._show_gpu_surface(False)
            self.append(f"GPU 实时预览初始化失败，使用 CPU 回退：{exc}")
            return False

    def _schedule_gpu_preview(self, delay: int = 0) -> None:
        if self.gpu_preview_timer is None and not self.closing:
            self.gpu_preview_timer = self.root.after(max(0, int(delay)), self._gpu_preview_tick)

    def _gpu_preview_tick(self) -> None:
        self.gpu_preview_timer = None
        if self.closing:
            return
        if (self.preview_kind != "realtime" or self.mode == "render" or
                not self._gpu_preview_allowed() or
                not self._ensure_gpu_preview()):
            self._show_gpu_surface(False)
            if (self.preview_kind == "realtime" and self.mode != "render" and
                    not self.realtime_worker_active):
                self.realtime_pending = True
                self._launch_realtime_worker()
            return
        points, density = self.realtime_points, self.realtime_density
        if points is None or density is None:
            self._schedule_gpu_preview(16)
            return
        try:
            self._show_gpu_surface(True)
            metadata = self.galaxy_metadata if self.is_galaxy_mode() else None
            orbits = self.galaxy_orbits if self.is_galaxy_mode() else None
            key = (id(points), id(density), id(metadata), id(orbits), len(points))
            if key != self.gpu_preview_data_key:
                self.gpu_preview.upload(points, density, key, metadata, orbits)
                self.gpu_preview_data_key = key
            width = max(2, self.gpu_surface.winfo_width())
            height = max(2, self.gpu_surface.winfo_height())
            camera, target = self.camera_values()
            settings = self.realtime_settings()
            # The focus set is invalidated when the selected path/session
            # changes. Do not resolve and stat the same CSV at display rate
            # while the user is freely navigating.
            if (self.canonical_option(self.record_mode_var.get()) == "关键帧文件" and
                    self.camera_lod_key is not None):
                focuses = self.camera_lod_focuses
            else:
                _path, focuses = self.active_uploaded_camera_lod()
            elapsed_ms = self.gpu_preview.render(
                width, height, camera, target, settings,
                focuses if len(focuses) else None,
            )
            presented = time.monotonic()
            if not self.gpu_preview_started:
                self.gpu_preview_started = presented
            self.gpu_preview_frame_count += 1
            if self.gpu_preview_last_present:
                frame_interval = presented - self.gpu_preview_last_present
                if 0.0 < frame_interval < .5:
                    measured_fps = min(float(self.preview_refresh_rate_var.get()), 1.0 / frame_interval)
                    self.gpu_preview_fps = (measured_fps if not self.gpu_preview_fps else
                                            self.gpu_preview_fps * .88 + measured_fps * .12)
            self.gpu_preview_last_present = presented
            fps = self.gpu_preview_fps or 1000.0 / max(1.0, elapsed_ms)
            self.update_preview_hud(realtime=True, fps=fps, gpu=True)
            try:
                refresh_rate = max(30, min(240, int(self.preview_refresh_rate_var.get())))
            except (tk.TclError, ValueError):
                refresh_rate = 120
            period = 1.0 / refresh_rate
            now = time.monotonic()
            if self.gpu_preview_deadline <= 0.0 or self.gpu_preview_deadline < now - period:
                self.gpu_preview_deadline = now + period
            else:
                self.gpu_preview_deadline += period
            remaining = self.gpu_preview_deadline - now
            delay_ms = max(0, round(remaining * 1000.0))
            self._schedule_gpu_preview(delay_ms)
        except (GpuPreviewError, OSError, tk.TclError, ValueError) as exc:
            self.append(f"GPU 实时预览运行失败，使用 CPU 回退：{exc}")
            try:
                self.gpu_preview.close()
            except (GpuPreviewError, OSError):
                pass
            self.gpu_preview = None
            self.gpu_preview_failed = True
            self._show_gpu_surface(False)
            self.realtime_pending = True
            self._launch_realtime_worker()

    def request_realtime_preview(self, immediate: bool = False) -> None:
        if self.closing or self.mode == "render" or not hasattr(self, "preview"):
            return
        self.cancel_native_preview()
        self.ensure_realtime_data()
        self.preview_kind = "realtime"
        self.realtime_pending = True
        if self._gpu_preview_allowed() and self._ensure_gpu_preview():
            self.realtime_pending = False
            self._schedule_gpu_preview(0 if immediate else self.preview_refresh_ms())
            return
        if not self.realtime_worker_active and not self.realtime_timer:
            elapsed_ms = (time.monotonic() - self.realtime_last_launch) * 1000.0
            delay = 0 if immediate else max(0, self.preview_refresh_ms() - round(elapsed_ms))
            self.realtime_timer = self.root.after(delay, self._launch_realtime_worker)

    def _launch_realtime_worker(self) -> None:
        self.realtime_timer = None
        if self._gpu_preview_allowed() and self._ensure_gpu_preview():
            self.realtime_pending = False
            self._schedule_gpu_preview()
            return
        if self.realtime_worker_active:
            self.realtime_pending = True
            return
        points, density = self.realtime_points, self.realtime_density
        if points is None or density is None:
            return
        self.realtime_pending = False
        self.realtime_generation += 1
        token = self.realtime_generation
        width, height = max(320, self.preview.winfo_width()), max(180, self.preview.winfo_height())
        camera, target = self.camera_values()
        settings = self.realtime_settings()
        interactive = time.monotonic() < self.realtime_interacting_until
        settings.update(self.adaptive_preview_profile(int(settings["preview_width_cap"]),
                                                      self.realtime_quality, interactive,
                                                      bool(settings.get("high_detail", False))))
        self.realtime_worker_active = True
        self.realtime_last_launch = time.monotonic()

        def render() -> None:
            started = time.perf_counter()
            try:
                image = self._render_realtime_frame(width, height, camera, target, settings, points, density)
                while self.realtime_results.full():
                    try:
                        self.realtime_results.get_nowait()
                    except queue.Empty:
                        break
                self.realtime_results.put((token, image, (time.perf_counter() - started) * 1000.0, interactive))
            finally:
                self.realtime_worker_active = False

        threading.Thread(target=render, name="RIOptiX-realtime-frame", daemon=True).start()

    def begin_camera_drag(self, event, mode: str) -> None:
        if self.mode == "render": return
        if self.mode == "preview": self.cancel_native_preview()
        self.drag_mode, self.drag_origin = mode, (event.x, event.y)
        self.drag_camera, self.drag_target = self.camera_values()
        self.preview.focus_set()
        self.mark_preview_interaction()
        self.request_realtime_preview(immediate=True)

    def begin_blender_drag(self, event) -> None:
        # Tk modifier bits: Shift=0x0001, Control=0x0004.
        mode = "pan" if event.state & 0x0001 else "dolly" if event.state & 0x0004 else "orbit"
        self.begin_camera_drag(event, mode)

    def interactive_camera_changed(self) -> None:
        self.camera_override = True
        self.record_camera_sample()
        self.mark_preview_interaction()
        self.request_realtime_preview()

    def drag_camera_view(self, event) -> None:
        if not self.drag_mode: return
        dx, dy = event.x - self.drag_origin[0], event.y - self.drag_origin[1]
        camera, target = self.drag_camera, self.drag_target
        offset = tuple(camera[i] - target[i] for i in range(3)); radius = math.sqrt(sum(v*v for v in offset)) or 1.0
        forward, right, up = self.camera_local_basis(
            tuple(target[i] - camera[i] for i in range(3)), self.cam_roll_var.get())
        if self.drag_mode == "orbit":
            # A slower angular response makes dense galaxy structure much
            # easier to inspect without a one-pixel movement becoming a jump.
            yaw = -dx * .0032
            moved_offset = self._rotate_vector(offset, up, yaw)
            pitch_axis = self._rotate_vector(right, up, yaw)
            moved_offset = self._rotate_vector(moved_offset, pitch_axis, dy * .0032)
            moved = tuple(target[index] + moved_offset[index] for index in range(3))
            moved_forward = self._norm(tuple(-value for value in moved_offset))
            transported_right = self._norm(pitch_axis)
            self.cam_roll_var.set(self.camera_roll_from_basis(moved_forward, transported_right))
            self.set_camera_values(moved, target, False)
        elif self.drag_mode == "pan":
            scale = radius * .0009
            shift = tuple((-dx*right[i] + dy*up[i]) * scale for i in range(3))
            self.set_camera_values(tuple(camera[i]+shift[i] for i in range(3)), tuple(target[i]+shift[i] for i in range(3)), False)
        else:
            factor = math.exp(dy * .0045)
            moved = tuple(target[i] + offset[i] * factor for i in range(3))
            self.set_camera_values(moved, target, False)
        self.interactive_camera_changed()

    def end_camera_drag(self, _event=None) -> None:
        if self.drag_mode: self.drag_mode = None; self.request_realtime_preview(immediate=True)

    def zoom_camera(self, event, forced_delta: int | None = None) -> None:
        if self.mode == "render": return
        if self.mode == "preview": self.cancel_native_preview()
        delta = forced_delta if forced_delta is not None else getattr(event, "delta", 0)
        camera, target = self.camera_values(); factor = .84 if delta > 0 else 1.19
        moved = tuple(target[i] + (camera[i] - target[i]) * factor for i in range(3))
        self.set_camera_values(moved, target, False)
        self.interactive_camera_changed()

    def camera_keypress(self, event) -> None:
        if self.mode == "render":
            return
        key = event.keysym.lower()
        if key == "space" and key not in self.keyboard_pressed:
            self.keyboard_pressed.add(key)
            self.toggle_timeline_playback()
            return
        if key in {"w", "a", "s", "d", "q", "e", "up", "down", "left", "right",
                   "shift_l", "shift_r", "control_l", "control_r", "z", "c"}:
            self.keyboard_pressed.add(key)

    def camera_keyrelease(self, event) -> None:
        self.keyboard_pressed.discard(event.keysym.lower())

    def poll_keyboard_camera(self) -> None:
        """Feed keyboard state into the same local-frame flight model as XInput."""
        if self.closing:
            return
        now = time.monotonic()
        dt = min(.05, max(.001, now - self.keyboard_last_poll))
        self.keyboard_last_poll = now
        keys = self.keyboard_pressed
        if keys and self.mode != "render" and not self.gamepad_hud_open and not self.position_menu_open:
            axis = lambda positive, negative: float(any(k in keys for k in positive)) - float(any(k in keys for k in negative))
            look_x = axis(("right",), ("left",))
            look_y = axis(("up",), ("down",))
            move_x = axis(("d",), ("a",))
            move_y = axis(("w",), ("s",))
            vertical = axis(("shift_l", "shift_r"), ("control_l", "control_r"))
            roll = axis(("e",), ("q",))
            self.apply_camera_motion(look_x, look_y, move_x, move_y, vertical, roll, dt,
                                     look_boost="z" in keys, move_boost="c" in keys)
        self.root.after(min(16, self.preview_refresh_ms()), self.poll_keyboard_camera)

    def initialize_gamepad(self) -> None:
        for library in ("xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll"):
            try:
                self.gamepad_dll = ctypes.WinDLL(library)
                self.gamepad_dll.XInputGetState.argtypes = (ctypes.c_ulong, ctypes.POINTER(XInputState))
                self.gamepad_dll.XInputGetState.restype = ctypes.c_ulong
                if hasattr(self.gamepad_dll, "XInputSetState"):
                    self.gamepad_dll.XInputSetState.argtypes = (ctypes.c_ulong, ctypes.POINTER(XInputVibration))
                    self.gamepad_dll.XInputSetState.restype = ctypes.c_ulong
                return
            except (OSError, AttributeError):
                self.gamepad_dll = None

    @staticmethod
    def gamepad_axis(value: int, deadzone: int = 7000) -> float:
        magnitude = abs(int(value))
        if magnitude <= deadzone:
            return 0.0
        return math.copysign(min(1.0, (magnitude - deadzone) / (32767 - deadzone)), value)

    @staticmethod
    def gamepad_stick(raw_x: int, raw_y: int, deadzone: float = .21,
                      response_curve: float = 1.45) -> tuple[float, float]:
        """Radial deadzone keeps direction exact and maps push magnitude to speed."""
        x = max(-1.0, min(1.0, int(raw_x) / 32767.0))
        y = max(-1.0, min(1.0, int(raw_y) / 32767.0))
        raw_magnitude = math.hypot(x, y)
        magnitude = min(1.0, raw_magnitude)
        dead = max(0.0, min(.8, float(deadzone)))
        if magnitude <= dead:
            return 0.0, 0.0
        response = ((magnitude - dead) / (1.0 - dead)) ** max(.5, min(3.0, float(response_curve)))
        direction_magnitude = max(raw_magnitude, 1e-9)
        return x / direction_magnitude * response, y / direction_magnitude * response

    def binding_code(self, action: str) -> int:
        defaults = {"snapshot": "A", "record": "Y", "save": "X", "recall": "B",
                    "hud": "菜单", "fullscreen": "视图", "roll_left": "LB", "roll_right": "RB"}
        name = self.binding_vars[action].get()
        return BUTTON_CODES.get(name, BUTTON_CODES[defaults[action]])

    @staticmethod
    def gamepad_roll_axis(buttons: int, roll_left: int, roll_right: int) -> float:
        """Resolve roll from the composed mask, including remapped triggers."""
        if roll_left == roll_right:
            # Defensive runtime recovery for a stale/corrupt controller.json.
            # The settings loader also repairs the UI, but this guarantees the
            # physical Xbox shoulders always remain usable in the same session.
            roll_left, roll_right = XINPUT_LB, XINPUT_RB
        return ((1.0 if buttons & roll_right else 0.0) -
                (1.0 if buttons & roll_left else 0.0))

    @staticmethod
    def gamepad_stick_boost_buttons(swapped: bool) -> tuple[int, int]:
        """Return physical click buttons for (look, move) after stick swap."""
        return (XINPUT_R3, XINPUT_L3) if swapped else (XINPUT_L3, XINPUT_R3)

    @staticmethod
    def wrap_camera_roll(value: float) -> float:
        """Keep shoulder-button rolling cyclic instead of sticking at 180 degrees."""
        wrapped = (float(value) + 180.0) % 360.0 - 180.0
        return 180.0 if abs(wrapped + 180.0) < 1e-9 and value > 0 else wrapped

    @staticmethod
    def trigger_value(raw_value: int, deadzone: float) -> float:
        value = max(0.0, min(1.0, int(raw_value) / 255.0))
        dead = max(0.0, min(.8, float(deadzone)))
        return 0.0 if value <= dead else (value - dead) / (1.0 - dead)

    def set_gamepad_vibration(self, strength: float) -> None:
        if self.gamepad_dll is None or not hasattr(self.gamepad_dll, "XInputSetState"):
            return
        motor = max(0, min(65535, int(65535 * strength)))
        vibration = XInputVibration(motor, motor)
        try:
            self.gamepad_dll.XInputSetState(0, ctypes.byref(vibration))
        except (OSError, AttributeError):
            pass

    def pulse_gamepad(self, duration_ms: int = 75) -> None:
        if not self.gamepad_vibration_var.get() or not self.gamepad_connected:
            return
        if self.gamepad_vibration_timer:
            self.root.after_cancel(self.gamepad_vibration_timer)
        self.set_gamepad_vibration(max(0.0, min(1.0, self.gamepad_vibration_strength_var.get())))
        self.gamepad_vibration_timer = self.root.after(duration_ms, self.stop_gamepad_vibration)

    def stop_gamepad_vibration(self) -> None:
        self.gamepad_vibration_timer = None
        self.set_gamepad_vibration(0.0)

    def poll_gamepad(self) -> None:
        if self.closing:
            return
        delay = min(16, self.preview_refresh_ms())
        if not self.gamepad_enabled_var.get() or self.gamepad_dll is None:
            if hasattr(self, "gamepad_status"):
                self.gamepad_status.configure(text="XINPUT · 已关闭" if self.gamepad_dll else "XINPUT · 不可用")
            self.root.after(250, self.poll_gamepad)
            return
        state = XInputState()
        connected = self.gamepad_dll.XInputGetState(0, ctypes.byref(state)) == 0
        if connected != self.gamepad_connected:
            self.gamepad_connected = connected
            self.gamepad_status.configure(text="XINPUT · 已连接" if connected else "XINPUT · 等待连接",
                                          fg="#55d7ff" if connected else "#7187a4")
        if not connected:
            self.gamepad_buttons = 0
            self.root.after(250, self.poll_gamepad)
            return
        now = time.monotonic()
        dt = min(.05, max(.001, now - self.gamepad_last_poll))
        self.gamepad_last_poll = now
        pad = state.Gamepad
        buttons = int(pad.wButtons)
        if pad.bLeftTrigger >= 140: buttons |= XINPUT_LT_VIRTUAL
        if pad.bRightTrigger >= 140: buttons |= XINPUT_RT_VIRTUAL
        pressed = buttons & ~self.gamepad_buttons
        released = self.gamepad_buttons & ~buttons
        self.handle_gamepad_buttons(pressed, released, buttons, now)
        if not self.gamepad_hud_open and not self.position_menu_open and self.mode != "render":
            self.apply_gamepad_camera(pad, dt, buttons)
        if self.path_recording:
            self.record_camera_sample()
        self.gamepad_buttons = buttons
        self.root.after(delay, self.poll_gamepad)

    def handle_gamepad_buttons(self, pressed: int, released: int, buttons: int, now: float) -> None:
        snapshot = self.binding_code("snapshot")
        record = self.binding_code("record")
        save = self.binding_code("save")
        recall = self.binding_code("recall")
        if pressed & self.binding_code("fullscreen"):
            self.fullscreen_preview_var.set(not self.fullscreen_preview_var.get())
            self.apply_preview_fullscreen()
            self.pulse_gamepad()
        if pressed & self.binding_code("hud"):
            self.position_menu_open = False
            self.gamepad_hud_open = not self.gamepad_hud_open
            self.gamepad_hud_editing = False
            self.pulse_gamepad()
            self.draw_gamepad_overlay()
            return
        repeated_pressed = pressed | self.gamepad_dpad_repeat(pressed, buttons, now)
        if self.position_menu_open:
            changed = False
            if repeated_pressed & XINPUT_DPAD_UP:
                self.position_menu_index = max(0, self.position_menu_index - 1)
                changed = True
            if repeated_pressed & XINPUT_DPAD_DOWN:
                self.position_menu_index = min(max(0, len(self.saved_positions) - 1), self.position_menu_index + 1)
                changed = True
            if pressed & snapshot and self.saved_positions:
                self.restore_saved_position(self.position_menu_index)
                self.position_menu_open = False
                self.pulse_gamepad()
                changed = True
            if pressed & recall:
                self.position_menu_open = False
                changed = True
            if changed:
                self.draw_gamepad_overlay()
            return
        if self.gamepad_hud_open:
            if repeated_pressed:
                self.handle_hud_buttons(repeated_pressed)
            return
        if pressed & snapshot:
            self.export_gamepad_snapshot()
            self.pulse_gamepad()
        if pressed & save:
            self.save_current_position()
            self.pulse_gamepad()
        if pressed & record:
            self.toggle_path_recording()
            self.pulse_gamepad()
        if pressed & recall:
            self.gamepad_b_pressed_at = now
            self.gamepad_b_menu_opened = False
        if buttons & recall and self.gamepad_b_pressed_at and not self.gamepad_b_menu_opened:
            if now - self.gamepad_b_pressed_at >= .65:
                self.gamepad_b_menu_opened = True
                self.position_menu_open = True
                self.position_menu_index = max(0, len(self.saved_positions) - 1)
                self.draw_gamepad_overlay()
        if released & recall:
            if not self.gamepad_b_menu_opened:
                self.restore_previous_position()
            self.gamepad_b_pressed_at = 0.0

    def gamepad_dpad_repeat(self, pressed: int, buttons: int, now: float) -> int:
        """Return held D-pad directions after a short delay, like a game UI.

        The first value change still happens on the physical edge in
        ``pressed``.  A hold begins repeating after 330 ms, then accelerates
        from roughly 11 to 25 changes per second without accumulating events
        after the direction is released.
        """
        dpad_mask = XINPUT_DPAD_UP | XINPUT_DPAD_DOWN | XINPUT_DPAD_LEFT | XINPUT_DPAD_RIGHT
        held = buttons & dpad_mask
        edge = pressed & dpad_mask
        if not held:
            self.gamepad_dpad_repeat_mask = 0
            self.gamepad_dpad_repeat_started = 0.0
            self.gamepad_dpad_repeat_last = 0.0
            return 0
        if edge or held != self.gamepad_dpad_repeat_mask:
            self.gamepad_dpad_repeat_mask = held
            self.gamepad_dpad_repeat_started = now
            self.gamepad_dpad_repeat_last = now
            return 0
        held_for = now - self.gamepad_dpad_repeat_started
        if held_for < .33:
            return 0
        interval = .09 if held_for < 1.0 else (.06 if held_for < 2.0 else .04)
        if now - self.gamepad_dpad_repeat_last < interval:
            return 0
        self.gamepad_dpad_repeat_last = now
        return held

    def hud_items(self) -> list[tuple[str, tk.Variable, object]]:
        items: list[tuple[str, tk.Variable, object]] = [
            ("场景", self.scene_mode_var,
             (self.localized_option("暗物质宇宙网"), self.localized_option("程序化星系"))),
            ("渲染后端", self.backend_var, ("optix", "cuda")),
            ("渲染模式", self.mode_var, (self.localized_option("连续结构"), self.localized_option("离散粒子"))),
            ("ISO", self.iso_var, (1.0, 400.0, 1.0)),
            ("可视距离", self.view_var, (100.0, 5000.0, 50.0)),
            ("不透明度", self.opacity_var, (.01, 1.0, .02)),
            ("辉光强度", self.bloom_strength_var, (0.0, 2.0, .05)),
            ("辉光半径", self.bloom_radius_var, (0.0, 2.0, .05)),
            ("结构点大小", self.struct_var, (.2, 6.0, .1)),
            ("采样率", self.sample_var, (.01, 1.0, .01)),
            ("FOV", self.cam_fov_var, (20.0, 110.0, 1.0)),
            ("视角灵敏度", self.gamepad_look_sensitivity_var, (.2, 3.0, .05)),
            ("移动灵敏度", self.gamepad_move_sensitivity_var, (.2, 3.0, .05)),
            ("左摇杆死区", self.gamepad_left_deadzone_var, (0.0, .45, .01)),
            ("右摇杆死区", self.gamepad_right_deadzone_var, (0.0, .45, .01)),
            ("扳机死区", self.gamepad_trigger_deadzone_var, (0.0, .40, .01)),
            ("响应曲线", self.gamepad_response_curve_var, (.60, 3.0, .05)),
            ("视角加速度", self.gamepad_look_acceleration_var, (0.0, 2.0, .05)),
            ("移动加速度", self.gamepad_move_acceleration_var, (0.0, 2.0, .05)),
            ("L3 视角加速", self.gamepad_look_boost_var, (1.0, 4.0, .1)),
            ("R3 移动加速", self.gamepad_move_boost_var, (1.0, 4.0, .1)),
            ("全屏分辨率", self.fullscreen_resolution_var,
             (self.localized_option("桌面原生"), "1280x720", "1920x1080", "2560x1440", "3840x2160")),
            ("预览刷新率", self.preview_refresh_rate_var, (30, 60, 75, 90, 120, 144, 165, 240)),
            ("启用震动", self.gamepad_vibration_var, (False, True)),
            ("震动强度", self.gamepad_vibration_strength_var, (0.0, 1.0, .05)),
            ("全屏预览", self.fullscreen_preview_var, (False, True)),
        ]
        if self.is_galaxy_mode():
            galaxy_items: list[tuple[str, tk.Variable, object]] = [
                ("星系半径", self.galaxy_radius_var, (5000.0, 30000.0, 100.0)),
                ("核球半径", self.galaxy_core_var, (500.0, 15000.0, 100.0)),
                ("角偏移", self.galaxy_angular_offset_var, (.0001, .0012, .00002)),
                ("内偏心率", self.galaxy_inner_ecc_var, (.4, 1.5, .01)),
                ("外偏心率", self.galaxy_outer_ecc_var, (.4, 1.5, .01)),
                ("椭圆扰动数", self.galaxy_disturbances_var, (0.0, 6.0, 1.0)),
                ("扰动衰减", self.galaxy_damping_var, (0.0, 120.0, 1.0)),
                ("盘面厚度", self.galaxy_thickness_var, (20.0, 1200.0, 10.0)),
                ("旋臂数量", self.galaxy_arms_var, (1.0, 6.0, 1.0)),
                ("旋臂倾角", self.galaxy_pitch_var, (5.0, 35.0, .5)),
                ("旋臂强度", self.galaxy_arm_strength_var, (0.0, 1.0, .01)),
                ("介质细节倍率", self.galaxy_sample_multiplier_var, (.25, 4.0, .25)),
                ("基础温度", self.galaxy_temperature_var, (1000.0, 10000.0, 100.0)),
                ("暗物质", self.galaxy_dark_matter_var, (False, True)),
                ("密度波速度", self.galaxy_pattern_var, (-.10, .10, .002)),
                ("恒星轨道速度", self.galaxy_orbit_speed_var, (0.0, 4.0, .1)),
                ("动态旋转", self.galaxy_animate_var, (False, True)),
            ]
            items[3:3] = galaxy_items
        return items

    def handle_hud_buttons(self, pressed: int) -> None:
        if not pressed:
            return
        items = self.hud_items()
        label, variable, specification = items[self.gamepad_hud_index]
        is_numeric = len(specification) == 3 and all(isinstance(item, (int, float)) for item in specification)
        value_changed = False
        if self.gamepad_hud_editing and not is_numeric:
            options = list(specification)
            current = variable.get()
            index = options.index(current) if current in options else 0
            if pressed & XINPUT_DPAD_UP:
                index = (index - 1) % len(options)
                value_changed = True
            if pressed & XINPUT_DPAD_DOWN:
                index = (index + 1) % len(options)
                value_changed = True
            if value_changed:
                variable.set(options[index])
            if pressed & self.binding_code("snapshot"): self.gamepad_hud_editing = False
            if pressed & self.binding_code("recall"): self.gamepad_hud_editing = False
        else:
            if pressed & XINPUT_DPAD_UP:
                self.gamepad_hud_index = (self.gamepad_hud_index - 1) % len(items)
            if pressed & XINPUT_DPAD_DOWN:
                self.gamepad_hud_index = (self.gamepad_hud_index + 1) % len(items)
            if is_numeric and pressed & (XINPUT_DPAD_LEFT | XINPUT_DPAD_RIGHT):
                low, high, step = specification
                direction = -1 if pressed & XINPUT_DPAD_LEFT else 1
                variable.set(max(low, min(high, float(variable.get()) + direction * step)))
                value_changed = True
                dynamic_key = next((key for key, candidate in self.dynamic_visual_variables()
                                    if candidate is variable), None)
                if dynamic_key:
                    self.dynamic_visual_overrides.add(dynamic_key)
                self.request_realtime_preview()
            elif not is_numeric and pressed & self.binding_code("snapshot"):
                self.gamepad_hud_editing = True
            if pressed & self.binding_code("recall"):
                self.gamepad_hud_open = False
                self.gamepad_hud_editing = False
        if label == "全屏预览" and value_changed:
            self.apply_preview_fullscreen()
        if value_changed and variable is self.scene_mode_var:
            self.gamepad_hud_editing = False
            self.on_scene_mode_changed()
        elif value_changed and variable in (
                self.galaxy_radius_var, self.galaxy_core_var, self.galaxy_angular_offset_var,
                self.galaxy_inner_ecc_var, self.galaxy_outer_ecc_var,
                self.galaxy_disturbances_var, self.galaxy_damping_var,
                self.galaxy_dark_matter_var, self.galaxy_temperature_var,
                self.galaxy_timestep_var, self.galaxy_dust_size_var,
                self.galaxy_thickness_var, self.galaxy_arms_var,
                self.galaxy_pitch_var, self.galaxy_arm_strength_var,
                self.galaxy_sample_multiplier_var,
                self.galaxy_stars_var, self.galaxy_gas_var, self.galaxy_dust_var,
                self.galaxy_hii_var):
            self.regenerate_galaxy()
        elif value_changed and variable is self.galaxy_animate_var:
            self.toggle_galaxy_animation()
        self.draw_gamepad_overlay()

    def apply_gamepad_camera(self, pad: XInputGamepad, dt: float,
                             buttons: int | None = None) -> None:
        curve = self.gamepad_response_curve_var.get()
        lx, ly = self.gamepad_stick(pad.sThumbLX, pad.sThumbLY,
                                    self.gamepad_left_deadzone_var.get(), curve)
        rx, ry = self.gamepad_stick(pad.sThumbRX, pad.sThumbRY,
                                    self.gamepad_right_deadzone_var.get(), curve)
        if self.gamepad_swap_sticks_var.get():
            lx, ly, rx, ry = rx, ry, lx, ly
        trigger_deadzone = self.gamepad_trigger_deadzone_var.get()
        vertical = (self.trigger_value(pad.bRightTrigger, trigger_deadzone) -
                    self.trigger_value(pad.bLeftTrigger, trigger_deadzone))
        if buttons is None:
            buttons = int(pad.wButtons)
            if pad.bLeftTrigger >= 140: buttons |= XINPUT_LT_VIRTUAL
            if pad.bRightTrigger >= 140: buttons |= XINPUT_RT_VIRTUAL
        roll_axis = self.gamepad_roll_axis(
            buttons, self.binding_code("roll_left"), self.binding_code("roll_right"))
        look_click, move_click = self.gamepad_stick_boost_buttons(
            bool(self.gamepad_swap_sticks_var.get()))
        self.apply_camera_motion(lx, ly, rx, ry, vertical, roll_axis, dt,
                                 look_boost=bool(buttons & look_click),
                                 move_boost=bool(buttons & move_click))

    def apply_camera_motion(self, look_x: float, look_y: float,
                            move_x: float, move_y: float, vertical: float,
                            roll_axis: float, dt: float, *,
                            look_boost: bool = False, move_boost: bool = False) -> None:
        """Apply one controller-independent six-degree-of-freedom camera step.

        Mouse-free keyboard flight and XInput both use this function, which
        guarantees that movement, elevation, roll and looking are evaluated in
        the camera's current rolled frame rather than in world coordinates.
        """
        if self.gamepad_invert_x_var.get():
            look_x = -look_x
        if self.gamepad_invert_y_var.get():
            look_y = -look_y
        if max(abs(look_x), abs(look_y), abs(move_x), abs(move_y),
               abs(vertical), abs(roll_axis)) < .015:
            return
        if self.mode == "preview":
            self.cancel_native_preview()
        camera, target = self.camera_values()
        forward = self._norm(tuple(target[index] - camera[index] for index in range(3)))
        look_distance = max(.1, math.sqrt(sum((target[index] - camera[index]) ** 2 for index in range(3))))
        look_push = min(1.0, math.hypot(look_x, look_y))
        move_push = min(1.0, math.sqrt(move_x * move_x + move_y * move_y + vertical * vertical))
        look_sensitivity = max(.2, min(3.0, self.gamepad_look_sensitivity_var.get()))
        look_sensitivity *= 1.0 + max(0.0, self.gamepad_look_acceleration_var.get()) * look_push * look_push
        move_sensitivity = max(.2, min(3.0, self.gamepad_move_sensitivity_var.get()))
        move_sensitivity *= 1.0 + max(0.0, self.gamepad_move_acceleration_var.get()) * move_push * move_push
        if look_boost:
            look_sensitivity *= max(1.0, min(4.0, self.gamepad_look_boost_var.get()))
        if move_boost:
            move_sensitivity *= max(1.0, min(4.0, self.gamepad_move_boost_var.get()))
        current_roll = self.wrap_camera_roll(
            self.cam_roll_var.get() + roll_axis * 58.0 * look_sensitivity * dt)
        forward, right, up = self.camera_local_basis(forward, current_roll)
        yaw_angle = -look_x * 1.55 * look_sensitivity * dt
        pitch_angle = -look_y * 1.35 * look_sensitivity * dt
        # Transport the complete camera frame around its own up/right axes.
        # Reconstructing from forward + unchanged Euler roll here would snap
        # the frame back toward world Y after every stick sample.
        forward = self._norm(self._rotate_vector(forward, up, yaw_angle))
        right = self._norm(self._rotate_vector(right, up, yaw_angle))
        forward = self._norm(self._rotate_vector(forward, right, pitch_angle))
        up = self._norm(self._cross(right, forward))
        right = self._norm(self._cross(forward, up))
        current_roll = self.camera_roll_from_basis(forward, right)
        move_speed = max(.5, min(80.0, look_distance * .48)) * move_sensitivity * dt
        shift = tuple((forward[index] * move_y + right[index] * move_x + up[index] * vertical) * move_speed
                      for index in range(3))
        moved_camera = tuple(camera[index] + shift[index] for index in range(3))
        moved_target = tuple(moved_camera[index] + forward[index] * look_distance for index in range(3))
        self.cam_roll_var.set(current_roll)
        self.set_camera_values(moved_camera, moved_target, False)
        self.interactive_camera_changed()

    def save_current_position(self) -> None:
        camera, target = self.camera_values()
        self.saved_positions.append({"camera": camera, "target": target, "fov": self.cam_fov_var.get(),
                                     "roll": self.cam_roll_var.get()})
        self.saved_positions = self.saved_positions[-5:]
        self.saved_recall_index = len(self.saved_positions) - 1
        self.show_render_state(f"位置已保存 · {len(self.saved_positions)}/5", "#55d7ff")
        self.root.after(1300, lambda: self.state.place_forget() if self.mode == "idle" else None)

    def restore_saved_position(self, index: int) -> None:
        if not self.saved_positions:
            return
        index = max(0, min(len(self.saved_positions) - 1, index))
        saved = self.saved_positions[index]
        self.cam_fov_var.set(float(saved["fov"]))
        self.cam_roll_var.set(float(saved["roll"]))
        self.set_camera_values(saved["camera"], saved["target"], False)
        self.saved_recall_index = index - 1 if index > 0 else len(self.saved_positions) - 1
        self.interactive_camera_changed()

    def restore_previous_position(self) -> None:
        if not self.saved_positions:
            return
        if self.saved_recall_index < 0:
            self.saved_recall_index = len(self.saved_positions) - 1
        self.restore_saved_position(self.saved_recall_index)

    def apply_preview_fullscreen(self) -> None:
        enabled = bool(self.fullscreen_preview_var.get())
        resolution = self.fullscreen_resolution_var.get()
        if enabled and re.fullmatch(r"\d+x\d+", resolution):
            width, height = map(int, resolution.split("x"))
            self.root.geometry(f"{width}x{height}+0+0")
        self.root.attributes("-fullscreen", enabled)
        if enabled:
            self.side_shell.pack_forget()
            self.timeline_panel.pack_forget(); self.progress_panel.pack_forget(); self.bottom_panel.pack_forget()
            (self.gpu_surface if self.gpu_preview is not None else self.preview).focus_set()
        else:
            self.side_shell.pack(side="right", fill="y")
            self.timeline_panel.pack(fill="x")
            self.progress_panel.pack(fill="x")
            self.bottom_panel.pack(fill="x")
        self.request_realtime_preview(immediate=True)

    def native_preview_resolution(self) -> str:
        value = self.fullscreen_resolution_var.get()
        if self.fullscreen_preview_var.get() and re.fullmatch(r"\d+x\d+", value):
            return value
        return "1280x720"

    def realtime_preview_width_cap(self) -> int:
        value = self.fullscreen_resolution_var.get()
        width = int(value.split("x", 1)[0]) if re.fullmatch(r"\d+x\d+", value) else 1920
        return {1280: 720, 1920: 1080, 2560: 1280, 3840: 1440}.get(width, 1080)

    def preview_refresh_ms(self) -> int:
        try:
            rate = max(30, min(240, int(self.preview_refresh_rate_var.get())))
        except (tk.TclError, ValueError):
            rate = 120
        return max(4, round(1000 / rate))

    def render_gpu_controller_panel(self, title: str, subtitle: str, rows: list[tuple[str, str]],
                                    selected: int = -1, editing: bool = False,
                                    footer: str = "A  确认   ·   B  返回", accent: str = "#55d7ff") -> None:
        """Draw the native-WGL controller menu as a compact sci-fi instrument panel."""
        self.gpu_controller_overlay.configure(highlightbackground=accent)
        self.gpu_controller_title.configure(text=title)
        self.gpu_controller_mode.configure(text=subtitle, fg=accent)
        self.gpu_controller_accent.configure(bg=accent)
        self.gpu_controller_footer.configure(text=footer)
        if not rows:
            rows = [("—", "还没有保存的位置" if self.language_var.get() != "English" else "NO SAVED POSITIONS")]
        signature = tuple(label for label, _value in rows)
        if signature != self.gpu_controller_row_signature:
            for child in self.gpu_controller_rows.winfo_children():
                child.destroy()
            self.gpu_controller_row_widgets.clear()
            for label, _value in rows:
                row = tk.Frame(self.gpu_controller_rows, bg="#07101a",
                               highlightbackground="#14283a", highlightthickness=1)
                row.pack(fill="x", pady=1)
                rail = tk.Frame(row, bg="#173047", width=3)
                rail.pack(side="left", fill="y")
                name = tk.Label(row, text=label, anchor="w", width=18, fg="#829ab4",
                                bg="#07101a", font=("Microsoft YaHei UI", 9), padx=9, pady=3)
                name.pack(side="left")
                value_label = tk.Label(row, text="", anchor="e", fg="#55d7ff", bg="#07101a",
                                       font=("Consolas", 9, "bold"), padx=9, pady=3)
                value_label.pack(side="right", fill="x", expand=True)
                self.gpu_controller_row_widgets.append((row, rail, name, value_label))
            self.gpu_controller_row_signature = signature
        for index, (label, value) in enumerate(rows):
            active = index == selected
            row_bg = "#102b42" if active else "#07101a"
            border = accent if active else "#14283a"
            row, rail, name, value_label = self.gpu_controller_row_widgets[index]
            row.configure(bg=row_bg, highlightbackground=border)
            rail.configure(bg="#ff9500" if active else "#173047")
            name.configure(text=label, fg="#d6e7f7" if active else "#829ab4", bg=row_bg,
                           font=("Microsoft YaHei UI", 9, "bold" if active else "normal"))
            edit_marker = "  ◀  EDIT  ▶" if active and editing else ""
            value_label.configure(text=f"{value}{edit_marker}", fg="#ffb13b" if active else "#55d7ff",
                                  bg=row_bg)

    def draw_gamepad_overlay(self) -> None:
        if not hasattr(self, "preview"):
            return
        gpu_surface_active = self.gpu_preview is not None and self.gpu_surface.winfo_ismapped()
        desired_mode = "hud" if self.gamepad_hud_open else "positions" if self.position_menu_open else None
        if not gpu_surface_active or desired_mode is None:
            self.preview.delete("controller_overlay")
        elif self.preview.find_withtag("controller_overlay"):
            # Clear a CPU fallback menu once when switching to the native WGL
            # panel, never once per held controller-repeat event.
            self.preview.delete("controller_overlay")
        if (not gpu_surface_active or desired_mode is None) and self.gpu_controller_panel_mode is not None:
            self.gpu_controller_overlay.place_forget()
            self.gpu_controller_panel_mode = None
        width, height = self.preview.winfo_width(), self.preview.winfo_height()
        if self.gamepad_hud_open:
            items = self.hud_items()
            if gpu_surface_active:
                rows = []
                for index, (label, variable, _spec) in enumerate(items):
                    value = variable.get()
                    if isinstance(value, float):
                        value = f"{value:.2f}".rstrip("0").rstrip(".")
                    rows.append((self.translate_text(label), str(value)))
                self.render_gpu_controller_panel(
                    "RIOptiX // CONTROL HUD",
                    "CAMERA-LOCAL  ·  GPU LIVE  ·  6DOF",
                    rows, self.gamepad_hud_index, self.gamepad_hud_editing,
                    "十字键 选择/调整   ·   A 确认   ·   B 返回" if self.language_var.get() != "English"
                    else "D-PAD SELECT/ADJUST   ·   A ACCEPT   ·   B BACK",
                    "#55d7ff",
                )
                if self.gpu_controller_panel_mode != "hud" or not self.gpu_controller_overlay.winfo_ismapped():
                    self.gpu_controller_overlay.place(relx=1.0, x=-24, y=70, anchor="ne")
                    self.gpu_controller_overlay.lift()
                    self.gpu_controller_panel_mode = "hud"
                return
            panel_width = min(410, max(320, width // 3))
            left, top, right = width - panel_width - 24, 70, width - 24
            row_height = max(22, min(34, (height - top - 88) // max(1, len(items))))
            bottom = min(height - 24, top + 54 + len(items) * row_height)
            self.preview.create_rectangle(left, top, right, bottom, fill="#07101a", outline="#2d526f",
                                          width=2, stipple="gray75", tags="controller_overlay")
            self.preview.create_text(left + 18, top + 18, anchor="nw", text="RIOptiX  ·  HUD",
                                     fill="#ffad33", font=("Consolas", 13, "bold"), tags="controller_overlay")
            for index, (label, variable, _spec) in enumerate(items):
                y = top + 58 + index * row_height
                if index == self.gamepad_hud_index:
                    self.preview.create_rectangle(left + 10, y - 5, right - 10, y + row_height - 8, fill="#153048",
                                                  outline="#55d7ff", tags="controller_overlay")
                value = variable.get()
                if isinstance(value, float): value = f"{value:.2f}".rstrip("0").rstrip(".")
                marker = "  ◀ EDIT ▶" if index == self.gamepad_hud_index and self.gamepad_hud_editing else ""
                self.preview.create_text(left + 20, y + 9, anchor="w", text=self.translate_text(label), fill="#9ab3ce",
                                         font=("Microsoft YaHei UI", 9 if row_height < 30 else 10), tags="controller_overlay")
                self.preview.create_text(right - 20, y + 9, anchor="e", text=f"{value}{marker}", fill="#ffb13b",
                                         font=("Consolas", 9 if row_height < 30 else 10), tags="controller_overlay")
        elif self.position_menu_open:
            if gpu_surface_active:
                rows = []
                for index, saved in enumerate(self.saved_positions):
                    camera = saved["camera"]
                    rows.append((f"SLOT {index + 1:02d}",
                                 f"X {camera[0]:.0f}   Y {camera[1]:.0f}   Z {camera[2]:.0f}"))
                self.render_gpu_controller_panel(
                    "RIOptiX // POSITION MEMORY",
                    "5-SLOT  ·  CAMERA-LOCAL NAVIGATION",
                    rows, self.position_menu_index if rows else -1, False,
                    "A  前往位置   ·   B  退出" if self.language_var.get() != "English" else "A  GO TO POSITION   ·   B  EXIT",
                    "#ff9500",
                )
                if self.gpu_controller_panel_mode != "positions" or not self.gpu_controller_overlay.winfo_ismapped():
                    self.gpu_controller_overlay.place(relx=.5, rely=.5, anchor="center")
                    self.gpu_controller_overlay.lift()
                    self.gpu_controller_panel_mode = "positions"
                return
            left, top, right = max(30, width // 2 - 260), max(60, height // 2 - 150), min(width - 30, width // 2 + 260)
            bottom = top + 95 + max(1, len(self.saved_positions)) * 42
            self.preview.create_rectangle(left, top, right, bottom, fill="#07101a", outline="#ff9500",
                                          width=2, stipple="gray75", tags="controller_overlay")
            self.preview.create_text(left + 22, top + 20, anchor="nw", text="已保存位置  ·  A 确认 / B 退出",
                                     fill="#ffb13b", font=("Microsoft YaHei UI", 12, "bold"), tags="controller_overlay")
            if not self.saved_positions:
                self.preview.create_text((left + right) // 2, top + 78, text="还没有保存的位置", fill="#7187a4",
                                         font=("Microsoft YaHei UI", 11), tags="controller_overlay")
            for index, saved in enumerate(self.saved_positions):
                camera = saved["camera"]
                y = top + 75 + index * 42
                prefix = "▶" if index == self.position_menu_index else " "
                self.preview.create_text(left + 24, y, anchor="w",
                                         text=f"{prefix} {index + 1}   X {camera[0]:.0f}   Y {camera[1]:.0f}   Z {camera[2]:.0f}",
                                         fill="#55d7ff" if index == self.position_menu_index else "#9ab3ce",
                                         font=("Consolas", 11, "bold"), tags="controller_overlay")
        self.preview.tag_raise("controller_overlay")

    def export_gamepad_snapshot(self) -> None:
        image = self.current_preview_image()
        if image is None:
            return
        camera, _target = self.camera_values()
        folder = Path(self.export_dir_var.get()) if self.export_dir_var.get().strip() else Path.home() / "Pictures" / "RIOptiX"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        name = f"RIOptiX_x{camera[0]:.0f}_y{camera[1]:.0f}_z{camera[2]:.0f}_{stamp}.png"
        destination = folder / name
        try:
            image.save(destination, format="PNG")
            self.export_dir_var.set(str(folder))
            self.show_render_state(f"PNG 已保存 · {name}", "#77e6a0")
            self.root.after(1800, lambda: self.state.place_forget() if self.mode == "idle" else None)
        except OSError as exc:
            messagebox.showerror("导出失败", str(exc))

    def visual_record_values(self) -> dict[str, object]:
        return {
            "fov": self.cam_fov_var.get(), "roll": self.cam_roll_var.get(), "iso": self.iso_var.get(),
            "ptsize": self.point_var.get(), "structsize": self.struct_var.get(), "dark": self.dark_var.get(),
            "floor": self.floor_var.get(), "opacity": self.opacity_var.get(), "viewrange": self.view_var.get(),
            "glowsharp": self.glow_sharpness_var.get(), "farglow": self.far_glow_var.get(),
            "bloomstrength": self.bloom_strength_var.get(), "bloomradius": self.bloom_radius_var.get(),
            "bloomthreshold": self.bloom_threshold_var.get(), "highlightcompression": self.highlight_compression_var.get(),
            "sharpen": self.sharpen_var.get(), "sharpenradius": self.sharpen_radius_var.get(),
            "sample": self.sample_var.get(), "delta_cutoff": self.delta_var.get(),
            "mode": 1 if self.canonical_option(self.mode_var.get()) == "连续结构" else 0,
            "color": "|".join(color for _position, color in sorted(self.colormap)),
            "colorpos": "|".join(f"{position:.6g}" for position, _color in sorted(self.colormap)),
        }

    def record_camera_sample(self, force: bool = False) -> None:
        if not self.path_recording:
            return
        elapsed = max(0.0, time.monotonic() - self.path_record_started)
        if not force and self.path_record_last_sample >= 0 and elapsed - self.path_record_last_sample < .08:
            return
        camera, target = self.camera_values()
        sample: dict[str, object] = {"time": elapsed, "x": camera[0], "y": camera[1], "z": camera[2],
                                     "tx": target[0], "ty": target[1], "tz": target[2]}
        sample.update(self.visual_record_values())
        self.recorded_path.append(sample)
        self.path_record_last_sample = elapsed

    def toggle_path_recording(self) -> None:
        if not self.path_recording:
            self.path_recording = True
            self.path_record_started = time.monotonic()
            self.path_record_last_sample = -1.0
            self.recorded_path = []
            self.record_camera_sample(force=True)
            self.show_render_state("路径录制中 · Y 结束", "#ff5e8a")
        else:
            self.record_camera_sample(force=True)
            self.path_recording = False
            self.save_recorded_path()

    def save_recorded_path(self) -> None:
        if not self.recorded_path:
            return
        duration_seconds = max(1.0 / max(1, self.fps_var.get()), float(self.recorded_path[-1]["time"]))
        if len(self.recorded_path) == 1:
            duplicate = dict(self.recorded_path[0]); duplicate["time"] = duration_seconds
            self.recorded_path.append(duplicate)
        try:
            fields, source_rows, _numeric = self.load_effective_table(self.write_effective_csv())
            base = dict(source_rows[0])
        except (OSError, ValueError, KeyError):
            fields, base = ["frame"], {}
        required = {"frame", "dur", "x", "y", "z", "tx", "ty", "tz"}
        for sample in self.recorded_path:
            required.update(sample.keys())
        required.discard("time")
        for field in sorted(required):
            if field not in fields: fields.append(field)
        rows = []
        for sample in self.recorded_path:
            row = dict(base)
            row.update({key: value for key, value in sample.items() if key != "time"})
            row["frame"] = f"{float(sample['time']) * max(1, self.fps_var.get()):.6f}"
            row["dur"] = f"{duration_seconds:.6f}"
            rows.append(row)
        RECORDED_PATHS.mkdir(parents=True, exist_ok=True)
        destination = RECORDED_PATHS / f"RIOptiX_path_{time.strftime('%Y%m%d_%H%M%S')}.csv"
        with destination.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
            writer.writeheader(); writer.writerows(rows)
        self.csv_path = destination
        self.csv_var.set(str(destination))
        self.record_mode_var.set(self.localized_option("关键帧文件"))
        self.load_frame_range()
        self.show_render_state(f"路径已保存 · {destination.name}", "#77e6a0")
        self.root.after(2600, lambda: self.state.place_forget() if self.mode == "idle" else None)

    def reset_timeline(self) -> None:
        self.timeline_playing=False; self.path_play_btn.configure(text="▶")
        self.frame_var.set(int(round(self.timeline_slider.low))); self.camera_override=False; self.read_current_camera(False); self.schedule_preview()

    def on_timeline_changed(self) -> None:
        self.camera_override=False; self.read_current_camera(False); self.schedule_preview()

    def toggle_timeline_playback(self) -> None:
        self.timeline_playing = not self.timeline_playing; self.path_play_btn.configure(text="❚❚" if self.timeline_playing else "▶")
        if self.timeline_playing: self.advance_timeline()
        elif self.timeline_timer: self.root.after_cancel(self.timeline_timer); self.timeline_timer=None

    def advance_timeline(self) -> None:
        if not self.timeline_playing or self.closing: return
        low, high = self.timeline_slider.low, self.timeline_slider.high
        refresh_rate = max(30, min(120, int(self.preview_refresh_rate_var.get())))
        duration_seconds = self.video_duration_seconds(False) or self.csv_duration_seconds or 30.0
        value = float(self.frame_var.get()) + max(1.0, (high-low)/(duration_seconds*refresh_rate))
        if value >= high: value=low
        self.frame_var.set(int(round(value))); self.camera_override=False; self.read_current_camera(False)
        self.mark_preview_interaction(); self.schedule_preview()
        self.timeline_timer = self.root.after(self.preview_refresh_ms(), self.advance_timeline)

    @staticmethod
    def _hex_rgb(value: str) -> tuple[int, int, int]:
        value=value.lstrip("#"); return tuple(int(value[index:index+2],16) for index in (0,2,4))

    def draw_color_bar(self) -> None:
        if not hasattr(self,"color_bar"): return
        self.color_bar.delete("all"); width=max(2,self.color_bar.winfo_width()); height=max(1,self.color_bar.winfo_height())
        anchors=sorted(self.colormap)
        for x in range(width):
            t=x/max(1,width-1); left,right=anchors[0],anchors[-1]
            for index in range(len(anchors)-1):
                if t<=anchors[index+1][0]: left,right=anchors[index],anchors[index+1]; break
            u=max(0.0,min(1.0,(t-left[0])/max(1e-9,right[0]-left[0]))); a=self._hex_rgb(left[1]); b=self._hex_rgb(right[1])
            color="#%02x%02x%02x"%tuple(round(a[i]+(b[i]-a[i])*u) for i in range(3)); self.color_bar.create_line(x,0,x,height,fill=color)

    def render_color_anchors(self) -> None:
        if not hasattr(self,"color_anchor_frame"): return
        for child in self.color_anchor_frame.winfo_children(): child.destroy()
        self.colormap.sort(key=lambda item:item[0])
        for index,(position,color) in enumerate(self.colormap):
            row=tk.Frame(self.color_anchor_frame,bg="#0d1622");row.pack(fill="x",pady=1)
            tk.Button(row,bg=color,activebackground=color,width=4,relief="flat",command=lambda i=index:self.choose_anchor_color(i)).pack(side="left")
            variable=tk.DoubleVar(value=position);entry=ttk.Entry(row,textvariable=variable,width=9);entry.pack(side="left",padx=5)
            entry.bind("<Return>",lambda _event,i=index,v=variable:self.set_anchor_position(i,v));entry.bind("<FocusOut>",lambda _event,i=index,v=variable:self.set_anchor_position(i,v))
            tk.Label(row,text=f"{position*100:.1f}%",fg="#7187a4",bg="#0d1622",width=8,font=("Consolas",8)).pack(side="left")
            ttk.Button(row,text="×",width=3,command=lambda i=index:self.delete_color_anchor(i),state="disabled" if len(self.colormap)<=2 else "normal").pack(side="right")
        self.draw_color_bar()

    def choose_anchor_color(self,index:int)->None:
        chosen=colorchooser.askcolor(self.colormap[index][1],title="选择颜色锚点")[1]
        if chosen:self.colormap[index]=(self.colormap[index][0],chosen.lower());self.render_color_anchors();self.schedule_preview()

    def set_anchor_position(self,index:int,variable:tk.DoubleVar)->None:
        try: position=max(0.0,min(1.0,float(variable.get())))
        except (ValueError,tk.TclError): return
        self.colormap[index]=(position,self.colormap[index][1]);self.render_color_anchors();self.schedule_preview()

    def add_color_anchor(self)->None:
        if len(self.colormap)>=8:return
        anchors=sorted(self.colormap); gap=max(range(len(anchors)-1),key=lambda i:anchors[i+1][0]-anchors[i][0]); position=(anchors[gap][0]+anchors[gap+1][0])/2
        self.colormap.append((position,"#56a8d6"));self.render_color_anchors();self.schedule_preview()

    def delete_color_anchor(self,index:int)->None:
        if len(self.colormap)<=2:return
        self.colormap.pop(index);self.render_color_anchors();self.schedule_preview()

    def on_record_mode_changed(self,_event=None)->None:
        mode=self.canonical_option(self.record_mode_var.get()); self.camera_override=mode=="自由操作"
        if mode=="关键帧文件": self.load_frame_range()
        else:
            end=max(1,int(round((self.video_duration_seconds(False) or 30.0)*max(1,self.fps_var.get()))));self.timeline_slider.low=0;self.timeline_slider.high=end;self.timeline_slider.step=max(1,end/1000);self.frame_var.set(0);self.timeline_slider.draw()
        self.sync_paths(); self.start_btn.configure(state="normal" if self.can_start_render() else "disabled")
        self.remember_current_session(); self.schedule_preview()

    def generate_mode_csv(self) -> Path:
        mode=self.canonical_option(self.record_mode_var.get())
        if mode=="关键帧文件":
            if not self.csv_path:
                raise ValueError("关键帧模式尚未选择相机 CSV。")
            return self.csv_path
        WORK.mkdir(parents=True,exist_ok=True); duration_seconds=self.video_duration_seconds(False) or 30.0; fps=max(1,self.fps_var.get()); end=max(1,int(round(duration_seconds*fps)))
        fields=["frame","x","y","z","tx","ty","tz","roll","fov","iso","halox","haloy","haloz","dur","r0","rmid","rgod","turns","th0"]
        rows=[]; halo=(self.halo_x_var.get(),self.halo_y_var.get(),self.halo_z_var.get())
        if mode=="自由操作" and len(self.free_keyframes)>=2:
            low,high=self.free_keyframes[0]["frame"],self.free_keyframes[-1]["frame"]
            span=max(1e-9,high-low)
            for captured in self.free_keyframes:
                row=dict(captured);row["frame"]=round((captured["frame"]-low)/span*end);row.update({"halox":halo[0],"haloy":halo[1],"haloz":halo[2],"dur":duration_seconds,"r0":self.path_r0_var.get(),"rmid":self.path_rmid_var.get(),"rgod":self.path_rgod_var.get(),"turns":self.path_turns_var.get(),"th0":self.path_phase_var.get()});rows.append(row)
            with MODE_CSV.open("w",encoding="utf-8",newline="") as target_file:
                writer=csv.DictWriter(target_file,fieldnames=fields,lineterminator="\n");writer.writeheader();writer.writerows(rows)
            return MODE_CSV
        samples=1 if mode=="自由操作" else 20
        for index in range(samples+1):
            t=index/max(1,samples)
            if mode=="自由操作": camera,target=self.camera_values(); fov=self.cam_fov_var.get()
            else:
                r0,rmid,rgod=self.path_r0_var.get(),self.path_rmid_var.get(),self.path_rgod_var.get()
                if t<.30:r=r0
                elif t<.70:r=r0+(rmid-r0)*self._smooth(.30,.70,t)
                else:r=rmid+(rgod-rmid)*self._smooth(.70,1.0,t)
                # Begin the retreat while the final orbit is already slowing,
                # then hold azimuth fixed so the camera exits directly instead
                # of wobbling between a stopped orbit and rapid pull-back.
                angle=math.radians(self.path_phase_var.get())+self.path_turns_var.get()*2*math.pi*self._smooth(0,.74,t)
                phi=1.3+(0.955-1.3)*self._smooth(0,.90,t); blend=self._smooth(.35,.95,t)
                target=tuple(halo[i]+((125.0,125.0,125.0)[i]-halo[i])*blend for i in range(3))
                direction=(math.sin(phi)*math.cos(angle),math.sin(phi)*math.sin(angle),math.cos(phi))
                camera=tuple(target[i]+direction[i]*r for i in range(3)); fov=self.cam_fov_var.get()+(45-self.cam_fov_var.get())*self._smooth(.6,1,t)
            rows.append({"frame":round(t*end),"x":camera[0],"y":camera[1],"z":camera[2],"tx":target[0],"ty":target[1],"tz":target[2],"roll":self.cam_roll_var.get(),"fov":fov,"iso":self.iso_var.get(),"halox":halo[0],"haloy":halo[1],"haloz":halo[2],"dur":duration_seconds,"r0":self.path_r0_var.get(),"rmid":self.path_rmid_var.get(),"rgod":self.path_rgod_var.get(),"turns":self.path_turns_var.get(),"th0":self.path_phase_var.get()})
        with MODE_CSV.open("w",encoding="utf-8",newline="") as target_file:
            writer=csv.DictWriter(target_file,fieldnames=fields,lineterminator="\n");writer.writeheader();writer.writerows(rows)
        return MODE_CSV

    def append(self, line: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line.rstrip() + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def show_render_state(self, text: str, color: str) -> None:
        self.state.configure(text=f"●  {text}", fg=color)
        self.state.place(relx=.5, y=12, anchor="n")

    @staticmethod
    def load_session_history() -> list[dict[str, str]]:
        try:
            values = json.loads(SESSION_HISTORY.read_text(encoding="utf-8-sig"))
            if isinstance(values, list):
                return [item for item in values if isinstance(item, dict)][:12]
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass
        return []

    @staticmethod
    def validate_camera_csv(path: Path) -> None:
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as source:
                reader = csv.DictReader(source)
                fields = {_normal.strip().lower() for _normal in (reader.fieldnames or [])}
                rows = []
                for row in reader:
                    rows.append(row)
                    if len(rows) >= 2:
                        break
        except OSError as exc:
            raise ValueError(f"无法读取相机 CSV：{exc}") from exc
        missing = {"frame", "x", "y", "z"} - fields
        if missing:
            raise ValueError("相机 CSV 缺少列：" + ", ".join(sorted(missing)))
        if len(rows) < 2:
            raise ValueError("相机 CSV 至少需要两个关键帧。")

    def remember_session(self, mode: str, csv_path: str, data_path: str, output_path: str) -> None:
        entry = {"mode": mode, "csv": csv_path, "data": data_path, "output": output_path,
                 "used": time.strftime("%Y-%m-%d %H:%M")}
        history = [item for item in self.load_session_history()
                   if not (item.get("mode") == mode and item.get("csv", "") == csv_path and
                           item.get("data", "") == data_path and item.get("output", "") == output_path)]
        history.insert(0, entry)
        WORK.mkdir(parents=True, exist_ok=True)
        building = SESSION_HISTORY.with_suffix(".json.building")
        building.write_text(json.dumps(history[:12], ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(building, SESSION_HISTORY)

    def apply_session_selection(self, mode: str, csv_path: str, data_path: str,
                                output_path: str, refresh: bool) -> None:
        self.stop(silent=True)
        self.invalidate_preview_cache(reload_particles=True)
        self.record_mode_var.set(self.localized_option(mode))
        self.camera_override = mode == "自由操作"
        self.csv_var.set(csv_path if mode == "关键帧文件" else "")
        self.data_var.set(data_path)
        self.output_var.set(output_path)
        self.sync_paths()
        if mode != "关键帧文件":
            end = max(1, int(round((self.video_duration_seconds(False) or 30.0) * max(1, self.fps_var.get()))))
            self.frame_var.set(0); self.timeline_slider.low = 0; self.timeline_slider.high = end
            self.timeline_slider.step = max(1, end / 1000); self.timeline_slider.draw()
        if refresh:
            if self.csv_path:
                self.load_frame_range(); self.load_panel_from_csv(); self.read_current_camera(False)
            self.start_btn.configure(state="normal" if self.can_start_render() else "disabled")
            self.play_btn.configure(state="normal" if self.output_path and self.output_path.exists() else "disabled")
            self.request_realtime_preview(immediate=True)

    def show_startup_data_picker(self) -> bool:
        """Startup asks only for particle data; CSV/output remain optional later."""
        dialog = tk.Toplevel(self.root)
        dialog.title("RIOptiX · 选择粒子数据")
        dialog.geometry("760x430")
        dialog.resizable(False, False)
        dialog.configure(bg="#07101a")
        dialog.transient(self.root)
        dialog.grab_set(); dialog.lift(); dialog.focus_force()
        selected = {"ok": False}

        recent_data: list[str] = []
        for item in self.load_session_history():
            value = str(item.get("data", "")).strip()
            if value and value not in recent_data:
                recent_data.append(value)
        recent_labels = [f"{Path(value).name}  ·  {value}" for value in recent_data]
        recent_var = tk.StringVar(value="")
        data_var = tk.StringVar(value="")
        scene_var = tk.StringVar(value="dark_matter")
        star_count_var = tk.StringVar(value=f"{self.galaxy_stars_var.get():,}")

        card = tk.Frame(dialog, bg="#0d1622", highlightbackground="#263951", highlightthickness=1)
        card.pack(fill="both", expand=True, padx=22, pady=22)
        tk.Label(card, text="选择场景", bg="#0d1622", fg="#dce9f7",
                 font=("Microsoft YaHei UI", 17, "bold")).pack(anchor="w", padx=20, pady=(17, 2))
        tk.Label(card, text="宇宙网需要粒子数据；程序化星系可直接生成并进入自由游览。",
                 bg="#0d1622", fg="#7187a4", font=("Microsoft YaHei UI", 9)).pack(
                     anchor="w", padx=20, pady=(0, 13))

        form = tk.Frame(card, bg="#0d1622"); form.pack(fill="x", padx=20)
        scene_row = tk.Frame(form, bg="#0d1622"); scene_row.pack(fill="x", pady=4)
        tk.Label(scene_row, text="场景模式", width=11, anchor="w", bg="#0d1622",
                 fg="#8192b0").pack(side="left")
        ttk.Radiobutton(scene_row, text="暗物质宇宙网", variable=scene_var,
                        value="dark_matter").pack(side="left")
        ttk.Radiobutton(scene_row, text="程序化星系", variable=scene_var,
                        value="galaxy").pack(side="left", padx=(12, 0))
        tk.Label(scene_row, text="密度波 · 高斯盘 · GPU 动态",
                 bg="#0d1622", fg="#55d7ff", font=("Consolas", 8)).pack(side="right")

        star_row = tk.Frame(form, bg="#0d1622"); star_row.pack(fill="x", pady=4)
        tk.Label(star_row, text="恒星数量", width=11, anchor="w", bg="#0d1622",
                 fg="#8192b0").pack(side="left")
        star_box = ttk.Combobox(
            star_row, textvariable=star_count_var,
            values=("100,000", "250,000", "400,000", "800,000", "1,200,000", "1,500,000"),
            state="disabled", width=20)
        star_box.pack(side="left")
        tk.Label(star_row, text="可输入 1,000–2,000,000 · 这是恒星总数",
                 bg="#0d1622", fg="#58718e", font=("Microsoft YaHei UI", 8)).pack(
                     side="left", padx=(10, 0))
        recent_box = None
        if recent_labels:
            recent_row = tk.Frame(form, bg="#0d1622"); recent_row.pack(fill="x", pady=4)
            tk.Label(recent_row, text="最近数据", width=11, anchor="w", bg="#0d1622",
                     fg="#8192b0").pack(side="left")
            recent_box = ttk.Combobox(recent_row, textvariable=recent_var, values=recent_labels,
                                      state="readonly", width=66)
            recent_box.pack(side="left", fill="x", expand=True)
            recent_box.bind("<<ComboboxSelected>>", lambda _event: data_var.set(
                recent_data[recent_labels.index(recent_var.get())]))

        data_row = tk.Frame(form, bg="#0d1622"); data_row.pack(fill="x", pady=4)
        tk.Label(data_row, text="粒子数据", width=11, anchor="w", bg="#0d1622",
                 fg="#8192b0").pack(side="left")
        data_entry = ttk.Entry(data_row, textvariable=data_var, width=58)
        data_entry.pack(side="left", fill="x", expand=True)

        def browse_data() -> None:
            value = filedialog.askopenfilename(
                parent=dialog, title="选择粒子数据",
                filetypes=[("支持的粒子数据", "*.bin *.h5 *.hdf5 *.fit *.fits *.csv *.tsv *.dat *.txt"),
                           ("HDF5", "*.h5 *.hdf5"), ("FITS", "*.fit *.fits"),
                           ("文本表格", "*.csv *.tsv *.dat *.txt"), ("RIOptiX BIN", "*.bin"),
                           ("所有文件", "*.*")])
            if value:
                data_var.set(value)

        data_button = ttk.Button(data_row, text="选择…", width=8, command=browse_data)
        data_button.pack(side="left", padx=(7, 0))
        status = tk.Label(card, text="", bg="#0d1622", fg="#ff6b7a", anchor="w",
                          font=("Microsoft YaHei UI", 9))
        status.pack(fill="x", padx=20, pady=(9, 0))

        def confirm() -> None:
            data_text = data_var.get().strip()
            try:
                output_text = self.output_var.get().strip() or str(DEFAULT_OUTPUT)
                Path(output_text).parent.mkdir(parents=True, exist_ok=True)
                if scene_var.get() == "galaxy":
                    try:
                        star_count = int(star_count_var.get().replace(",", "").strip())
                    except ValueError as exc:
                        raise ValueError("恒星数量必须是整数。") from exc
                    if not 1_000 <= star_count <= 2_000_000:
                        raise ValueError("恒星数量必须在 1,000 到 2,000,000 之间。")
                    self.galaxy_stars_var.set(star_count)
                    self.scene_mode_var.set(self.localized_option("程序化星系"))
                    self.record_mode_var.set(self.localized_option("自由操作"))
                    self.csv_var.set(""); self.data_var.set(""); self.output_var.set(output_text)
                    self.sync_paths()
                    status.configure(text="程序化星系已就绪，不需要外部数据。", fg="#55d7ff")
                else:
                    if not data_text:
                        raise ValueError("请选择粒子数据文件。")
                    schema = inspect_particle_source(Path(data_text))
                    self.scene_mode_var.set(self.localized_option("暗物质宇宙网"))
                    self.apply_session_selection("自由操作", "", data_text, output_text, refresh=False)
                    self.remember_session("自由操作", "", data_text, output_text)
                    status.configure(text=f"已识别：{schema.description}", fg="#55d7ff")
                selected["ok"] = True
                dialog.destroy()
            except (OSError, ValueError, ParticleImportError) as exc:
                status.configure(text=str(exc), fg="#ff6b7a")

        def update_scene_fields(*_args) -> None:
            enabled = scene_var.get() == "dark_matter"
            data_entry.configure(state="normal" if enabled else "disabled")
            data_button.configure(state="normal" if enabled else "disabled")
            star_box.configure(state="disabled" if enabled else "normal")
            if recent_box is not None:
                recent_box.configure(state="readonly" if enabled else "disabled")
            status.configure(text="" if enabled else "程序化生成 · 不需要数据文件", fg="#55d7ff")

        scene_var.trace_add("write", update_scene_fields)
        update_scene_fields()
        buttons = tk.Frame(card, bg="#0d1622"); buttons.pack(fill="x", padx=20, pady=(8, 16))
        ttk.Button(buttons, text="进入 RIOptiX", style="Accent.TButton", command=confirm).pack(side="right")
        ttk.Button(buttons, text="取消", command=dialog.destroy).pack(side="right", padx=8)
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        dialog.wait_window()
        return bool(selected["ok"])

    def show_session_picker(self, startup: bool = False) -> bool:
        if startup:
            return self.show_startup_data_picker()
        dialog = tk.Toplevel(self.root)
        dialog.title("RIOptiX · 选择本次会话")
        dialog.geometry("820x430")
        dialog.resizable(False, False)
        dialog.configure(bg="#07101a")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.lift()
        dialog.focus_force()
        selected = {"ok": False}
        history = self.load_session_history()
        labels = [f"{item.get('used', '')}  ·  {item.get('mode', '')}  ·  {Path(item.get('data', '')).name}"
                  for item in history]
        mode_var = tk.StringVar(value=self.localized_option(self.canonical_option(self.record_mode_var.get()) or "自由操作"))
        csv_var = tk.StringVar(value=self.csv_var.get())
        data_var = tk.StringVar(value=self.data_var.get())
        output_var = tk.StringVar(value=self.output_var.get())
        history_var = tk.StringVar(value="")
        card = tk.Frame(dialog, bg="#0d1622", highlightbackground="#263951", highlightthickness=1)
        card.pack(fill="both", expand=True, padx=22, pady=22)
        tk.Label(card, text="选择本次渲染会话", bg="#0d1622", fg="#dce9f7",
                 font=("Microsoft YaHei UI", 17, "bold")).pack(anchor="w", padx=20, pady=(17, 2))
        tk.Label(card, text="不会自动载入默认 CSV、粒子数据或输出路径；可新选文件，也可恢复最近记录。",
                 bg="#0d1622", fg="#7187a4", font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=20, pady=(0, 13))

        form = tk.Frame(card, bg="#0d1622"); form.pack(fill="x", padx=20)
        def labelled_row(label: str) -> tk.Frame:
            row = tk.Frame(form, bg="#0d1622"); row.pack(fill="x", pady=4)
            tk.Label(row, text=label, width=13, anchor="w", bg="#0d1622", fg="#8192b0").pack(side="left")
            return row
        history_row = labelled_row("最近历史")
        history_box = ttk.Combobox(history_row, textvariable=history_var, values=labels,
                                   state="readonly", width=70)
        history_box.pack(side="left", fill="x", expand=True)
        mode_row = labelled_row("路径模式")
        mode_box = ttk.Combobox(mode_row, textvariable=mode_var,
                                values=tuple(self.localized_option(value) for value in ("自由操作", "关键帧文件", "预设路径")),
                                state="readonly", width=22)
        mode_box.pack(side="left")
        csv_row = labelled_row("相机路径 CSV")
        csv_entry = ttk.Entry(csv_row, textvariable=csv_var, width=65); csv_entry.pack(side="left", fill="x", expand=True)
        data_row = labelled_row("粒子数据")
        ttk.Entry(data_row, textvariable=data_var, width=65).pack(side="left", fill="x", expand=True)
        output_row = labelled_row("视频保存")
        ttk.Entry(output_row, textvariable=output_var, width=65).pack(side="left", fill="x", expand=True)

        def browse_csv() -> None:
            value = filedialog.askopenfilename(parent=dialog, title="选择相机关键帧 CSV",
                                               filetypes=[("CSV 文件", "*.csv"), ("所有文件", "*.*")])
            if value: csv_var.set(value)
        csv_button = ttk.Button(csv_row, text="选择…", width=8, command=browse_csv)
        csv_button.pack(side="left", padx=(7, 0))
        def browse_data() -> None:
            value = filedialog.askopenfilename(
                parent=dialog, title="选择粒子数据",
                filetypes=[("支持的粒子数据", "*.bin *.h5 *.hdf5 *.fit *.fits *.csv *.tsv *.dat *.txt"),
                           ("HDF5", "*.h5 *.hdf5"), ("FITS", "*.fit *.fits"),
                           ("文本表格", "*.csv *.tsv *.dat *.txt"), ("RIOptiX BIN", "*.bin"),
                           ("所有文件", "*.*")])
            if value: data_var.set(value)
        ttk.Button(data_row, text="选择…", width=8, command=browse_data).pack(side="left", padx=(7, 0))
        def browse_output() -> None:
            value = filedialog.asksaveasfilename(parent=dialog, title="选择视频保存位置",
                                                 defaultextension=".mp4", filetypes=[("MP4 视频", "*.mp4")])
            if value: output_var.set(value)
        ttk.Button(output_row, text="选择…", width=8, command=browse_output).pack(side="left", padx=(7, 0))

        status = tk.Label(card, text="", bg="#0d1622", fg="#ff6b7a", anchor="w",
                          font=("Microsoft YaHei UI", 9))
        status.pack(fill="x", padx=20, pady=(9, 0))
        def update_csv_state(_event=None) -> None:
            required = self.canonical_option(mode_var.get()) == "关键帧文件"
            csv_entry.configure(state="normal" if required else "disabled")
            csv_button.configure(state="normal" if required else "disabled")
        mode_box.bind("<<ComboboxSelected>>", update_csv_state)
        update_csv_state()
        def restore_history(_event=None) -> None:
            try:
                item = history[labels.index(history_var.get())]
            except (ValueError, IndexError):
                return
            mode_var.set(self.localized_option(item.get("mode", "自由操作")))
            csv_var.set(item.get("csv", "")); data_var.set(item.get("data", "")); output_var.set(item.get("output", ""))
            update_csv_state()
        history_box.bind("<<ComboboxSelected>>", restore_history)
        def confirm() -> None:
            mode = self.canonical_option(mode_var.get())
            csv_text, data_text, output_text = csv_var.get().strip(), data_var.get().strip(), output_var.get().strip()
            try:
                if mode == "关键帧文件":
                    if not csv_text: raise ValueError("关键帧模式必须选择相机 CSV。")
                    self.validate_camera_csv(Path(csv_text))
                if not data_text: raise ValueError("请选择粒子数据文件。")
                schema = inspect_particle_source(Path(data_text))
                if not output_text: raise ValueError("请选择视频保存路径。")
                output = Path(output_text)
                if output.suffix.lower() != ".mp4":
                    output = output.with_suffix(".mp4"); output_text = str(output)
                status.configure(text=f"已识别：{schema.description}", fg="#55d7ff")
                self.apply_session_selection(mode, csv_text, data_text, output_text, refresh=not startup)
                self.remember_session(mode, csv_text if mode == "关键帧文件" else "", data_text, output_text)
                selected["ok"] = True
                dialog.destroy()
            except (OSError, ValueError, ParticleImportError) as exc:
                status.configure(text=str(exc), fg="#ff6b7a")
        buttons = tk.Frame(card, bg="#0d1622"); buttons.pack(fill="x", padx=20, pady=(8, 16))
        ttk.Button(buttons, text="进入 RIOptiX", style="Accent.TButton", command=confirm).pack(side="right")
        ttk.Button(buttons, text="取消", command=dialog.destroy).pack(side="right", padx=8)
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        dialog.wait_window()
        return bool(selected["ok"])

    def choose_csv(self) -> None:
        selected = filedialog.askopenfilename(title="选择相机关键帧 CSV", filetypes=[("CSV 文件", "*.csv"), ("所有文件", "*.*")])
        if not selected:
            return
        try:
            self.validate_camera_csv(Path(selected))
        except (OSError, ValueError) as exc:
            messagebox.showerror("相机 CSV 无效", str(exc)); return
        self.stop(silent=True)
        self.invalidate_preview_cache(reload_particles=True)
        self.record_mode_var.set(self.localized_option("关键帧文件"))
        self.csv_path = Path(selected); self.csv_var.set(str(self.csv_path))
        self.load_frame_range()
        self.load_panel_from_csv()
        self.read_current_camera(False)
        self.remember_current_session()
        self.request_realtime_preview(immediate=True)

    def choose_data(self) -> None:
        selected = filedialog.askopenfilename(
            title="选择粒子数据",
            filetypes=[("支持的粒子数据", "*.bin *.h5 *.hdf5 *.fit *.fits *.csv *.tsv *.dat *.txt"),
                       ("HDF5", "*.h5 *.hdf5"), ("FITS", "*.fit *.fits"),
                       ("文本表格", "*.csv *.tsv *.dat *.txt"), ("RIOptiX BIN", "*.bin"),
                       ("所有文件", "*.*")])
        if selected:
            try:
                schema = inspect_particle_source(Path(selected))
            except (OSError, ParticleImportError) as exc:
                messagebox.showerror("粒子数据无法识别", str(exc)); return
            self.stop(silent=True)
            self.data_var.set(selected); self.sync_paths()
            self.invalidate_preview_cache(reload_particles=True)
            self.append(f"粒子表头识别成功：{schema.description}")
            self.remember_current_session()
            self.request_realtime_preview(immediate=True)

    def choose_output(self) -> None:
        selected = filedialog.asksaveasfilename(title="选择视频保存位置", defaultextension=".mp4", filetypes=[("MP4 视频", "*.mp4"), ("所有文件", "*.*")])
        if selected:
            self.output_var.set(selected); self.sync_paths(); self.remember_current_session()
            self.play_btn.configure(state="normal" if Path(selected).exists() else "disabled")

    def play_output(self) -> None:
        """Open the finished MP4 in the user's default Windows video player."""
        self.sync_paths()
        if not self.output_path or not self.output_path.exists():
            messagebox.showinfo("还没有成片", "请先完成视频渲染。")
            self.play_btn.configure(state="disabled")
            return
        try:
            os.startfile(str(self.output_path))
        except OSError as exc:
            messagebox.showerror("无法播放", f"Windows 无法打开这个视频：\n{exc}")

    def choose_export_dir(self) -> bool:
        selected = filedialog.askdirectory(title="选择进度帧图片保存目录",
                                           initialdir=self.export_dir_var.get())
        if not selected:
            return False
        self.export_dir_var.set(selected)
        return True

    def toggle_frame_export(self) -> None:
        if self.export_frames_var.get() and not self.choose_export_dir():
            self.export_frames_var.set(False)

    def export_current_frame(self) -> None:
        image = self.current_preview_image()
        if image is None:
            messagebox.showinfo("还没有画面", "请先预览或开始渲染，生成当前帧后再导出。")
            return
        selected = filedialog.asksaveasfilename(
            title="导出当前帧", initialdir=self.export_dir_var.get(),
            initialfile=f"infinite_voyage_frame_{self.frame_var.get():06d}.png",
            defaultextension=".png", filetypes=[("PNG 图片", "*.png"), ("TIFF 图片", "*.tif;*.tiff")])
        if not selected:
            return
        destination = Path(selected)
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            image.save(destination)
            self.export_dir_var.set(str(destination.parent))
        except OSError as exc:
            messagebox.showerror("导出失败", str(exc))

    def current_preview_image(self) -> Image.Image | None:
        """Capture the visible GPU framebuffer or return the native/CPU frame."""
        if self.preview_kind == "realtime" and self.gpu_preview is not None:
            try:
                captured = self.gpu_preview.capture()
                if captured is not None:
                    return captured
            except (GpuPreviewError, OSError):
                pass
        return self.preview_source

    def sync_paths(self) -> None:
        csv_text, data_text, output_text = (self.csv_var.get().strip(), self.data_var.get().strip(), self.output_var.get().strip())
        self.csv_path = Path(csv_text) if csv_text else None
        self.data_path = Path(data_text) if data_text else None
        self.output_path = Path(output_text) if output_text else None

    def invalidate_preview_cache(self, reload_particles: bool = False) -> None:
        """Discard only generated preview state after session inputs change."""
        for generated in (PREVIEW, PREVIEW_NEXT, PREVIEW_CSV, EFFECTIVE_CSV):
            try:
                generated.unlink(missing_ok=True)
            except OSError:
                pass
        self.preview_mtime = 0
        self.preview_source = None
        self.preview_kind = "realtime"
        if reload_particles:
            self.camera_lod_key = None
            self.camera_lod_points = np.empty((0, 3), dtype=np.float32)
            self.camera_lod_focuses = np.empty((0, 3), dtype=np.float32)
            self.realtime_source = None
            self.realtime_points = self.realtime_density = None
            self.realtime_log_reference = None
            self.realtime_density_mean = 1.0
            self.realtime_source_count = 0

    def camera_source_ready(self) -> bool:
        return self.canonical_option(self.record_mode_var.get()) != "关键帧文件" or bool(self.csv_path)

    def can_start_render(self) -> bool:
        # The procedural galaxy is a realtime touring scene.  Native OptiX
        # video rendering remains deliberately disabled until its component
        # material buffer is supported by the offline backend; current-frame
        # PNG export is available directly from the GPU preview.
        if self.is_galaxy_mode():
            return False
        return bool(self.data_path and self.output_path and self.camera_source_ready())

    def remember_current_session(self) -> None:
        self.sync_paths()
        if not self.data_path or not self.output_path:
            return
        mode = self.canonical_option(self.record_mode_var.get())
        if mode == "关键帧文件" and not self.csv_path:
            return
        self.remember_session(mode, str(self.csv_path or ""), str(self.data_path), str(self.output_path))

    def video_duration_seconds(self, show_error: bool = False) -> float | None:
        try:
            value = float(self.duration_var.get().strip())
            if not (value > 0.0 and value <= 86400.0):
                raise ValueError
            return value
        except (ValueError, tk.TclError):
            if show_error:
                messagebox.showerror("时长无效", "视频时长必须是大于 0、且不超过 86400 的秒数。")
            return None

    def update_timing_summary(self) -> None:
        seconds = self.video_duration_seconds(False)
        if seconds is None:
            self.frame_count_label.configure(text="请输入有效时长", fg="#ff6b7a")
            return
        frames = max(1, int(round(seconds * self.fps_var.get())))
        self.frame_count_label.configure(text=f"{frames:,} 帧", fg="#55d7ff")

    def load_frame_range(self) -> None:
        try:
            with Path(self.csv_var.get()).open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            frames = [float(row["frame"]) for row in rows if row.get("frame")]
            if frames:
                self.csv_frame_start, self.csv_frame_end = min(frames), max(frames)
                durations = []
                for row in rows:
                    try:
                        value = float(row.get("dur", ""))
                        if value > 0:
                            durations.append(value)
                    except (TypeError, ValueError):
                        pass
                if durations:
                    self.csv_duration_seconds = durations[0]
                else:
                    reference_fps = 120.0
                    for row in rows:
                        try:
                            candidate = float(row.get("fps", ""))
                            if candidate > 0:
                                reference_fps = candidate
                                break
                        except (TypeError, ValueError):
                            pass
                    self.csv_duration_seconds = max(1.0 / reference_fps,
                                                    (self.csv_frame_end - self.csv_frame_start) / reference_fps)
                shown = f"{self.csv_duration_seconds:.6f}".rstrip("0").rstrip(".")
                self.duration_var.set(shown)
                self.frame_var.set(int(round(self.csv_frame_start)))
                self.timeline_slider.low = self.csv_frame_start
                self.timeline_slider.high = max(self.csv_frame_start + 1.0, self.csv_frame_end)
                self.timeline_slider.step = max(1.0, (self.csv_frame_end - self.csv_frame_start) / 1440.0)
                self.timeline_slider.draw()
                self.update_timing_summary()
        except (OSError, ValueError, KeyError):
            pass

    def schedule_preview(self) -> None:
        if not self.auto_preview_var.get() or self.mode == "render" or self.closing:
            return
        if (self.preview_kind == "realtime" and self.gpu_preview is not None and
                self._gpu_preview_allowed()):
            # GPU realtime reads all visual values as uniforms every frame.
            # Do not restart or re-place the WGL child when a slider/curve is
            # edited; simply make sure the continuous frame loop is awake.
            self._schedule_gpu_preview(0)
            return
        self.request_realtime_preview()

    def write_effective_csv(self) -> Path:
        """Write GUI-owned values over every CSV row; GUI values always win."""
        self.sync_paths()
        WORK.mkdir(parents=True, exist_ok=True)
        source_script = self.generate_mode_csv()
        with source_script.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if not reader.fieldnames:
                raise ValueError("CSV 缺少表头")
            fields = list(reader.fieldnames)
            source_rows = list(reader)
            if self.canonical_option(self.record_mode_var.get()) == "关键帧文件" and self.free_keyframes:
                for field in ("x","y","z","tx","ty","tz","fov","roll","iso"):
                    if field not in fields: fields.append(field)
                for captured in self.free_keyframes:
                    row = next((item for item in source_rows if abs(float(item.get("frame") or 0)-captured["frame"])<1e-6), None)
                    if row is None:
                        row = dict(source_rows[0]) if source_rows else {field:"" for field in fields}; row["frame"] = str(captured["frame"]); source_rows.append(row)
                    row.update({key:str(value) for key,value in captured.items()})
                source_rows.sort(key=lambda item:float(item.get("frame") or 0))
            odd_tile = lambda value: min((1, 3, 5), key=lambda item: abs(item - int(value)))
            overrides = {
                "webparity": 1 if self.web_parity_var.get() else 0,
                "mode": "1" if self.canonical_option(self.mode_var.get()) == "连续结构" else "0",
                "sample": self.sample_var.get(),
                "delta_cutoff": self.delta_var.get(),
                "colorlow": min(self.color_low_var.get(), self.color_high_var.get() - .01),
                "colorhigh": max(self.color_high_var.get(), self.color_low_var.get() + .01),
                "alphax1": self.alpha_x1_var.get(), "alphay0": self.alpha_y0_var.get(),
                "alphay1": self.alpha_y1_var.get(), "alphax2": self.alpha_x2_var.get(),
                "alphay2": self.alpha_y2_var.get(), "alphay3": self.alpha_y3_var.get(),
                "boxwire": 1 if self.box_wireframe_var.get() else 0,
                "halomarker": 1 if self.halo_marker_var.get() else 0,
                "color": "|".join(color for _position, color in sorted(self.colormap)),
                "colorpos": "|".join(f"{position:.6g}" for position, _color in sorted(self.colormap)),
                "halox": self.halo_x_var.get(), "haloy": self.halo_y_var.get(), "haloz": self.halo_z_var.get(),
                "r0": self.path_r0_var.get(), "rmid": self.path_rmid_var.get(), "rgod": self.path_rgod_var.get(),
                "turns": self.path_turns_var.get(), "th0": self.path_phase_var.get(),
                "tilex": odd_tile(self.tile_x_var.get()), "tiley": odd_tile(self.tile_y_var.get()),
                "tilez": odd_tile(self.tile_z_var.get()),
                "dur": self.video_duration_seconds(False) or self.csv_duration_seconds,
            }
            legacy_iso_fields = [field for field in fields
                                 if re.sub(r"[_\s-]", "", field.lower()) == "isomax"]
            fields = [field for field in fields if field not in legacy_iso_fields]
            for field in overrides:
                if field not in fields:
                    fields.append(field)
            dynamic_variables = dict(self.dynamic_visual_variables())
            for field in dynamic_variables:
                if field not in fields:
                    fields.append(field)
            rows = []
            changed = lambda key: key in self.dynamic_visual_overrides or key not in self.loaded_dynamic_values
            struct_changed = changed("structsize")
            opacity_changed = changed("opacity")
            view_changed = changed("viewrange")
            for row in source_rows:
                row.update({key: str(value) for key, value in overrides.items()})
                for field, variable in dynamic_variables.items():
                    if field in ("structsize", "opacity", "viewrange"):
                        continue
                    if changed(field) or row.get(field) in (None, ""):
                        row[field] = str(variable.get())
                try:
                    camera = tuple(float(row[key]) for key in ("x", "y", "z"))
                    target = tuple(float(row[key]) for key in ("tx", "ty", "tz"))
                    distance = sum((a - b) ** 2 for a, b in zip(camera, target)) ** .5
                    fov = max(1.0, float(row.get("fov") or 60.0))
                    zoom_detail = max(.8, min(2.0, (25.0 / fov) ** .5))
                    near_suppress = .30 + .70 * max(0.0, min(1.0, (distance - 25.0) / 100.0))
                    if struct_changed or row.get("structsize") in (None,""):
                        row["structsize"] = str(self.struct_var.get() * zoom_detail)
                    if opacity_changed or row.get("opacity") in (None,""):
                        row["opacity"] = str(self.opacity_var.get() * zoom_detail * near_suppress)
                    if view_changed:
                        # Once adjusted in the panel or HUD this is the actual
                        # visibility distance, not an automatic lower bound.
                        row["viewrange"] = str(self.view_var.get())
                    elif row.get("viewrange") in (None,""):
                        row["viewrange"] = str(max(self.view_var.get(), distance + 450.0))
                except (KeyError, TypeError, ValueError):
                    if struct_changed or row.get("structsize") in (None,""): row["structsize"] = str(self.struct_var.get())
                    if opacity_changed or row.get("opacity") in (None,""): row["opacity"] = str(self.opacity_var.get())
                    if view_changed or row.get("viewrange") in (None,""): row["viewrange"] = str(self.view_var.get())
                rows.append(row)
        with EFFECTIVE_CSV.open("w", encoding="utf-8", newline="") as target:
            writer = csv.DictWriter(target, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
            writer.writeheader(); writer.writerows(rows)
        return EFFECTIVE_CSV

    @staticmethod
    def camera_path(path: Path) -> tuple[np.ndarray, np.ndarray]:
        """Parse a genuine camera path and the halo(s) it is looking at.

        Explicit halox/y/z columns have priority.  When they are absent, an
        explicit tx/ty/tz look-at target is the only safe focus inference.  We
        intentionally do not invent a centre when neither is available.
        """
        points: list[tuple[float, float, float]] = []
        halo_points: list[tuple[float, float, float]] = []
        target_points: list[tuple[float, float, float]] = []

        def finite_triple(row: dict[str, str], keys: tuple[str, str, str]) -> tuple[float, float, float]:
            values = tuple(float(row[key]) for key in keys)
            if not all(math.isfinite(value) for value in values):
                raise ValueError("non-finite camera coordinate")
            return values

        with path.open("r", encoding="utf-8-sig", newline="") as source:
            for row in csv.DictReader(source):
                try:
                    points.append(finite_triple(row, ("x", "y", "z")))
                except (KeyError, TypeError, ValueError):
                    continue
                try:
                    halo_points.append(finite_triple(row, ("halox", "haloy", "haloz")))
                except (KeyError, TypeError, ValueError):
                    pass
                try:
                    target_points.append(finite_triple(row, ("tx", "ty", "tz")))
                except (KeyError, TypeError, ValueError):
                    pass
        if len(points) < 2:
            empty = np.empty((0, 3), dtype=np.float32)
            return empty, empty
        focuses = halo_points if halo_points else target_points
        return (np.asarray(points, dtype=np.float32).reshape(-1, 3),
                np.asarray(focuses, dtype=np.float32).reshape(-1, 3)
                if focuses else np.empty((0, 3), dtype=np.float32))

    def runtime_data(self, source: Path, script: Path, sample: float, delta: float,
                     token: int, camera_points: np.ndarray | None = None,
                     focus_points: np.ndarray | None = None) -> Path:
        def report(percent: float, label: str) -> None:
            self.events.put((token, f"__CACHE__{percent:.3f}\t{label}"))
        imported = prepare_particle_source(
            source, IMPORT_CACHE,
            lambda percent, label: report(percent * .15, label),
        )
        if imported.stat().st_size <= 1_000_000_000:
            return imported
        # Only an explicitly uploaded and successfully parsed camera CSV may
        # create path/focus-biased sampling.  Generated free/preset scripts do
        # not silently inherit the GUI's historical halo coordinates.
        return prepare_particle_cache(
            imported, PARTICLE_CACHE, sample, delta,
            lambda percent, label: report(15.0 + percent * .85, label),
            camera_points=camera_points if camera_points is not None and len(camera_points) else None,
            focus_points=focus_points if focus_points is not None and len(focus_points) else None,
        )

    def write_preview_csv(self) -> Path:
        effective = self.write_effective_csv()
        fields, rows, numeric = self.load_effective_table(effective)
        wanted = self.frame_var.get()
        nearest = min(rows, key=lambda item: abs(float(item.get("frame") or 0) - wanted))
        first, second = dict(nearest), dict(nearest)
        for field, samples in numeric.items():
            first[field] = second[field] = f"{self._catmull(samples, wanted):.9g}"
        if self.camera_override:
            camera, target = self.camera_values()
            for key, value in zip(("x", "y", "z"), camera): first[key] = second[key] = str(value)
            for key, value in zip(("tx", "ty", "tz"), target): first[key] = second[key] = str(value)
            first["fov"] = second["fov"] = str(self.cam_fov_var.get())
            first["roll"] = second["roll"] = str(self.cam_roll_var.get())
        first["frame"], second["frame"] = "0", "1"
        with PREVIEW_CSV.open("w", encoding="utf-8", newline="") as target:
            writer = csv.DictWriter(target, fieldnames=fields, lineterminator="\n")
            writer.writeheader(); writer.writerows((first, second))
        return PREVIEW_CSV

    @staticmethod
    def _catmull(samples: list[tuple[float, float]], frame: float) -> float:
        if not samples:
            return 0.0
        if len(samples) == 1 or frame <= samples[0][0]:
            return samples[0][1]
        if frame >= samples[-1][0]:
            return samples[-1][1]
        hi = 0
        while hi + 1 < len(samples) and samples[hi + 1][0] < frame:
            hi += 1
        f1, p1 = samples[hi]
        f2, p2 = samples[hi + 1]
        h1 = max(1e-9, f2 - f1)
        d1 = (p2 - p1) / h1
        def monotone_slope(d0: float, d1_: float, h0: float, h1_: float) -> float:
            if d0 * d1_ <= 0.0:
                return 0.0
            w0, w1 = 2.0 * h1_ + h0, h1_ + 2.0 * h0
            return (w0 + w1) / (w0 / d0 + w1 / d1_)
        m1 = m2 = d1
        if hi > 0:
            f0, p0 = samples[hi - 1]
            h0 = max(1e-9, f1 - f0)
            m1 = monotone_slope((p1 - p0) / h0, d1, h0, h1)
        if hi + 2 < len(samples):
            f3, p3 = samples[hi + 2]
            h2 = max(1e-9, f3 - f2)
            m2 = monotone_slope(d1, (p3 - p2) / h2, h1, h2)
        t = (frame - f1) / h1
        t2, t3 = t * t, t * t * t
        return ((2 * t3 - 3 * t2 + 1) * p1 + (t3 - 2 * t2 + t) * h1 * m1 +
                (-2 * t3 + 3 * t2) * p2 + (t3 - t2) * h1 * m2)

    def load_effective_table(self, path: Path) -> tuple[list[str], list[dict[str, str]], dict[str, list[tuple[float, float]]]]:
        with path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            fields, rows = list(reader.fieldnames or []), list(reader)
        if len(rows) < 2:
            raise ValueError("CSV 至少需要两个关键帧")
        numeric: dict[str, list[tuple[float, float]]] = {}
        for field in fields:
            if field == "frame":
                continue
            values: list[tuple[float, float]] = []
            for row in rows:
                try:
                    values.append((float(row["frame"]), float(row.get(field, ""))))
                except (TypeError, ValueError):
                    pass
            if values:
                values.sort(key=lambda item: item[0])
                numeric[field] = values
        return fields, rows, numeric

    def write_chunk_csv(self, folder: Path, index: int, output_start: int, count: int,
                        total_frames: int, source_start: float, source_end: float,
                        fields: list[str], rows: list[dict[str, str]],
                        numeric: dict[str, list[tuple[float, float]]]) -> Path:
        path = folder / f"chunk_{index:05d}.csv"
        first = rows[0]
        output_rows = []
        for local_frame in range(count + 1):
            output_frame = output_start + local_frame
            phase = min(1.0, max(0.0, output_frame / max(1, total_frames - 1)))
            source_frame = source_start + phase * (source_end - source_start)
            row = {field: first.get(field, "") for field in fields}
            row["frame"] = str(local_frame)
            for field, samples in numeric.items():
                row[field] = f"{self._catmull(samples, source_frame):.9g}"
            output_rows.append(row)
        with path.open("w", encoding="utf-8", newline="") as target:
            writer = csv.DictWriter(target, fieldnames=fields, lineterminator="\n")
            writer.writeheader(); writer.writerows(output_rows)
        return path

    def validate_runtime(self, require_output: bool = True) -> bool:
        self.sync_paths()
        required: list[Path | None] = [EXE, self.data_path, FFMPEG]
        if self.canonical_option(self.record_mode_var.get()) == "关键帧文件":
            required.append(self.csv_path)
        missing = [path for path in required if path is None or not path.exists()]
        if require_output and self.output_path is None:
            missing.append(None)
        if missing:
            messagebox.showerror("缺少运行文件", "请选择有效的会话文件：\n" +
                                 "\n".join("（未选择）" if path is None else str(path) for path in missing))
            return False
        try:
            inspect_particle_source(self.data_path)
        except (OSError, ParticleImportError) as exc:
            messagebox.showerror("粒子数据无法识别", str(exc)); return False
        return True

    def base_command(self, output: Path, resolution: str, preset: str, crf: str,
                     script: Path | None = None, fps: int | None = None,
                     backend: str | None = None, data_path: Path | None = None) -> list[str]:
        script = script or self.write_effective_csv()
        return [str(EXE), "--backend", backend or self.backend_var.get(), "--data", str(data_path or self.data_path), "--script", str(script),
                "--output", str(output), "--res", resolution, "--fps", str(fps if fps is not None else self.fps_var.get()),
                "--ffmpeg", str(FFMPEG), "--crf", crf, "--preset", preset]

    def start_preview(self) -> None:
        if self.mode == "render":
            return
        if self.is_galaxy_mode():
            self.galaxy_epoch = time.monotonic()
            self.request_realtime_preview(immediate=True)
            self.show_render_state("程序化星系 · GPU 实时预览", "#55d7ff")
            self.root.after(1800, lambda: self.state.place_forget() if self.mode == "idle" else None)
            return
        if self.mode == "preview":
            self.cancel_native_preview()
        if not self.validate_runtime(require_output=False):
            return
        self.preview_timer = None
        PREVIEW.parent.mkdir(parents=True, exist_ok=True)
        PREVIEW.unlink(missing_ok=True)
        output = PREVIEW_VIDEO
        output.unlink(missing_ok=True)
        effective = self.write_effective_csv()
        script = self.write_preview_csv()
        self.generation += 1; token = self.generation
        self.mode = "preview"
        self.update_preview_hud(status="PREPARING", force=True)
        source, sample, delta = self.data_path, self.sample_var.get(), self.delta_var.get()
        lod_points, lod_focuses = self.active_uploaded_camera_lod()
        lod_points, lod_focuses = lod_points.copy(), lod_focuses.copy()
        def prepare() -> None:
            try:
                runtime = self.runtime_data(source, script, sample, delta, token,
                                            lod_points, lod_focuses)
                self.events.put((token, f"__PREVIEW_READY__{runtime}\t{script}\t{output}"))
            except Exception as exc:
                self.events.put((token, f"预览准备失败：{exc}")); self.events.put((token, "__EXIT__1"))
        threading.Thread(target=prepare, daemon=True).start()
        self.state.place_forget()

    def start_render(self) -> None:
        if not self.validate_runtime(require_output=True):
            return
        duration_seconds = self.video_duration_seconds(True)
        if duration_seconds is None:
            return
        self.stop(silent=True)
        output = self.output_path
        output.parent.mkdir(parents=True, exist_ok=True)
        self.progress.configure(mode="determinate")
        self.progress["value"] = 0
        self.metrics.configure(text="数据准备  0.00% · 正在检查路径 LOD 缓存")
        self.generation += 1
        token = self.generation
        self.mode, self.paused, self.render_stage = "render", False, "preparing"
        self.render_completed = self.render_total = 0
        self.render_started = time.monotonic()
        effective = self.write_effective_csv()
        resolution, fps, backend = self.resolution_var.get(), self.fps_var.get(), self.backend_var.get()
        hdr = self.dynamic_range_var.get().startswith("HDR10")
        source, sample, delta = self.data_path, self.sample_var.get(), self.delta_var.get()
        lod_points, lod_focuses = self.active_uploaded_camera_lod()
        lod_points, lod_focuses = lod_points.copy(), lod_focuses.copy()
        export_frames = self.export_frames_var.get()
        export_dir = Path(self.export_dir_var.get())
        threading.Thread(target=self.render_chunks, args=(token, effective, output, resolution, fps, backend,
                                                          source, sample, delta, hdr, export_frames,
                                                          export_dir, duration_seconds,
                                                          lod_points, lod_focuses), daemon=True).start()
        self.start_btn.configure(state="disabled")
        self.pause_btn.configure(state="normal", text="暂停渲染")
        self.stop_btn.configure(state="normal")
        self.preview_btn.configure(state="disabled")
        self.play_btn.configure(state="disabled")
        self.show_render_state("渲染中", "#55d7ff")

    def render_chunks(self, token: int, effective: Path, output: Path, resolution: str, fps: int, backend: str,
                      source: Path, sample: float, delta: float, hdr: bool,
                      export_frames: bool, export_dir: Path, duration_seconds: float,
                      lod_points: np.ndarray, lod_focuses: np.ndarray) -> None:
        """Render resumable short clips so legacy GPU builds expose real progress and live frames."""
        job: Path | None = None
        try:
            runtime_data = self.runtime_data(source, effective, sample, delta, token,
                                             lod_points, lod_focuses)
            fields, rows, numeric = self.load_effective_table(effective)
            source_frames = [float(row["frame"]) for row in rows]
            source_start, source_end = min(source_frames), max(source_frames)
            if source_end <= source_start:
                raise ValueError("CSV 帧范围无效")
            total = max(1, int(round(duration_seconds * fps)))
            job = WORK / f"render_job_{token}_{int(time.time())}"
            job.mkdir(parents=True, exist_ok=True)
            self.active_job = job
            self.events.put((token, f"__TOTAL__{total},{source_start:.9g},{source_end:.9g},{duration_seconds:.9g}"))
            clips: list[Path] = []
            completed, index = 0, 0
            while completed < total and token == self.generation:
                count = 1 if completed == 0 else min(30, total - completed)
                chunk_csv = self.write_chunk_csv(job, index, completed, count, total,
                                                 source_start, source_end, fields, rows, numeric)
                clip = job / f"chunk_{index:05d}.mp4"
                started = time.monotonic()
                self.events.put((token, f"__CHUNK_START__{completed},{count}"))
                while True:
                    optix_error = ""
                    command = self.base_command(clip, resolution, "slow", "10", chunk_csv, fps, backend, runtime_data) + ["--chunk-frames", "200"]
                    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
                    process = subprocess.Popen(command, cwd=PROJECT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                               text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=flags)
                    self.process = process
                    assert process.stdout
                    for line in process.stdout:
                        if line.strip():
                            self.events.put((token, line))
                            if "renderer init failed:" in line:
                                optix_error = line.strip().split("renderer init failed:", 1)[-1].strip()
                    code = process.wait()
                    if code != 0 and backend == "optix" and token == self.generation:
                        backend = "cuda"
                        detail = f"：{optix_error}" if optix_error else ""
                        self.events.put((token, f"OptiX 模块启动失败{detail}；已自动切换 CUDA 并继续渲染。"))
                        continue
                    break
                if code != 0 or token != self.generation:
                    self.events.put((token, f"__EXIT__{code if code else 1}"))
                    return
                clips.append(clip)
                completed += count
                elapsed = time.monotonic() - started
                PREVIEW_NEXT.unlink(missing_ok=True)
                extract = subprocess.run([str(FFMPEG), "-y", "-sseof", "-0.05", "-i", str(clip),
                                          "-frames:v", "1", "-update", "1", str(PREVIEW_NEXT)],
                                         capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
                if extract.returncode == 0 and PREVIEW_NEXT.exists():
                    os.replace(PREVIEW_NEXT, PREVIEW)
                    if export_frames:
                        export_dir.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(PREVIEW, export_dir / f"frame_{completed:06d}.png")
                self.events.put((token, f"__CHUNK_DONE__{completed},{total},{elapsed:.6f},{count}"))
                index += 1
            if token != self.generation:
                return
            concat = job / "clips.txt"
            concat.write_text("".join(f"file '{clip.as_posix()}'\n" for clip in clips), encoding="utf-8")
            self.events.put((token, "__MERGING__"))
            merged_output = job / "merged_sdr.mp4" if hdr else output
            merge = subprocess.Popen([str(FFMPEG), "-y", "-f", "concat", "-safe", "0", "-i", str(concat),
                                      "-c", "copy", "-brand", "mp42", "-movflags", "+faststart",
                                      "-metadata:s:v:0", "handler_name=VideoHandler",
                                      "-progress", "pipe:1", "-nostats",
                                      str(merged_output)],
                                     cwd=PROJECT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
            self.process = merge
            if merge.stdout:
                for line in merge.stdout:
                    if line.strip():
                        self.events.put((token, line))
            merge_code = merge.wait()
            if merge_code != 0 or not hdr:
                self.events.put((token, f"__EXIT__{merge_code}"))
                return
            self.events.put((token, "__HDR__"))
            grade = ("curves=all='0/0 0.04/0.10 0.18/0.32 0.55/0.63 0.82/0.80 1/0.88',"
                     "colorbalance=bs=.08:bm=.04:rs=-.025,"
                     "zscale=pin=bt709:tin=bt709:min=bt709:rin=limited:p=bt2020:t=smpte2084:"
                     "m=bt2020nc:r=limited:npl=1000:d=error_diffusion,format=p010le")
            common = [str(FFMPEG), "-y", "-i", str(merged_output), "-vf", grade,
                      "-color_primaries", "bt2020", "-color_trc", "smpte2084",
                      "-colorspace", "bt2020nc", "-tag:v", "hvc1",
                      "-metadata:s:v:0", "master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,50)",
                      "-metadata:s:v:0", "max-cll=1000,400", "-movflags", "+faststart",
                      "-progress", "pipe:1", "-nostats"]
            hdr_command = common + ["-c:v", "hevc_nvenc", "-profile:v", "main10", "-preset", "p6",
                                    "-tune", "hq", "-rc", "vbr", "-cq", "16", "-b:v", "0", str(output)]
            hdr_process = subprocess.Popen(hdr_command, cwd=PROJECT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                           text=True, encoding="utf-8", errors="replace",
                                           creationflags=subprocess.CREATE_NO_WINDOW)
            self.process = hdr_process
            if hdr_process.stdout:
                for line in hdr_process.stdout:
                    if line.strip(): self.events.put((token, line))
            hdr_code = hdr_process.wait()
            if hdr_code != 0 and token == self.generation:
                self.events.put((token, "NVENC HDR 编码失败，改用软件 HEVC Main10。"))
                fallback = common + ["-c:v", "libx265", "-pix_fmt", "yuv420p10le", "-crf", "16",
                                     "-preset", "medium", "-x265-params",
                                     "hdr-opt=1:repeat-headers=1:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:max-cll=1000,400",
                                     str(output)]
                hdr_process = subprocess.Popen(fallback, cwd=PROJECT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                               text=True, encoding="utf-8", errors="replace",
                                               creationflags=subprocess.CREATE_NO_WINDOW)
                self.process = hdr_process
                if hdr_process.stdout:
                    for line in hdr_process.stdout:
                        if line.strip(): self.events.put((token, line))
                hdr_code = hdr_process.wait()
            self.events.put((token, f"__EXIT__{hdr_code}"))
        except Exception as exc:
            self.events.put((token, f"渲染调度失败：{exc}"))
            self.events.put((token, "__EXIT__1"))
        finally:
            if job is not None:
                self.remove_render_job(job)
            if self.active_job == job:
                self.active_job = None

    def launch(self, command: list[str], mode: str, preview_video: Path | None = None) -> None:
        self.generation += 1
        token = self.generation
        self.mode, self.paused = mode, False
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        self.process = subprocess.Popen(command, cwd=PROJECT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=flags)
        self.stop_btn.configure(state="normal")
        self.append(("预览：" if mode == "preview" else "渲染：") + " ".join(f'"{x}"' if " " in x else x for x in command))
        threading.Thread(target=self.read_output, args=(self.process, token, mode, preview_video, command), daemon=True).start()

    def read_output(self, process: subprocess.Popen[str], token: int, mode: str,
                    preview_video: Path | None, command: list[str]) -> None:
        while True:
            optix_error = ""
            assert process.stdout
            for line in process.stdout:
                self.events.put((token, line))
                if "renderer init failed:" in line:
                    optix_error = line.strip().split("renderer init failed:", 1)[-1].strip()
            code = process.wait()
            backend_index = command.index("--backend") + 1
            if code != 0 and command[backend_index] == "optix" and token == self.generation:
                command = list(command); command[backend_index] = "cuda"
                detail = f"：{optix_error}" if optix_error else ""
                self.events.put((token, f"OptiX 模块启动失败{detail}；预览已自动切换 CUDA。"))
                flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
                process = subprocess.Popen(command, cwd=PROJECT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                           text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=flags)
                self.process = process
                continue
            break
        if code == 0 and mode == "preview" and preview_video:
            extract = subprocess.run([str(FFMPEG), "-y", "-i", str(preview_video), "-frames:v", "1", "-update", "1", str(PREVIEW)],
                                     capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            if extract.returncode != 0:
                code = extract.returncode
        if preview_video == PREVIEW_VIDEO:
            try:
                PREVIEW_VIDEO.unlink(missing_ok=True)
            except OSError:
                pass
        self.events.put((token, f"__EXIT__{code}"))

    def toggle_pause(self) -> None:
        if self.mode != "render" or not self.process or self.process.poll() is not None:
            return
        kernel32, ntdll = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("ntdll")
        handle = kernel32.OpenProcess(0x0800, False, self.process.pid)
        if not handle:
            messagebox.showerror("暂停失败", f"无法打开渲染进程（错误 {ctypes.get_last_error()}）")
            return
        try:
            result = ntdll.NtResumeProcess(handle) if self.paused else ntdll.NtSuspendProcess(handle)
        finally:
            kernel32.CloseHandle(handle)
        if result != 0:
            messagebox.showerror("控制失败", f"Windows 进程控制返回 {result}")
            return
        self.paused = not self.paused
        self.pause_btn.configure(text="继续渲染" if self.paused else "暂停渲染")
        self.show_render_state("已暂停" if self.paused else "渲染中", "#f4c86a" if self.paused else "#55d7ff")

    @staticmethod
    def remove_render_job(path: Path) -> None:
        """Remove only renderer-owned job folders directly below WORK."""
        try:
            candidate = path.resolve()
            work = WORK.resolve()
            if candidate.parent == work and candidate.name.startswith("render_job_"):
                for _attempt in range(3):
                    shutil.rmtree(candidate, ignore_errors=True)
                    if not candidate.exists():
                        break
                    time.sleep(.1)
        except OSError:
            pass

    def cleanup_temporary_videos(self) -> None:
        """Drop temporary MP4 transport files while preserving final output and PNG frame cache."""
        for video in (PREVIEW_VIDEO, WORK / "dm_halo_interactive_preview.mp4"):
            if video.resolve().parent != WORK.resolve():
                continue
            for _attempt in range(3):
                try:
                    video.unlink(missing_ok=True)
                    break
                except PermissionError:
                    try:
                        os.chmod(video, 0o600)
                    except OSError:
                        pass
                    time.sleep(.1)
                except OSError:
                    break
        try:
            for job in WORK.glob("render_job_*"):
                self.remove_render_job(job)
        except OSError:
            pass
        try:
            PREVIEW_NEXT.unlink(missing_ok=True)
        except OSError:
            pass

    def stop(self, silent: bool = False) -> None:
        process = self.process
        if process and process.poll() is None:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.generation += 1
        self.process, self.mode, self.paused, self.render_stage = None, "idle", False, "idle"
        self.pause_btn.configure(state="disabled", text="暂停渲染")
        self.stop_btn.configure(state="disabled")
        self.preview_btn.configure(state="normal")
        self.start_btn.configure(state="normal" if self.can_start_render() else "disabled")
        self.play_btn.configure(state="normal" if self.output_path and self.output_path.exists() else "disabled")
        if not silent:
            self.state.place_forget()

    def poll(self) -> None:
        try:
            while True:
                token, line = self.events.get_nowait()
                if token != self.generation:
                    continue
                if line.startswith("__GALAXY_READY__"):
                    count = int(line.removeprefix("__GALAXY_READY__"))
                    self.galaxy_count_label.configure(text=f"{count:,} particles")
                    self.request_realtime_preview(immediate=True)
                    continue
                if line.startswith("__EXIT__"):
                    code, finished_mode = int(line[8:]), self.mode
                    self.process, self.mode, self.render_stage = None, "idle", "idle"
                    self.stop_btn.configure(state="disabled")
                    self.pause_btn.configure(state="disabled", text="暂停渲染")
                    self.preview_btn.configure(state="normal")
                    self.start_btn.configure(state="normal" if self.can_start_render() else "disabled")
                    if finished_mode == "preview":
                        self.state.place_forget()
                    else:
                        if code == 0:
                            self.progress["value"] = 100
                            self.metrics.configure(text="100.00% · HDR/视频文件已写入")
                            self.play_btn.configure(state="normal" if self.output_path and self.output_path.exists() else "disabled")
                        self.show_render_state("渲染完成" if code == 0 else f"渲染失败 · {code}",
                                               "#77e6a0" if code == 0 else "#ff6b7a")
                    continue
                if line.startswith("__CACHE__"):
                    payload = line[9:].split("\t", 1)
                    percent, label = float(payload[0]), payload[1]
                    self.progress["value"] = percent
                    self.metrics.configure(text=f"数据准备  {percent:6.2f}% · {label}")
                    continue
                if line.startswith("__PREVIEW_READY__"):
                    runtime, script, output = map(Path, line[17:].split("\t"))
                    command = self.base_command(output, self.native_preview_resolution(), "ultrafast", "18", script,
                                                backend=self.backend_var.get(), data_path=runtime)
                    self.mode = "idle"
                    self.launch(command, "preview", output)
                    continue
                if line.startswith("__TOTAL__"):
                    total, source_start, source_end, seconds = line[9:].split(",")
                    self.render_total = int(total)
                    self.render_source_start, self.render_source_end = float(source_start), float(source_end)
                    self.render_stage = "gpu"
                    self.progress["value"] = 0
                    self.metrics.configure(text=f"GPU 渲染  0.00% · 0 / {self.render_total} 帧 · {float(seconds):g} s")
                    continue
                if line.startswith("__CHUNK_START__"):
                    self.render_completed, self.render_chunk_size = map(int, line[15:].split(","))
                    self.chunk_started = time.monotonic()
                    continue
                if line.startswith("__CHUNK_DONE__"):
                    completed, total, elapsed, count = line[14:].split(",")
                    self.render_completed, self.render_total = int(completed), int(total)
                    measured = float(elapsed) / max(1, int(count))
                    self.seconds_per_frame = measured if not self.seconds_per_frame else .7 * self.seconds_per_frame + .3 * measured
                    percent = 100 * self.render_completed / self.render_total
                    self.progress["value"] = percent
                    eta = (self.render_total - self.render_completed) * self.seconds_per_frame
                    self.metrics.configure(text=f"GPU 渲染  {percent:6.2f}% · 帧 {self.render_completed} / {self.render_total} · 剩余 {duration(eta)}")
                    phase = self.render_completed / max(1, self.render_total)
                    source_frame = self.render_source_start + phase * (self.render_source_end - self.render_source_start)
                    self.frame_var.set(int(round(source_frame)))
                    continue
                if line.startswith("__MERGING__"):
                    self.render_stage = "merge"
                    self.progress["value"] = 0
                    self.metrics.configure(text="视频合并  0.00% · 正在合并 MP4")
                    self.show_render_state("正在合并视频", "#f4c86a")
                    continue
                if line.startswith("__HDR__"):
                    self.render_stage = "hdr"
                    self.progress["value"] = 0
                    self.metrics.configure(text="HDR10 编码  0.00% · 正在生成主片")
                    self.show_render_state("正在编码 HDR10", "#f4c86a")
                    continue
                match = PROGRESS.search(line)
                if match:
                    frame, total = int(match[1]), int(match[2])
                    percent, elapsed, fps, eta = map(float, match.groups()[2:])
                    self.progress["value"] = percent
                    self.metrics.configure(text=f"GPU 渲染  {percent:6.2f}% · 帧 {frame} / {total} · {fps:6.2f} fps · 剩余 {duration(eta)}")
                elif line.startswith("out_time_us=") and self.render_total and self.fps_var.get() > 0:
                    try:
                        seconds = int(line.split("=", 1)[1]) / 1_000_000
                        percent = min(100.0, 100.0 * seconds / (self.render_total / self.fps_var.get()))
                        stage = "HDR10 编码" if self.render_stage == "hdr" else "视频合并"
                        self.progress["value"] = percent
                        self.metrics.configure(text=f"{stage}  {percent:6.2f}%")
                    except ValueError:
                        pass
                elif line.strip():
                    self.append(line)
        except queue.Empty:
            pass
        latest_realtime = None
        try:
            while True:
                latest_realtime = self.realtime_results.get_nowait()
        except queue.Empty:
            pass
        if latest_realtime is not None and self.preview_kind == "realtime":
            token, image, elapsed_ms, interactive = latest_realtime
            if token > self.realtime_last_presented_token:
                self.realtime_last_presented_token = token
                presented = time.monotonic()
                if self.realtime_last_present:
                    present_gap = presented - self.realtime_last_present
                    instant_fps = min(1000.0 / max(1, self.preview_refresh_ms()),
                                      1.0 / max(1e-4, present_gap))
                    # A stationary cached frame is intentionally not rendered
                    # repeatedly.  Do not count that idle gap as a motion-frame
                    # slowdown when the next drag begins.
                    if present_gap > max(.35, self.realtime_frame_ms * .004):
                        self.realtime_display_fps = 1000.0 / max(1.0, elapsed_ms)
                    else:
                        self.realtime_display_fps = (instant_fps if self.realtime_display_fps <= 0 else
                                                     self.realtime_display_fps * .78 + instant_fps * .22)
                self.realtime_last_present = presented
                self.preview_source = image
                display_started = time.perf_counter()
                self.draw_preview_image()
                self.realtime_present_ms = (self.realtime_present_ms * .80 +
                                            (time.perf_counter() - display_started) * 1000.0 * .20)
                if interactive:
                    self.realtime_interactive_fps = self.realtime_display_fps
                fps = self.realtime_display_fps or (1000.0 / max(1.0, elapsed_ms))
                self.update_preview_hud(realtime=True, fps=fps, gpu=False)
        if self.realtime_pending and not self.realtime_worker_active and self.mode != "render":
            if not self.realtime_timer:
                elapsed_ms = (time.monotonic() - self.realtime_last_launch) * 1000.0
                delay = max(0, self.preview_refresh_ms() - round(elapsed_ms))
                self.realtime_timer = self.root.after(delay, self._launch_realtime_worker)
        if (self.mode == "render" and self.render_stage == "gpu" and self.render_total
                and self.seconds_per_frame and not self.paused):
            estimate = self.render_completed + min(self.render_chunk_size * .95,
                                                   (time.monotonic() - self.chunk_started) / self.seconds_per_frame)
            percent = 100 * estimate / self.render_total
            self.progress["value"] = percent
            eta = (self.render_total - estimate) * self.seconds_per_frame
            self.metrics.configure(text=f"GPU 渲染  {percent:6.2f}% · 帧约 {int(estimate)} / {self.render_total} · 剩余 {duration(eta)}")
        self.refresh_preview()
        if not self.closing:
            # Sample completed workers more often than the presentation target;
            # otherwise an 8 ms render can wait another full 8 ms before display.
            self.root.after(min(8, self.preview_refresh_ms()), self.poll)

    def refresh_preview(self) -> None:
        try:
            mtime = PREVIEW.stat().st_mtime_ns
            if mtime == self.preview_mtime:
                return
            with Image.open(PREVIEW) as source:
                self.preview_source = source.convert("RGB").copy()
            self.preview_mtime = mtime
            self.preview_kind = "native"
            self._show_gpu_surface(False)
            self.update_preview_hud(realtime=False, status="NATIVE", force=True)
            self.draw_preview_image()
        except (FileNotFoundError, OSError, tk.TclError):
            pass

    def schedule_preview_resize(self, _event=None) -> None:
        if self.preview_resize_timer:
            self.root.after_cancel(self.preview_resize_timer)
        callback = self.request_realtime_preview if self.preview_kind == "realtime" else self.draw_preview_image
        self.preview_resize_timer = self.root.after(80, callback)

    def draw_preview_image(self) -> None:
        self.preview_resize_timer = None
        if not self.preview_source:
            return
        self._show_gpu_surface(False)
        width = max(1, self.preview.winfo_width())
        height = max(1, self.preview.winfo_height())
        source_width, source_height = self.preview_source.size
        # Width is authoritative: the picture always touches both side edges.
        target_height = max(1, round(source_height * width / source_width))
        if (source_width, source_height) == (width, target_height):
            rendered = self.preview_source
        else:
            resampling = Image.Resampling.BILINEAR if self.preview_kind == "realtime" else Image.Resampling.LANCZOS
            rendered = self.preview_source.resize((width, target_height), resampling)
        self.photo = ImageTk.PhotoImage(rendered)
        self.preview.delete("rendered")
        self.preview.delete("placeholder")
        self.preview.create_image(width // 2, height // 2, image=self.photo, anchor="center", tags="rendered")
        self.preview.tag_lower("rendered")
        self.draw_gamepad_overlay()

    def close(self) -> None:
        for timer in (self.realtime_timer, self.realtime_settle_timer, self.preview_resize_timer,
                      self.gpu_preview_timer):
            if timer:
                try:
                    self.root.after_cancel(timer)
                except tk.TclError:
                    pass
        if self.controller_save_timer:
            self.root.after_cancel(self.controller_save_timer)
        self.save_controller_config()
        self.stop_gamepad_vibration()
        self.closing = True
        if self.gpu_preview is not None:
            self.gpu_preview.close()
            self.gpu_preview = None
        self.stop(silent=True)
        self.cleanup_temporary_videos()
        self.root.destroy()

    def run(self) -> None:
        if not self.startup_cancelled:
            self.root.mainloop()


if __name__ == "__main__":
    RenderWindow().run()
