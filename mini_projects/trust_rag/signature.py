import hashlib

def sha256_hex(s):
    if isinstance(s, str):
        b = s.encode("utf-8")
    else:
        b = s
    return hashlib.sha256(b).hexdigest()

def doc_signature(text):
    return sha256_hex(text)