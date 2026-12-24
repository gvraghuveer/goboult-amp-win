import json
import re
import socket
import subprocess
import threading
import time
from typing import Optional

import customtkinter as ctk
import pystray
from PIL import Image, ImageDraw

from main import (
    EARBUDS_MAC,
    EQ_PRESETS,
    NOISE_ANC,
    NOISE_NORMAL,
    NOISE_TRANSPARENCY,
    RFCOMM_CHANNEL,
    build_rcsp,
    fmt_batt,
    iter_rcsp_frames,
    run_auth_handshake,
    set_custom_eq,
    set_eq_preset,
    set_noise_mode,
)

EQ_BAND_LABELS = ["31", "62", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"]

PRESET_NAMES = {
    0: "Default",
    1: "Rock",
    2: "Pop",
    3: "Classical",
    4: "Jazz",
    5: "Custom",
}

# Theme palette
BG_CARD = "#18181b"
BG_SUBTLE = "#27272a"
ACCENT = "#3b82f6"
ACCENT_GREEN = "#22c55e"
ACCENT_AMBER = "#f59e0b"
ACCENT_RED = "#ef4444"
TEXT_MUTED = "#a1a1aa"


def create_tray_image() -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((6, 6, 58, 58), fill=ACCENT_GREEN)
    draw.ellipse((20, 20, 44, 44), fill="#09090b")
    return img


def bytes_to_signed_bands(b: bytes) -> list[int]:
    return [v - 256 if v >= 128 else v for v in b]


def parse_batt_pct(text: str) -> Optional[int]:
    m = re.search(r"(\d+)", text)
    if m:
        return max(0, min(100, int(m.group(1))))
    return None


def batt_color(pct: Optional[int]) -> str:
    if pct is None:
        return TEXT_MUTED
    if pct >= 50:
        return ACCENT_GREEN
    if pct >= 20:
        return ACCENT_AMBER
    return ACCENT_RED


def detect_goboult_devices() -> list[tuple[str, str]]:
    ps_cmd = (
        "Get-PnpDevice -Class Bluetooth | "
        "Where-Object { $_.FriendlyName -match 'Goboult|Boult|Amp' "
        "-and $_.FriendlyName -notmatch 'Avrcp|Transport|Hands-Free|Service' } | "
        "Select-Object FriendlyName, InstanceId | ConvertTo-Json"
    )
    results: list[tuple[str, str]] = []
    seen: set[str] = set()
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).strip()
        if not out:
            return results
        data = json.loads(out)
        if isinstance(data, dict):
            data = [data]
        for item in data:
            name = item.get("FriendlyName") or "Goboult Device"
            inst = item.get("InstanceId") or ""
            m = re.search(r"DEV_([0-9A-Fa-f]{12})", inst)
            if m:
                raw = m.group(1).upper()
                mac = ":".join(raw[i : i + 2] for i in range(0, 12, 2))
                if mac != "00:80:5F:9B:34:FB" and mac not in seen:
                    seen.add(mac)
                    results.append((name, mac))
    except Exception:
        pass
    return results


class GoboultApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Goboult Amp Control")
        self.geometry("860x690")
        self.minsize(820, 650)
        self.configure(fg_color="#09090b")

        self.sock: Optional[socket.socket] = None
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.user_disconnected = False
        self.connected = False
        self.current_mac = EARBUDS_MAC

        self.devices_map: dict[str, str] = {}
        self.eq_sliders: list[ctk.CTkSlider] = []
        self.eq_value_labels: list[ctk.CTkLabel] = []
        self.preset_buttons: dict[int, ctk.CTkButton] = {}
        self.active_preset_id: Optional[int] = None
        self.band_values: list[int] = [0] * 10

        self.tray_icon: Optional[pystray.Icon] = None

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._hide_to_tray)

        self.after(100, self._scan_devices)
        threading.Thread(target=self._connection_loop, daemon=True).start()
        self._start_tray()

    # ---------------- System Tray ----------------
    def _start_tray(self) -> None:
        menu = pystray.Menu(
            pystray.MenuItem("Open Dashboard", self._show_from_tray, default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Normal", lambda: self._tray_set_noise("Normal")),
            pystray.MenuItem("ANC On", lambda: self._tray_set_noise("ANC On")),
            pystray.MenuItem("Transparency", lambda: self._tray_set_noise("Transparency")),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Release for Phone", self._tray_toggle_connection),
            pystray.MenuItem("Quit", self._quit_app),
        )
        self.tray_icon = pystray.Icon("GoboultAmp", create_tray_image(), "Goboult Amp Control", menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def _hide_to_tray(self) -> None:
        self.withdraw()

    def _show_from_tray(self, icon=None, item=None) -> None:
        self.after(0, self._restore_window)

    def _restore_window(self) -> None:
        self.deiconify()
        self.lift()
        self.focus_force()

    def _tray_set_noise(self, label: str) -> None:
        self.after(0, lambda: self.noise_seg.set(label))
        self._on_noise_selected(label)

    def _tray_toggle_connection(self, icon=None, item=None) -> None:
        self.after(0, self._toggle_connection)

    def _quit_app(self, icon=None, item=None) -> None:
        self.stop_event.set()
        self._force_close_socket()
        if self.tray_icon:
            self.tray_icon.stop()
        self.after(0, self.destroy)

    # ---------------- UI ----------------
    def _build_ui(self) -> None:
        # Header card
        top = ctk.CTkFrame(self, corner_radius=14, fg_color=BG_CARD)
        top.pack(fill="x", padx=18, pady=(18, 8))

        left_top = ctk.CTkFrame(top, fg_color="transparent")
        left_top.pack(side="left", padx=14, pady=12)

        ctk.CTkLabel(
            left_top, text="Goboult Amp", font=("Segoe UI", 16, "bold"), text_color="#f4f4f5"
        ).pack(side="left", padx=(0, 12))

        self.device_var = ctk.StringVar(value=f"Goboult Amp ({EARBUDS_MAC})")
        self.device_menu = ctk.CTkOptionMenu(
            left_top,
            variable=self.device_var,
            values=[f"Goboult Amp ({EARBUDS_MAC})"],
            command=self._on_device_selected,
            width=235,
            fg_color=BG_SUBTLE,
            button_color="#3f3f46",
            button_hover_color="#52525b",
            corner_radius=8,
        )
        self.device_menu.pack(side="left", padx=4)

        ctk.CTkButton(
            left_top,
            text="Scan",
            width=64,
            fg_color=BG_SUBTLE,
            hover_color="#3f3f46",
            corner_radius=8,
            command=self._scan_devices,
        ).pack(side="left", padx=6)

        right_top = ctk.CTkFrame(top, fg_color="transparent")
        right_top.pack(side="right", padx=14, pady=12)

        self.status_badge = ctk.CTkLabel(
            right_top, text="● Connecting...", text_color=ACCENT_AMBER, font=("Segoe UI", 12, "bold")
        )
        self.status_badge.pack(side="left", padx=(0, 12))

        self.conn_btn = ctk.CTkButton(
            right_top,
            text="Release for Phone",
            width=140,
            corner_radius=8,
            fg_color="#dc2626",
            hover_color="#b91c1c",
            font=("Segoe UI", 12, "bold"),
            command=self._toggle_connection,
        )
        self.conn_btn.pack(side="left")

        # Battery + Noise Mode Row
        mid_container = ctk.CTkFrame(self, fg_color="transparent")
        mid_container.pack(fill="x", padx=18, pady=6)

        # 1. Pack Noise Control FIRST so it always gets its full width
        noise_card = ctk.CTkFrame(mid_container, corner_radius=14, fg_color=BG_CARD)
        noise_card.pack(side="right", fill="y", padx=(8, 0))

        ctk.CTkLabel(
            noise_card, text="Noise Control", font=("Segoe UI", 12), text_color=TEXT_MUTED
        ).pack(anchor="w", padx=16, pady=(10, 6))

        self.noise_seg = ctk.CTkSegmentedButton(
            noise_card,
            values=["Normal", "ANC On", "Transparency"],
            command=self._on_noise_selected,
            selected_color=ACCENT,
            selected_hover_color="#2563eb",
            unselected_color=BG_SUBTLE,
            corner_radius=8,
            width=260,
            height=34,
            font=("Segoe UI", 12, "bold"),
        )
        self.noise_seg.set("Normal")
        self.noise_seg.pack(padx=16, pady=(0, 14))

        # 2. Pack Battery Card SECOND so it expands into the remaining space
        batt_card = ctk.CTkFrame(mid_container, corner_radius=14, fg_color=BG_CARD)
        batt_card.pack(side="left", fill="both", expand=True, padx=(0, 8))

        self.batt_widgets = {}
        for key, label in [("L", "Left"), ("R", "Right"), ("C", "Case")]:
            col = ctk.CTkFrame(batt_card, fg_color="transparent")
            col.pack(side="left", fill="both", expand=True, padx=14, pady=12)

            hdr = ctk.CTkFrame(col, fg_color="transparent")
            hdr.pack(fill="x")
            ctk.CTkLabel(hdr, text=label, font=("Segoe UI", 12), text_color=TEXT_MUTED).pack(
                side="left"
            )
            val_lbl = ctk.CTkLabel(hdr, text="N/A", font=("Segoe UI", 13, "bold"))
            val_lbl.pack(side="right")

            bar = ctk.CTkProgressBar(col, height=8, corner_radius=4, fg_color=BG_SUBTLE)
            bar.set(0)
            bar.pack(fill="x", pady=(6, 0))
            self.batt_widgets[key] = (val_lbl, bar)

        # EQ Card
        eq_card = ctk.CTkFrame(self, corner_radius=14, fg_color=BG_CARD)
        eq_card.pack(fill="both", expand=True, padx=18, pady=(8, 18))

        eq_header = ctk.CTkFrame(eq_card, fg_color="transparent")
        eq_header.pack(fill="x", padx=18, pady=(14, 8))

        ctk.CTkLabel(
            eq_header, text="10-Band Equalizer", font=("Segoe UI", 15, "bold"), text_color="#f4f4f5"
        ).pack(side="left")

        preset_frame = ctk.CTkFrame(eq_header, fg_color="transparent")
        preset_frame.pack(side="right")
        for pid in sorted(PRESET_NAMES):
            label = PRESET_NAMES[pid]
            btn = ctk.CTkButton(
                preset_frame,
                text=label,
                width=68,
                height=30,
                corner_radius=8,
                fg_color=BG_SUBTLE,
                hover_color="#3f3f46",
                font=("Segoe UI", 12),
                command=lambda p=pid: self._apply_preset(p),
            )
            btn.pack(side="left", padx=3)
            self.preset_buttons[pid] = btn

        # EQ Curve Canvas
        self.canvas = ctk.CTkCanvas(
            eq_card, height=145, bg="#111114", highlightthickness=0
        )
        self.canvas.pack(fill="x", padx=18, pady=(2, 12))
        self.canvas.bind("<Configure>", lambda _: self._draw_eq_curve())

        # Sliders
        sliders_frame = ctk.CTkFrame(eq_card, fg_color="transparent")
        sliders_frame.pack(fill="both", expand=True, padx=18, pady=(0, 8))

        for idx, freq in enumerate(EQ_BAND_LABELS):
            col = ctk.CTkFrame(sliders_frame, fg_color="transparent")
            col.pack(side="left", fill="both", expand=True)

            val_lbl = ctk.CTkLabel(col, text="0 dB", font=("Segoe UI", 11, "bold"), text_color="#d4d4d8")
            val_lbl.pack(pady=(0, 6))
            self.eq_value_labels.append(val_lbl)

            slider = ctk.CTkSlider(
                col,
                from_=-12,
                to=12,
                number_of_steps=24,
                orientation="vertical",
                height=165,
                button_color=ACCENT_GREEN,
                button_hover_color="#4ade80",
                progress_color=ACCENT_GREEN,
                fg_color=BG_SUBTLE,
                command=lambda v, i=idx: self._on_slider_change(i, v),
            )
            slider.set(0)
            slider.pack(pady=4)
            self.eq_sliders.append(slider)

            ctk.CTkLabel(col, text=f"{freq}Hz", font=("Segoe UI", 11), text_color=TEXT_MUTED).pack(
                pady=(6, 0)
            )

        # Footer
        eq_footer = ctk.CTkFrame(eq_card, fg_color="transparent")
        eq_footer.pack(fill="x", padx=18, pady=(6, 14))

        ctk.CTkButton(
            eq_footer,
            text="Reset Flat",
            width=110,
            height=34,
            corner_radius=8,
            fg_color=BG_SUBTLE,
            hover_color="#3f3f46",
            command=lambda: self._apply_preset(0),
        ).pack(side="left")

        ctk.CTkButton(
            eq_footer,
            text="Apply Custom EQ",
            width=160,
            height=34,
            corner_radius=8,
            fg_color=ACCENT,
            hover_color="#2563eb",
            font=("Segoe UI", 12, "bold"),
            command=self._apply_custom_eq,
        ).pack(side="right")

    # ---------------- EQ Graph ----------------
    def _highlight_preset(self, preset_id: Optional[int]) -> None:
        self.active_preset_id = preset_id
        for pid, btn in self.preset_buttons.items():
            if pid == preset_id:
                btn.configure(fg_color=ACCENT, hover_color="#2563eb")
            else:
                btn.configure(fg_color=BG_SUBTLE, hover_color="#3f3f46")

    def _draw_eq_curve(self) -> None:
        self.canvas.delete("all")
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
        if w < 20 or h < 20:
            return

        pad_x = 30
        pad_y = 20
        mid_y = h / 2

        for db in (-12, -6, 0, 6, 12):
            y = mid_y - (db / 12.0) * (h / 2 - pad_y)
            color = "#3f3f46" if db == 0 else "#1f1f23"
            self.canvas.create_line(pad_x, y, w - pad_x, y, fill=color, dash=(3, 4))

        pts = []
        step = (w - 2 * pad_x) / (len(self.band_values) - 1)
        for i, val in enumerate(self.band_values):
            x = pad_x + i * step
            y = mid_y - (val / 12.0) * (h / 2 - pad_y)
            pts.extend([x, y])

        # Soft glow line underneath
        self.canvas.create_line(*pts, fill="#166534", width=7, smooth=True)
        # Main crisp line
        self.canvas.create_line(*pts, fill=ACCENT_GREEN, width=3, smooth=True)

        for i in range(0, len(pts), 2):
            x, y = pts[i], pts[i + 1]
            self.canvas.create_oval(x - 5, y - 5, x + 5, y + 5, fill="#4ade80", outline="#09090b", width=2)

    def _on_slider_change(self, index: int, value: float) -> None:
        iv = int(round(value))
        self.band_values[index] = iv
        self.eq_value_labels[index].configure(text=f"{iv:+d} dB" if iv != 0 else "0 dB")
        self._highlight_preset(5)
        self._draw_eq_curve()

    def _set_sliders(self, bands: list[int]) -> None:
        self.band_values = list(bands)
        for i, v in enumerate(bands):
            self.eq_sliders[i].set(v)
            self.eq_value_labels[i].configure(text=f"{v:+d} dB" if v != 0 else "0 dB")
        self._draw_eq_curve()

    # ---------------- Actions ----------------
    def _scan_devices(self) -> None:
        found = detect_goboult_devices()
        if not found:
            found = [("Goboult Amp (default)", EARBUDS_MAC)]
        self.devices_map = {f"{name} ({mac})": mac for name, mac in found}
        labels = list(self.devices_map.keys())
        self.device_menu.configure(values=labels)
        if self.device_var.get() not in self.devices_map:
            self.device_var.set(labels[0])
            self.current_mac = self.devices_map[labels[0]]

    def _on_device_selected(self, label: str) -> None:
        mac = self.devices_map.get(label)
        if mac and mac != self.current_mac:
            self.current_mac = mac
            self.user_disconnected = False
            self._force_close_socket()

    def _toggle_connection(self) -> None:
        if self.connected or not self.user_disconnected:
            self.user_disconnected = True
            self._force_close_socket()
            self._set_status("Phone mode", TEXT_MUTED)
            self.conn_btn.configure(text="Connect", fg_color="#16a34a", hover_color="#15803d")
        else:
            self.user_disconnected = False
            self._set_status("Connecting...", ACCENT_AMBER)
            self.conn_btn.configure(
                text="Release for Phone", fg_color="#dc2626", hover_color="#b91c1c"
            )

    def _on_noise_selected(self, label: str) -> None:
        mode_map = {
            "Normal": NOISE_NORMAL,
            "ANC On": NOISE_ANC,
            "Transparency": NOISE_TRANSPARENCY,
        }
        mode = mode_map.get(label, NOISE_NORMAL)
        with self.lock:
            if self.sock:
                try:
                    set_noise_mode(self.sock, mode)
                except OSError:
                    self._force_close_socket()

    def _apply_preset(self, preset_id: int) -> None:
        if preset_id in EQ_PRESETS:
            self._set_sliders(bytes_to_signed_bands(EQ_PRESETS[preset_id]))
        self._highlight_preset(preset_id)
        with self.lock:
            if self.sock:
                try:
                    set_eq_preset(self.sock, preset_id)
                except OSError:
                    self._force_close_socket()

    def _apply_custom_eq(self) -> None:
        self._highlight_preset(5)
        with self.lock:
            if self.sock:
                try:
                    set_custom_eq(self.sock, self.band_values)
                except OSError:
                    self._force_close_socket()

    # ---------------- Networking & Sync ----------------
    def _set_status(self, text: str, color: str) -> None:
        self.after(0, lambda: self.status_badge.configure(text=f"● {text}", text_color=color))

    def _update_battery(self, left: str, right: str, case: str) -> None:
        def _upd():
            for key, text in [("L", left), ("R", right), ("C", case)]:
                lbl, bar = self.batt_widgets[key]
                lbl.configure(text=text)
                pct = parse_batt_pct(text)
                bar.configure(progress_color=batt_color(pct))
                bar.set((pct / 100.0) if pct is not None else 0)
        self.after(0, _upd)

    def _parse_sys_info_ff(self, data: bytes) -> None:
        i = 0
        while i + 2 <= len(data):
            length = data[i]
            if length == 0 or i + 1 + length > len(data):
                break
            tlv_type = data[i + 1]
            val = data[i + 2 : i + 1 + length]
            i += 1 + length

            if tlv_type == 0x04 and len(val) >= 11:
                preset_id = val[0]
                if preset_id == 6:
                    preset_id = 5
                bands = bytes_to_signed_bands(val[1:11])
                print(f"[SYNC EQ] preset={preset_id} ({PRESET_NAMES.get(preset_id, preset_id)}) bands={bands}")
                self.after(0, lambda b=bands, p=preset_id: (self._set_sliders(b), self._highlight_preset(p)))
            elif tlv_type == 0x0D and len(val) >= 1:
                mode_byte = val[0]
                anc_map = {
                    0x00: "Normal",
                    0x01: "ANC On",
                    0x02: "Transparency",
                }
                label = anc_map.get(mode_byte)
                print(f"[SYNC ANC] mode=0x{mode_byte:02x} -> {label}")
                if label:
                    self.after(0, lambda lbl=label: self.noise_seg.set(lbl))

    def _handle_packet(self, sock: socket.socket, flag: int, opcode: int, payload: bytes) -> None:
        if opcode == 0xC4 and flag == 0xC0 and len(payload) >= 1:
            seq = payload[0]
            ack = build_rcsp(0xC4, bytes([0x00, seq]), flag=0x00)
            with self.lock:
                sock.sendall(ack)
        elif opcode == 0xC2 and len(payload) >= 4:
            left, right, _, case = payload[-4:]
            self._update_battery(fmt_batt(left), fmt_batt(right), fmt_batt(case))
        elif opcode == 0x07 and flag == 0x00 and len(payload) >= 3 and payload[2] == 0xFF:
            self._parse_sys_info_ff(payload[3:])

    def _force_close_socket(self) -> None:
        with self.lock:
            if self.sock:
                try:
                    self.sock.close()
                except OSError:
                    pass
                self.sock = None

    def _connection_loop(self) -> None:
        while not self.stop_event.is_set():
            if self.user_disconnected:
                time.sleep(0.5)
                continue

            sock = None
            try:
                self._set_status("Connecting...", ACCENT_AMBER)
                sock = socket.socket(
                    socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM
                )
                sock.settimeout(10.0)
                sock.connect((self.current_mac, RFCOMM_CHANNEL))

                if not run_auth_handshake(sock):
                    self._set_status("Auth failed", ACCENT_RED)
                    time.sleep(4)
                    continue

                with self.lock:
                    self.sock = sock
                self.connected = True
                self._set_status("Connected", ACCENT_GREEN)

                try:
                    with self.lock:
                        sock.sendall(build_rcsp(0x07, bytes.fromhex("05ffffffffff"), flag=0xC0))
                except OSError:
                    pass

                rx_buf = bytearray()
                sock.settimeout(0.5)
                while not self.stop_event.is_set() and not self.user_disconnected:
                    try:
                        chunk = sock.recv(1024)
                        if not chunk:
                            break
                        rx_buf.extend(chunk)
                        for flag, opcode, payload in iter_rcsp_frames(rx_buf):
                            self._handle_packet(sock, flag, opcode, payload)
                    except socket.timeout:
                        continue
            except OSError as e:
                print(f"[BT] Connection error ({self.current_mac}): {e}")
            finally:
                with self.lock:
                    self.sock = None
                if sock:
                    try:
                        sock.close()
                    except OSError:
                        pass
                self.connected = False
                if not self.stop_event.is_set() and not self.user_disconnected:
                    self._set_status("Retrying...", ACCENT_RED)
                    time.sleep(4)


if __name__ == "__main__":
    app = GoboultApp()
    app.mainloop()