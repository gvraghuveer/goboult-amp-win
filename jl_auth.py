# Pure-Python implementation of Jieli libjl_auth.so (SAFER+ / E1 variant)

BIAS = bytes.fromhex(
    "64ac285ac9b337c50a10b7a3bab197463d05dc666ef69af80d589567c6aaabec"
    "a0689b96d4ebbf434936e96a89d8c38a946399bc7bbec122bb5c71d51f92575d"
    "8f44411d51e64017fbfd193234b8612aca236fda39f7a2017fd631e7de8004dd"
    "2c5982afa8e00fcda1123e30d11cd03a33722e4f9002130675ce87c2efb2ad7d"
    "3815e1529f7a6c2f27c4e281a9cf8dc0d7dfff6076148c5e5509e408c74220fc"
    "d25091d94c629ee8b9a6f91a00210bfa359c4e4b6948cb0ec8a45bea8407b418"
    "f4ae6bdba7cc3f8b4a0c3c25e5544d4583ed11f0b05393f27426b59d6d7cf32d"
    "f156247e471b86bd708e1e3b731603b6ac285ac9b337c50a10b7a3bab1974688"
)

SBOX1 = bytes.fromhex(
    "012de293be4515ae780387a4b838cf3f08670994eb26a86bbd18341bbbbf72f7"
    "4035489c512f3b55e3c09fd8d3f38db1ffa73edc8677d7a611fbf4ba92916483"
    "f133efda2cb5b22b88d199cb8c841d14819771ca5fa38b573c82c4525c1ce8a0"
    "04b4854af61354b6df0c1a8edee039fc209b244ea9989eabf260d06ceafac7d9"
    "00d41f6e43bcec5389fe7a5d49c932c2f99af86d16db599644e9cde646428f0a"
    "c1ccb965b0d2c6ac1e4162292e0e7450025ac3257b8a2a5bf0060d476f709d7e"
    "10ce1227d54c4fd679306836757de4ed806a9037a25e76aac57f3dafa5e51961"
    "fd4d7cb70beead4b22f5e7732321c805e166ddb3586963560fa1319517073a28"
)

SBOX2 = bytes.fromhex(
    "8000b00960efb9fd10129fe469baadf8c038c2654f0694fc19de6a1b5d4ea882"
    "70ede8ec72b315c3ffabb6474401ac25c9fa8e411a21cbd30d6efe2658da320f"
    "20a99d8498059cbb228c63e7c5e173c6af245b876627f757f496b1b75c8bd554"
    "79dfaaf63ea3f111caf5d1177b9383bcbd521eebaeccd63508c88ab4e2cdbfd9"
    "d050593f4d62340a4888b5564c2e6b9ed23d3c0313fb9751754a917123be762a"
    "5ff9d4550bdc37311674d777a7e607dba42f46f3614567e30ca23b1c8518041d"
    "29a08fb25ad8a67eee8d534ba19ac10e7a49a52c81c4c7362b7f439533f26c68"
    "6df00228cedd9bea5e997c1486cfe542b840782d3ae9641f92907d396fe08930"
)

XOR_MASK = 0x9999  # indices 0, 3, 4, 7, 8, 11, 12, 15


def _rotl3(b: int) -> int:
    return ((b << 3) | (b >> 5)) & 0xFF


def _key_schedule(key: bytes) -> list[int]:
    """Translation of FUN_001015c4."""
    sk = [0] * 0x110
    sk[:16] = key[:16]

    parity = 0
    for b in key[:16]:
        parity ^= b

    k = list(key[:16]) + [parity]

    for r in range(1, 17):
        k = [_rotl3(b) for b in k]
        bias_base = r * 16 - 1
        k_idx = r
        out_base = r * 16
        for j in range(16):
            sk[out_base + j] = (BIAS[bias_base - j] + k[k_idx]) & 0xFF
            k_idx = (k_idx + 1) if k_idx < 16 else 0

    return sk


def _safer_block(block: list[int], sk: list[int], mode: int) -> list[int]:
    """Translation of FUN_001016cc."""
    p = list(block)
    orig = list(block)

    for r in range(8):
        if mode != 0 and r == 2:
            for j in range(16):
                if (1 << j) & XOR_MASK:
                    p[j] ^= orig[j]
                else:
                    p[j] = (p[j] + orig[j]) & 0xFF

        base = r * 32
        for j in range(16):
            if (1 << j) & XOR_MASK:
                p[j] ^= sk[base + j]
            else:
                p[j] = (p[j] + sk[base + j]) & 0xFF

        for j in range(16):
            p[j] = SBOX1[p[j]] if ((1 << j) & XOR_MASK) else SBOX2[p[j]]

        for j in range(16):
            if (1 << j) & XOR_MASK:
                p[j] = (p[j] + sk[base + 16 + j]) & 0xFF
            else:
                p[j] ^= sk[base + 16 + j]

        # PHT / linear mixing layer
        c14 = (p[1] + p[0] * 2) & 0xFF
        c1  = (p[1] + p[0]) & 0xFF
        c19 = (p[3] + p[2] * 2) & 0xFF
        c20 = (p[3] + p[2]) & 0xFF
        c16 = (p[5] + p[4] * 2) & 0xFF
        c13 = (p[5] + p[4]) & 0xFF
        c2  = (p[7] + p[6] * 2) & 0xFF
        c3  = (p[7] + p[6]) & 0xFF
        c4  = (p[9] + p[8] * 2) & 0xFF
        c15 = (p[9] + p[8]) & 0xFF
        c5  = (p[13] + p[12] * 2) & 0xFF
        c18 = (p[13] + p[12]) & 0xFF
        c17 = (p[15] + p[14] * 2) & 0xFF
        c10 = (p[15] + p[14]) & 0xFF
        c6  = (c20 + c16 * 2) & 0xFF
        c7  = (p[11] + p[10] * 2) & 0xFF
        c9  = (p[11] + p[10]) & 0xFF
        c8  = (c10 + c5 * 2) & 0xFF
        c22 = (c9 + c4 * 2) & 0xFF
        c9  = (c9 + c4) & 0xFF
        c10 = (c10 + c5) & 0xFF
        c11 = (c18 + c17 * 2) & 0xFF
        c4  = (c7 + c15) & 0xFF
        c21 = (c13 + c2 * 2) & 0xFF
        c2  = (c2 + c13) & 0xFF
        c12 = (c3 + c14) & 0xFF
        c13 = (c1 + c19 * 2) & 0xFF
        c5  = (c4 + c11 * 2) & 0xFF
        c3  = (c3 + c14 * 2) & 0xFF
        c14 = (c12 + c6) & 0xFF
        c15 = (c15 + c7 * 2) & 0xFF
        c16 = (c16 + c20) & 0xFF
        c17 = (c17 + c18) & 0xFF
        c20 = (c2 + c22 * 2) & 0xFF
        p[1] = (c5 + c14) & 0xFF
        c18 = (c10 + c13) & 0xFF
        c19 = (c19 + c1) & 0xFF
        c1  = (c17 + c15) & 0xFF
        p[3] = (c18 + c20) & 0xFF
        c7  = (c16 + c3 * 2) & 0xFF
        c12 = (c12 + c6 * 2) & 0xFF
        p[2] = (c18 + c20 * 2) & 0xFF
        c11 = (c11 + c4) & 0xFF
        c17 = (c17 + c15 * 2) & 0xFF
        c20 = (c19 + c21 * 2) & 0xFF
        p[5] = (c1 + c7) & 0xFF
        c4  = (c8 + c9) & 0xFF
        c21 = (c21 + c19) & 0xFF
        p[4] = (c1 + c7 * 2) & 0xFF
        c10 = (c10 + c13 * 2) & 0xFF
        p[7] = (c4 + c20) & 0xFF
        c22 = (c22 + c2) & 0xFF
        p[9] = (c11 + c12) & 0xFF
        p[8] = (c11 + c12 * 2) & 0xFF
        p[10] = (c22 + c10 * 2) & 0xFF
        c9  = (c9 + c8 * 2) & 0xFF
        p[13] = (c17 + c21) & 0xFF
        c3  = (c3 + c16) & 0xFF
        p[12] = (c21 + c17 * 2) & 0xFF
        p[0] = (c14 + c5 * 2) & 0xFF
        p[6] = (c4 + c20 * 2) & 0xFF
        p[11] = (c10 + c22) & 0xFF
        p[15] = (c9 + c3) & 0xFF
        p[14] = (c3 + c9 * 2) & 0xFF

    for j in range(16):
        if (1 << j) & XOR_MASK:
            p[j] ^= sk[0x100 + j]
        else:
            p[j] = (p[j] + sk[0x100 + j]) & 0xFF

    return p


def function_e1test(prefix6: bytes, challenge16: bytes, key16: bytes) -> bytes:
    """Translation of function_E1test."""
    sk1 = _key_schedule(key16)
    buf = _safer_block(list(challenge16), sk1, 0)

    for i in range(16):
        buf[i] = (prefix6[i % 6] + (buf[i] ^ challenge16[i])) & 0xFF

    mut = bytes([
        (key16[0] - 0x17) & 0xFF,
        key16[1] ^ 0xE5,
        (key16[2] - 0x21) & 0xFF,
        key16[3] ^ 0xC1,
        (key16[4] - 0x4D) & 0xFF,
        key16[5] ^ 0xA7,
        (key16[6] - 0x6B) & 0xFF,
        key16[7] ^ 0x83,
        key16[8] ^ 0xE9,
        (key16[9] - 0x1B) & 0xFF,
        key16[10] ^ 0xDF,
        (key16[11] - 0x3F) & 0xFF,
        key16[12] ^ 0xB3,
        (key16[13] - 0x59) & 0xFF,
        key16[14] ^ 0x95,
        (key16[15] - 0x7D) & 0xFF,
    ])

    sk2 = _key_schedule(mut)
    out = _safer_block(buf, sk2, 1)
    return bytes(out)


if __name__ == "__main__":
    prefix = bytes.fromhex("112233332211")
    key    = bytes.fromhex("06775f87918dd423005df1d8cf0c142b")

    pairs = [
        ("Pair 1 (#555 -> #558)", "f81be8e78d765a2e63339fc99a66320d", "1ee903d2785d818d6c475dc179b23e1b"),
        ("Pair 2 (#561 -> #562)", "588ab6a295839eae893b34da3bb9c909", "2dd60413b073b31f06d74ea741473957"),
    ]

    for name, ch_hex, exp_hex in pairs:
        res = function_e1test(prefix, bytes.fromhex(ch_hex), key)
        print(f"{name}:")
        print("  Got:     ", res.hex())
        print("  Expected:", exp_hex)
        print("  Match:   ", res.hex() == exp_hex)