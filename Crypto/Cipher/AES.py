"""纯 Python 实现的 AES 兼容层（替代 pycryptodome）。

仅实现本项目用到的能力：ECB 模式、128/192/256 位密钥、PKCS#7 填充。
算法严格遵循 FIPS-197，S-box 由 GF(2^8) 求逆 + 仿射变换程序化生成，
避免手写 256 项常量表出错。
"""

import struct

MODE_ECB = 1
MODE_CBC = 2
block_size = 16


def _gmul(a, b):
    """GF(2^8) 乘法，模多项式 0x11B。"""
    p = 0
    for _ in range(8):
        if b & 1:
            p ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1B
        b >>= 1
    return p


def _rotl8(x, n):
    return ((x << n) | (x >> (8 - n))) & 0xFF


def _build_sbox():
    inv = [0] * 256
    for i in range(1, 256):
        for j in range(1, 256):
            if _gmul(i, j) == 1:
                inv[i] = j
                break
    sbox = [0] * 256
    for i in range(256):
        b = inv[i]
        s = b ^ _rotl8(b, 1) ^ _rotl8(b, 2) ^ _rotl8(b, 3) ^ _rotl8(b, 4) ^ 0x63
        sbox[i] = s
    inv_sbox = [0] * 256
    for i, v in enumerate(sbox):
        inv_sbox[v] = i
    return sbox, inv_sbox


_SBOX, _INV_SBOX = _build_sbox()
_MUL2 = [_gmul(i, 2) for i in range(256)]
_MUL3 = [_gmul(i, 3) for i in range(256)]
_MUL9 = [_gmul(i, 9) for i in range(256)]
_MUL11 = [_gmul(i, 11) for i in range(256)]
_MUL13 = [_gmul(i, 13) for i in range(256)]
_MUL14 = [_gmul(i, 14) for i in range(256)]


def _expand_key(key):
    """密钥扩展，返回 (轮密钥字列表, 轮数)。"""
    nk = len(key) // 4
    if nk not in (4, 6, 8):
        raise ValueError("Incorrect AES key length (%d bytes)" % len(key))
    nr = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    rcon = 1
    total = 4 * (nr + 1)
    i = nk
    while i < total:
        temp = list(w[i - 1])
        if i % nk == 0:
            temp = temp[1:] + temp[:1]
            temp = [_SBOX[b] for b in temp]
            temp[0] ^= rcon
            rcon = _gmul(rcon, 2)
        elif nk > 6 and i % nk == 4:
            temp = [_SBOX[b] for b in temp]
        w.append([w[i - nk][j] ^ temp[j] for j in range(4)])
        i += 1
    return w, nr


def _add_round_key(s, w, rnd):
    for c in range(4):
        k = w[rnd * 4 + c]
        base = 4 * c
        s[base] ^= k[0]
        s[base + 1] ^= k[1]
        s[base + 2] ^= k[2]
        s[base + 3] ^= k[3]


def _shift_rows(s):
    for r in range(1, 4):
        row = [s[r + 4 * c] for c in range(4)]
        for c in range(4):
            s[r + 4 * c] = row[(c + r) % 4]


def _inv_shift_rows(s):
    for r in range(1, 4):
        row = [s[r + 4 * c] for c in range(4)]
        for c in range(4):
            s[r + 4 * c] = row[(c - r) % 4]


def _mix_columns(s):
    for c in range(4):
        i = 4 * c
        a0, a1, a2, a3 = s[i], s[i + 1], s[i + 2], s[i + 3]
        s[i] = _MUL2[a0] ^ _MUL3[a1] ^ a2 ^ a3
        s[i + 1] = a0 ^ _MUL2[a1] ^ _MUL3[a2] ^ a3
        s[i + 2] = a0 ^ a1 ^ _MUL2[a2] ^ _MUL3[a3]
        s[i + 3] = _MUL3[a0] ^ a1 ^ a2 ^ _MUL2[a3]


def _inv_mix_columns(s):
    for c in range(4):
        i = 4 * c
        a0, a1, a2, a3 = s[i], s[i + 1], s[i + 2], s[i + 3]
        s[i] = _MUL14[a0] ^ _MUL11[a1] ^ _MUL13[a2] ^ _MUL9[a3]
        s[i + 1] = _MUL9[a0] ^ _MUL14[a1] ^ _MUL11[a2] ^ _MUL13[a3]
        s[i + 2] = _MUL13[a0] ^ _MUL9[a1] ^ _MUL14[a2] ^ _MUL11[a3]
        s[i + 3] = _MUL11[a0] ^ _MUL13[a1] ^ _MUL9[a2] ^ _MUL14[a3]


class _AesEcboBase(object):
    def __init__(self, key):
        if isinstance(key, str):
            raise TypeError("key must be bytes")
        self._w, self._nr = _expand_key(bytes(key))
        self.block_size = block_size

    def encrypt(self, plaintext):
        data = bytes(plaintext)
        if len(data) % 16:
            raise ValueError("Data must be aligned to 16 byte blocks")
        out = bytearray()
        for off in range(0, len(data), 16):
            s = list(data[off:off + 16])
            _add_round_key(s, self._w, 0)
            for rnd in range(1, self._nr):
                s = [_SBOX[b] for b in s]
                _shift_rows(s)
                _mix_columns(s)
                _add_round_key(s, self._w, rnd)
            s = [_SBOX[b] for b in s]
            _shift_rows(s)
            _add_round_key(s, self._w, self._nr)
            out.extend(s)
        return bytes(out)

    def decrypt(self, ciphertext):
        data = bytes(ciphertext)
        if len(data) % 16:
            raise ValueError("Data must be aligned to 16 byte blocks")
        out = bytearray()
        for off in range(0, len(data), 16):
            s = list(data[off:off + 16])
            _add_round_key(s, self._w, self._nr)
            for rnd in range(self._nr - 1, 0, -1):
                _inv_shift_rows(s)
                s = [_INV_SBOX[b] for b in s]
                _add_round_key(s, self._w, rnd)
                _inv_mix_columns(s)
            _inv_shift_rows(s)
            s = [_INV_SBOX[b] for b in s]
            _add_round_key(s, self._w, 0)
            out.extend(s)
        return bytes(out)


class _AesCbcBase(object):
    def __init__(self, key, iv):
        self._ecb = _AesEcboBase(key)
        self._iv = bytes(iv)
        self.block_size = block_size

    def encrypt(self, plaintext):
        data = bytes(plaintext)
        if len(data) % 16:
            raise ValueError("Data must be aligned to 16 byte blocks")
        out = bytearray()
        prev = self._iv
        for off in range(0, len(data), 16):
            blk = bytes(a ^ b for a, b in zip(data[off:off + 16], prev))
            prev = self._ecb.encrypt(blk)
            out.extend(prev)
        return bytes(out)

    def decrypt(self, ciphertext):
        data = bytes(ciphertext)
        if len(data) % 16:
            raise ValueError("Data must be aligned to 16 byte blocks")
        out = bytearray()
        prev = self._iv
        for off in range(0, len(data), 16):
            blk = data[off:off + 16]
            out.extend(bytes(a ^ b for a, b in zip(self._ecb.decrypt(blk), prev)))
            prev = blk
        return bytes(out)


def new(key, mode, iv=None, **kwargs):
    """与 pycryptodome 兼容的构造函数。"""
    if mode == MODE_ECB:
        return _AesEcboBase(key)
    if mode == MODE_CBC:
        if iv is None:
            raise ValueError("CBC mode requires an IV")
        return _AesCbcBase(key, iv)
    raise ValueError("Unsupported AES mode: %r" % (mode,))
