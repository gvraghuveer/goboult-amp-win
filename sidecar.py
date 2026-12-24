import json
import re
import socket
import subprocess
import sys
import threading
import time

from main import (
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

# Case-insensitive keywords to match Goboult devices in Windows Bluetooth list
GOBOULT_KEYWORDS = ("goboult", "boult")

sock = None
lock = threading.RLock()
stop_event = threading.Event()
user_disconnected = False
current_mac = ""


def emit(event_type: str, **data) -> None:
    msg = {"type": event_type, **data}
    print(json.dumps(msg), flush=True)


def bytes_to_signed(b: bytes) -> list[int]:
    return [v - 256 if v >= 128 else v for v in b]


def force_close() -> None:
    global sock
    with lock:
        if sock:
            try:
                sock.close()
            except OSError:
                pass
            sock = None


def scan_devices(only_goboult: bool = True) -> list[dict]:
    """List paired Bluetooth Classic devices on Windows using PowerShell."""
    ps_cmd = (
        "Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | "
        "Where-Object { $_.InstanceId -match 'BTHENUM\\\\DEV_' } | "
        "Select-Object FriendlyName, InstanceId | "
        "ConvertTo-Json -Compress"
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=6,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).strip()
        if not out:
            return []
        raw = json.loads(out)
        if isinstance(raw, dict):
            raw = [raw]
        seen = set()
        devices = []
        for d in raw:
            name = (d.get("FriendlyName") or "").strip()
            if not name:
                continue
            if only_goboult and not any(k in name.lower() for k in GOBOULT_KEYWORDS):
                continue
            inst = d.get("InstanceId", "")
            m = re.search(r"DEV_([0-9A-Fa-f]{12})", inst)
            if not m:
                continue
            hex_mac = m.group(1).upper()
            mac = ":".join(hex_mac[i : i + 2] for i in range(0, 12, 2))
            if mac in seen:
                continue
            seen.add(mac)
            devices.append({"name": name, "mac": mac})
        return devices
    except Exception as e:
        emit("error", message=f"Scan failed: {e}")
        return []


def parse_sys_info_ff(data: bytes) -> None:
    i = 0
    while i + 2 <= len(data):
        length = data[i]
        if length == 0 or i + 1 + length > len(data):
            break
        tlv_type = data[i + 1]
        val = data[i + 2 : i + 1 + length]
        i += 1 + length
        if tlv_type == 0x04 and len(val) >= 11:
            preset_id = 5 if val[0] == 6 else val[0]
            emit("eq_sync", preset=preset_id, bands=bytes_to_signed(val[1:11]))
        elif tlv_type == 0x0D and len(val) >= 1:
            anc_map = {0x00: "Normal", 0x01: "ANC On", 0x02: "Transparency"}
            if val[0] in anc_map:
                emit("anc_sync", mode=anc_map[val[0]])


def handle_packet(s: socket.socket, flag: int, opcode: int, payload: bytes) -> None:
    if opcode == 0xC4 and flag == 0xC0 and len(payload) >= 1:
        seq = payload[0]
        with lock:
            s.sendall(build_rcsp(0xC4, bytes([0x00, seq]), flag=0x00))
    elif opcode == 0xC2 and len(payload) >= 4:
        left, right, _, case = payload[-4:]
        emit("battery", left=fmt_batt(left), right=fmt_batt(right), case=fmt_batt(case))
    elif opcode == 0x07 and flag == 0x00 and len(payload) >= 3 and payload[2] == 0xFF:
        parse_sys_info_ff(payload[3:])


def bt_loop() -> None:
    global sock, current_mac
    while not stop_event.is_set():
        if user_disconnected:
            time.sleep(0.3)
            continue

        # Auto-discover paired Goboult earbuds if no MAC is active
        if not current_mac:
            emit("status", state="searching")
            found = scan_devices(only_goboult=True)
            emit("devices", list=found)
            if not found:
                time.sleep(3)
                continue
            current_mac = found[0]["mac"]

        target_mac = current_mac
        s = None
        try:
            emit("status", state="connecting", mac=target_mac)
            s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
            s.settimeout(10.0)
            s.connect((target_mac, RFCOMM_CHANNEL))
            if not run_auth_handshake(s):
                emit("status", state="auth_failed", mac=target_mac)
                time.sleep(4)
                continue
            with lock:
                sock = s
            emit("status", state="connected", mac=target_mac)
            with lock:
                s.sendall(build_rcsp(0x07, bytes.fromhex("05ffffffffff"), flag=0xC0))
            buf = bytearray()
            s.settimeout(0.5)
            while not stop_event.is_set() and not user_disconnected:
                try:
                    chunk = s.recv(1024)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    for flag, opcode, payload in iter_rcsp_frames(buf):
                        handle_packet(s, flag, opcode, payload)
                except socket.timeout:
                    continue
        except OSError as e:
            emit("error", message=str(e))
            # Clear current_mac so the next loop re-scans (handles newly paired/swapped buds)
            current_mac = ""
        finally:
            force_close()
            if not stop_event.is_set() and not user_disconnected:
                emit("status", state="retrying")
                time.sleep(3)


def cmd_loop() -> None:
    global user_disconnected, current_mac
    mode_map = {"Normal": NOISE_NORMAL, "ANC On": NOISE_ANC, "Transparency": NOISE_TRANSPARENCY}
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            cmd = json.loads(line)
        except json.JSONDecodeError:
            continue
        action = cmd.get("cmd")
        if action == "scan":
            emit("devices", list=scan_devices(only_goboult=True))
        elif action == "disconnect":
            user_disconnected = True
            force_close()
            emit("status", state="phone_mode")
        elif action == "connect":
            new_mac = (cmd.get("mac") or "").strip()
            if new_mac:
                current_mac = new_mac
            user_disconnected = False
            force_close()
        elif action == "anc":
            with lock:
                if sock and cmd.get("mode") in mode_map:
                    set_noise_mode(sock, mode_map[cmd["mode"]])
        elif action == "preset":
            pid = int(cmd.get("id", 0))
            with lock:
                if sock and pid in EQ_PRESETS:
                    set_eq_preset(sock, pid)
        elif action == "custom_eq":
            bands = cmd.get("bands", [])
            with lock:
                if sock and len(bands) == 10:
                    set_custom_eq(sock, [int(x) for x in bands])
        elif action == "quit":
            stop_event.set()
            force_close()
            break


if __name__ == "__main__":
    threading.Thread(target=bt_loop, daemon=True).start()
    cmd_loop()