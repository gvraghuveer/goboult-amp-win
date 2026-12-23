from Crypto.Cipher import AES

# Known pair from your Wireshark log:
challenge = bytes.fromhex("f81be8e78d765a2e63339fc99a66320d")  # #555 (without 00 prefix)
expected  = bytes.fromhex("1ee903d2785d818d6c475dc179b23e1b")  # #558 (without 01 prefix)

# Common default Jieli RCSP keys (16 bytes)
candidates = [
    bytes.fromhex("06775f87918dd423005df1d8cf0c142b"),  # Jieli default SDK key
    bytes.fromhex("00000000000000000000000000000000"),
    b"0123456789abcdef",
]

for key in candidates:
    cipher = AES.new(key, AES.MODE_ECB)
    out = cipher.encrypt(challenge)
    if out == expected:
        print(f"MATCH! Key: {key.hex()}")
        break
else:
    print("No match with standard AES-128-ECB default keys.")