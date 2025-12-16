def _bits_from_hex(h):
    b = bytes.fromhex(h)
    bits = []
    for by in b:
        for i in range(8):
            bits.append((by >> (7 - i)) & 1)
    return bits

def embed(text, key_hex):
    bits = _bits_from_hex(key_hex)
    if not bits:
        return text
    res = []
    bi = 0
    for ch in text:
        res.append(ch)
        if ch == " ":
            bit = bits[bi % len(bits)]
            if bit == 1:
                res.append("\u200b")
            bi += 1
    return "".join(res)

def detect(text, key_hex):
    bits = _bits_from_hex(key_hex)
    if not bits:
        return 0.0
    total = 0
    hit = 0
    i = 0
    j = 0
    while i < len(text):
        ch = text[i]
        if ch == " ":
            bit = bits[j % len(bits)]
            total += 1
            if i + 1 < len(text) and text[i + 1] == "\u200b" and bit == 1:
                hit += 1
            if i + 1 < len(text) and text[i + 1] != "\u200b" and bit == 0:
                hit += 1
            j += 1
        i += 1
    return hit / total if total else 0.0