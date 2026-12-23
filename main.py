import os
import socket
import time

MAC = "57:74:37:AD:D3:03"
CHANNEL = 1

def send_cmd(sock, hex_str):
    data = bytes.fromhex(hex_str)
    print(f">> {data.hex()}")
    sock.send(data)
    time.sleep(0.3)
    try:
        resp = sock.recv(1024)
        print(f"<< {resp.hex()}")
    except TimeoutError:
        print("<< (no response)")

sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
sock.settimeout(2.0)

print(f"Connecting to {MAC} on channel {CHANNEL}...")
sock.connect((MAC, CHANNEL))
print("Connected!")

# 1. Send the exact first packet from your Wireshark log (#554)
send_cmd(sock, "fedcbac00600020001ef")

# 2. Send a 16-byte random challenge (0x00 + 16 bytes, like #555)
challenge = "00" + os.urandom(16).hex()
send_cmd(sock, challenge)

sock.close()