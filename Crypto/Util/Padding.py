"""PKCS#7 填充 / 去填充（替代 pycryptodome 的 Crypto.Util.Padding）。"""


def pad(data, block_size, style="pkcs7"):
    data = bytes(data)
    if isinstance(block_size, int):
        bs = block_size
    else:
        bs = getattr(block_size, "block_size", 16)
    if not 0 < bs < 256:
        raise ValueError("block_size must be in range(1, 256)")
    if len(data) % bs == 0 and style == "pkcs7":
        padding_len = bs
    else:
        padding_len = bs - (len(data) % bs)
    return data + bytes([padding_len]) * padding_len


def unpad(data, block_size, style="pkcs7"):
    data = bytes(data)
    if isinstance(block_size, int):
        bs = block_size
    else:
        bs = getattr(block_size, "block_size", 16)
    if not data:
        raise ValueError("Input data is empty")
    padding_len = data[-1]
    if padding_len < 1 or padding_len > min(bs, len(data)):
        raise ValueError("Padding is incorrect")
    if data[-padding_len:] != bytes([padding_len]) * padding_len:
        raise ValueError("Padding is incorrect")
    return data[:-padding_len]
