import socket
import threading
import time
from typing import Optional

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
    set_eq_preset,
    set_noise_mode,
)


def make_icon(connected: bool = False) -> Image.Image:
    """Draws a minimal 64x64 tray icon (green = connected, grey = disconnected)."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bg = (34, 197, 94, 255) if connected else (100, 116, 139, 255)
    draw.ellipse((4, 4, 60, 60), fill=bg)
    # Simple earbuds glyph
    draw.ellipse((18, 18, 30, 30), fill=(255, 255, 255, 255))
    draw.rectangle((22, 26, 26, 46), fill=(255, 255, 255, 255))
    draw.ellipse((34, 18, 46, 30), fill=(255, 255, 255, 255))
    draw.rectangle((38, 26, 42, 46), fill=(255, 255, 255, 255))
    return img


class GoboultTrayApp:
    def __init__(self) -> None:
        self.sock: Optional[socket.socket] = None
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.connected = False
        self.status_text = "Connecting..."
        self.battery = {"L": "N/A", "R": "N/A", "Case": "N/A"}

        self.icon = pystray.Icon(
            "goboult_amp",
            make_icon(False),
            "Goboult Amp",
            menu=self._build_menu(),
        )

    def _build_menu(self) -> pystray.Menu:
        eq_items = [
            pystray.MenuItem(
                f"Preset {pid}",
                lambda _, p=pid: self.send_eq(p),
                enabled=lambda _: self.connected,
            )
            for pid in sorted(EQ_PRESETS)
        ]

        return pystray.Menu(
            pystray.MenuItem(lambda _: self.status_text, None, enabled=False),
            pystray.MenuItem(
                lambda _: (
                    f"L: {self.battery['L']}  |  R: {self.battery['R']}  |  Case: {self.battery['Case']}"
                ),
                None,
                enabled=False,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Normal (ANC Off)",
                lambda: self.send_noise(NOISE_NORMAL),
                enabled=lambda _: self.connected,
            ),
            pystray.MenuItem(
                "ANC On",
                lambda: self.send_noise(NOISE_ANC),
                enabled=lambda _: self.connected,
            ),
            pystray.MenuItem(
                "Transparency",
                lambda: self.send_noise(NOISE_TRANSPARENCY),
                enabled=lambda _: self.connected,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("EQ Preset", pystray.Menu(*eq_items)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Reconnect", lambda: self.force_reconnect()),
            pystray.MenuItem("Quit", lambda: self.quit()),
        )

    def _update_ui(self) -> None:
        self.icon.icon = make_icon(self.connected)
        self.icon.title = (
            f"Goboult Amp — L: {self.battery['L']} R: {self.battery['R']} Case: {self.battery['Case']}"
            if self.connected
            else f"Goboult Amp — {self.status_text}"
        )
        self.icon.update_menu()

    def _handle_packet(self, sock: socket.socket, flag: int, opcode: int, payload: bytes) -> None:
        if opcode == 0xC4 and flag == 0xC0 and len(payload) >= 1:
            seq = payload[0]
            ack = build_rcsp(0xC4, bytes([0x00, seq]), flag=0x00)
            with self.lock:
                sock.sendall(ack)
        elif opcode == 0xC2 and len(payload) >= 4:
            left, right, _, case = payload[-4:]
            print(f"[0xC2] raw={payload.hex()} -> L:{fmt_batt(left)} R:{fmt_batt(right)} Case:{fmt_batt(case)}")
            self.battery = {
                "L": fmt_batt(left),
                "R": fmt_batt(right),
                "Case": fmt_batt(case),
            }
            self._update_ui()

    def _connection_loop(self) -> None:
        while not self.stop_event.is_set():
            sock = None
            try:
                self.status_text = "Connecting..."
                self.connected = False
                self._update_ui()

                sock = socket.socket(
                    socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM
                )
                sock.settimeout(10.0)
                sock.connect((EARBUDS_MAC, RFCOMM_CHANNEL))

                if not run_auth_handshake(sock):
                    self.status_text = "Auth failed — retrying..."
                    self._update_ui()
                    time.sleep(5)
                    continue

                with self.lock:
                    self.sock = sock
                self.connected = True
                self.status_text = "Connected"
                self._update_ui()

                rx_buf = bytearray()
                sock.settimeout(0.5)
                while not self.stop_event.is_set():
                    try:
                        chunk = sock.recv(1024)
                        if not chunk:
                            break
                        rx_buf.extend(chunk)
                        for flag, opcode, payload in iter_rcsp_frames(rx_buf):
                            self._handle_packet(sock, flag, opcode, payload)
                    except socket.timeout:
                        continue
            except OSError:
                pass
            finally:
                with self.lock:
                    self.sock = None
                if sock:
                    try:
                        sock.close()
                    except OSError:
                        pass
                self.connected = False
                if not self.stop_event.is_set():
                    self.status_text = "Disconnected — retrying..."
                    self._update_ui()
                    time.sleep(5)

    def send_noise(self, mode: int) -> None:
        with self.lock:
            if not self.sock:
                return
            try:
                set_noise_mode(self.sock, mode)
            except OSError:
                self.force_reconnect()

    def send_eq(self, preset_id: int) -> None:
        with self.lock:
            if not self.sock:
                return
            try:
                set_eq_preset(self.sock, preset_id)
            except OSError:
                self.force_reconnect()

    def force_reconnect(self) -> None:
        with self.lock:
            if self.sock:
                try:
                    self.sock.close()
                except OSError:
                    pass
                self.sock = None

    def quit(self) -> None:
        self.stop_event.set()
        self.force_reconnect()
        self.icon.stop()

    def run(self) -> None:
        t = threading.Thread(target=self._connection_loop, daemon=True)
        t.start()
        self.icon.run()


if __name__ == "__main__":
    GoboultTrayApp().run()