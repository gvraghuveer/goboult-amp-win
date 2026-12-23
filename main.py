import os
import socket
import sys
import time
from jl_auth import function_e1test

# --- Configuration ---
EARBUDS_MAC = "57:74:37:AD:D3:03"  # Replace if your Goboult Amp MAC differs
RFCOMM_CHANNEL = 1                 # Typical SPP channel; adjust if needed

# Verified Jieli libjl_auth.so constants
JL_AUTH_PREFIX = bytes.fromhex("112233332211")
JL_AUTH_KEY = bytes.fromhex("06775f87918dd423005df1d8cf0c142b")
JL_AUTH_PASS = b"\x02pass"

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


NOISE_TRANSPARENCY = 0
NOISE_NORMAL = 1
NOISE_ANC = 2

NOISE_MODES = {
    NOISE_TRANSPARENCY: "Transparency",
    NOISE_NORMAL: "Normal",
    NOISE_ANC: "ANC",
}


def set_noise_mode(sock: socket.socket, mode: int) -> None:
    """mode: 0 = Transparency, 1 = Normal, 2 = ANC."""
    global _seq
    params = (
        bytes.fromhex("0000000000000000")
        if mode == NOISE_TRANSPARENCY
        else bytes.fromhex("4000400040004000")
    )
    payload = bytes([_seq & 0xFF, 0xFF, 0x0A, 0x0D, mode]) + params
    _seq += 1
    frame = build_rcsp(0x08, payload)
    print(f"[TX] {NOISE_MODES.get(mode, mode)}: {frame.hex()}")
    sock.sendall(frame)
    
    
def main() -> None:
    print(f"Connecting to {EARBUDS_MAC} on RFCOMM channel {RFCOMM_CHANNEL}...")
    sock = socket.socket(
        socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM
    )
    sock.settimeout(10.0)

    try:
        sock.connect((EARBUDS_MAC, RFCOMM_CHANNEL))
        print("[OK] Connected over SPP.")

        if not run_auth_handshake(sock):
            print("[FAIL] Authentication failed.")
            sys.exit(1)

        print("\n[SUCCESS] Authenticated with Goboult Amp!")

        # Test cycling through all 3 noise modes
        for mode in (1, 2, 0):
            set_noise_mode(sock, mode)
            time.sleep(2.5)
            try:
                sock.settimeout(1.0)
                print(f"[RX] {sock.recv(1024).hex()}")
            except socket.timeout:
                pass

        print("\nListening for packets... Press Ctrl+C to disconnect.\n")

        sock.settimeout(None)
        while True:
            packet = sock.recv(1024)
            if not packet:
                print("[!] Disconnected by earbuds.")
                break
            print(f"[RX] {packet.hex()}")

    except KeyboardInterrupt:
        print("\nDisconnecting...")
    except OSError as e:
        print(f"[ERROR] Bluetooth socket error: {e}")
        sys.exit(1)
    finally:
        sock.close()

if __name__ == "__main__":
    main()