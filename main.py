import os
import socket
import sys
import time
from jl_auth import function_e1test
import threading

# --- Configuration ---
EARBUDS_MAC = "57:74:37:AD:D3:03"  # Replace if your Goboult Amp MAC differs
RFCOMM_CHANNEL = 1                 # Typical SPP channel; adjust if needed

# Verified Jieli libjl_auth.so constants
JL_AUTH_PREFIX = bytes.fromhex("112233332211")
JL_AUTH_KEY = bytes.fromhex("06775f87918dd423005df1d8cf0c142b")
JL_AUTH_PASS = b"\x02pass"

NOISE_NORMAL = 0
NOISE_ANC = 1
NOISE_TRANSPARENCY = 2

NOISE_MODES = {
    NOISE_NORMAL: "Normal",
    NOISE_ANC: "ANC",
    NOISE_TRANSPARENCY: "Transparency",
}

EQ_PRESETS = {
    0: bytes.fromhex("00000000000000000000"),  # Flat / Normal
    1: bytes.fromhex("fe000204fefe00000404"),  # Preset 1
    2: bytes.fromhex("030100fefcfcfe000102"),  # Preset 2
    3: bytes.fromhex("00080804000000000202"),  # Preset 3
    4: bytes.fromhex("00000004040400020304"),  # Preset 4
    5: bytes.fromhex("fe000002020000000404"),  # Preset 5
    6: bytes.fromhex("04080202000000000804"),  # Custom (Preset 6)
}

_seq = 1


def make_auth_response(challenge_17b: bytes) -> bytes:
    """Takes a 17-byte 0x00 + challenge frame and returns 0x01 + encrypted reply."""
    if len(challenge_17b) != 17 or challenge_17b[0] != 0x00:
        raise ValueError(f"Expected 17-byte 0x00 frame, got {challenge_17b.hex()}")
    encrypted = function_e1test(JL_AUTH_PREFIX, challenge_17b[1:], JL_AUTH_KEY)
    return b"\x01" + encrypted


def verify_auth_response(our_challenge_16b: bytes, reply_17b: bytes) -> bool:
    """Checks the earbuds' 17-byte 0x01 + encrypted reply against our challenge."""
    if len(reply_17b) != 17 or reply_17b[0] != 0x01:
        return False
    expected = function_e1test(JL_AUTH_PREFIX, our_challenge_16b, JL_AUTH_KEY)
    return reply_17b[1:] == expected


def run_auth_handshake(sock: socket.socket) -> bool:
    """Performs the mutual Jieli RCSP authentication handshake."""
    # Step 1: Send our own 17-byte random challenge
    our_challenge = os.urandom(16)
    out_frame = b"\x00" + our_challenge
    print(f"[TX] Challenge: {out_frame.hex()}")
    sock.sendall(out_frame)

    we_verified_buds = False
    buds_verified_us = False

    while not (we_verified_buds and buds_verified_us):
        data = sock.recv(1024)
        if not data:
            print("[!] Connection closed by earbuds during handshake.")
            return False

        print(f"[RX] {data.hex()}  ({data!r})")

        # Case A: Earbuds sent us a challenge (0x00 + 16 bytes)
        if len(data) == 17 and data[0] == 0x00:
            reply = make_auth_response(data)
            print(f"[TX] Auth Reply: {reply.hex()}")
            sock.sendall(reply)

        # Case B: Earbuds replied to our challenge (0x01 + 16 bytes)
        elif len(data) == 17 and data[0] == 0x01:
            if verify_auth_response(our_challenge, data):
                print("[OK] Earbuds passed our challenge!")
                print(f"[TX] Auth Pass: {JL_AUTH_PASS.hex()} ({JL_AUTH_PASS!r})")
                sock.sendall(JL_AUTH_PASS)
                we_verified_buds = True
            else:
                print("[!] Earbuds failed verification!")
                return False

        # Case C: Earbuds confirmed our reply (0x02 + "pass")
        elif data == JL_AUTH_PASS:
            print("[OK] Earbuds accepted our auth reply!")
            buds_verified_us = True

        else:
            print(f"[?] Unhandled frame during auth: {data.hex()}")

    return True


def build_rcsp(opcode: int, payload: bytes, flag: int = 0xC0) -> bytes:
    """Wraps an opcode and payload in a Jieli RCSP frame."""
    return (
        bytes([0xFE, 0xDC, 0xBA, flag, opcode])
        + len(payload).to_bytes(2, "big")
        + payload
        + b"\xEF"
    )


def set_noise_mode(sock: socket.socket, mode: int) -> None:
    """mode: 0 = Normal (ANC Off), 1 = ANC On, 2 = Transparency."""
    global _seq
    params = (
        bytes.fromhex("0000000000000000")
        if mode == NOISE_NORMAL
        else bytes.fromhex("4000400040004000")
    )
    payload = bytes([_seq & 0xFF, 0xFF, 0x0A, 0x0D, mode]) + params
    _seq += 1
    frame = build_rcsp(0x08, payload)
    print(f"[TX] {NOISE_MODES.get(mode, mode)}: {frame.hex()}")
    sock.sendall(frame)


def set_eq_preset(sock: socket.socket, preset_id: int) -> None:
    """Sends one of the captured 10-band EQ presets (0-6)."""
    global _seq
    if preset_id not in EQ_PRESETS:
        raise ValueError(f"Unknown EQ preset {preset_id}; expected 0-6")
    payload = bytes([_seq & 0xFF, 0xFF, 0x0C, 0x04, preset_id]) + EQ_PRESETS[preset_id]
    _seq += 1
    frame = build_rcsp(0x08, payload)
    print(f"[TX] EQ Preset {preset_id}: {frame.hex()}")
    sock.sendall(frame)


def set_custom_eq(sock: socket.socket, bands: list[int]) -> None:
    """Sets a custom 10-band EQ curve (each value signed int, e.g. -12 to +12)."""
    global _seq
    if len(bands) != 10:
        raise ValueError("Custom EQ requires exactly 10 band values")
    band_bytes = bytes(b & 0xFF for b in bands)
    payload = bytes([_seq & 0xFF, 0xFF, 0x0C, 0x04, 0x06]) + band_bytes
    _seq += 1
    frame = build_rcsp(0x08, payload)
    print(f"[TX] Custom EQ {bands}: {frame.hex()}")
    sock.sendall(frame)


def iter_rcsp_frames(buf: bytearray):
    """Yields complete (flag, opcode, payload) frames from a stream buffer."""
    while True:
        start = buf.find(b"\xFE\xDC\xBA")
        if start == -1:
            buf.clear()
            return
        if start > 0:
            del buf[:start]
        if len(buf) < 8:
            return
        flag = buf[3]
        opcode = buf[4]
        length = int.from_bytes(buf[5:7], "big")
        frame_len = 7 + length + 1  # header(3) + flag(1) + op(1) + len(2) + payload + ef(1)
        if len(buf) < frame_len:
            return
        if buf[frame_len - 1] == 0xEF:
            payload = bytes(buf[7 : 7 + length])
            yield flag, opcode, payload
            del buf[:frame_len]
        else:
            del buf[:3]


def fmt_batt(b: int) -> str:
    return "N/A" if b == 0xFF else f"{b}%"


def handle_packet(sock: socket.socket, flag: int, opcode: int, payload: bytes) -> None:
    if opcode == 0xC4 and flag == 0xC0 and len(payload) >= 1:
        seq = payload[0]
        ack = build_rcsp(0xC4, bytes([0x00, seq]), flag=0x00)
        sock.sendall(ack)
        print(f"[HEARTBEAT] Replied ACK seq=0x{seq:02x}")
    elif opcode == 0xC2 and len(payload) >= 4:
        left, right, _, case = payload[-4:]
        print(f"[BATTERY] L: {fmt_batt(left)} | R: {fmt_batt(right)} | Case: {fmt_batt(case)}")
    else:
        print(f"[RX] op=0x{opcode:02x} flag=0x{flag:02x} payload={payload.hex()}")


def rx_loop(sock: socket.socket, stop_event: threading.Event) -> None:
    rx_buf = bytearray()
    sock.settimeout(0.5)
    while not stop_event.is_set():
        try:
            chunk = sock.recv(1024)
            if not chunk:
                print("\n[!] Disconnected by earbuds.")
                stop_event.set()
                break
            rx_buf.extend(chunk)
            for flag, opcode, payload in iter_rcsp_frames(rx_buf):
                handle_packet(sock, flag, opcode, payload)
        except socket.timeout:
            continue
        except OSError:
            if not stop_event.is_set():
                print("\n[!] Socket error in listener thread.")
            stop_event.set()
            break


def main() -> None:
    print(f"Connecting to {EARBUDS_MAC} on RFCOMM channel {RFCOMM_CHANNEL}...")
    sock = socket.socket(
        socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM
    )
    sock.settimeout(10.0)

    stop_event = threading.Event()
    try:
        sock.connect((EARBUDS_MAC, RFCOMM_CHANNEL))
        print("[OK] Connected over SPP.")

        if not run_auth_handshake(sock):
            print("[FAIL] Authentication failed.")
            sys.exit(1)

        print("\n[SUCCESS] Connected & authenticated!")
        print("Commands: normal | anc | trans | eq <0-6> | custom <10 ints> | quit\n")

        reader = threading.Thread(target=rx_loop, args=(sock, stop_event), daemon=True)
        reader.start()

        while not stop_event.is_set():
            try:
                cmd = input("> ").strip().lower()
            except EOFError:
                break

            if not cmd:
                continue
            if cmd in ("quit", "exit", "q"):
                break
            elif cmd == "normal":
                set_noise_mode(sock, NOISE_NORMAL)
            elif cmd == "anc":
                set_noise_mode(sock, NOISE_ANC)
            elif cmd == "trans":
                set_noise_mode(sock, NOISE_TRANSPARENCY)
            elif cmd.startswith("eq "):
                parts = cmd.split()
                if len(parts) == 2 and parts[1].isdigit() and 0 <= int(parts[1]) <= 6:
                    set_eq_preset(sock, int(parts[1]))
                else:
                    print("Usage: eq <0-6>")
            elif cmd.startswith("custom "):
                try:
                    bands = [int(x) for x in cmd.split()[1:]]
                    set_custom_eq(sock, bands)
                except ValueError as e:
                    print(f"Usage: custom <10 ints> ({e})")
            else:
                print("Commands: normal | anc | trans | eq <0-6> | custom <10 ints> | quit")

    except KeyboardInterrupt:
        print("\nDisconnecting...")
    except OSError as e:
        print(f"[ERROR] Bluetooth socket error: {e}")
        sys.exit(1)
    finally:
        stop_event.set()
        sock.close()

if __name__ == "__main__":
    main()