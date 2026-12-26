"""Ed25519 verification (SRS SDK-02).

Uses the maintained ``cryptography`` library when installed. Falls back to a
small pure-Python RFC 8032 verifier so the SDK also works in minimal
self-hosted installs with no third-party packages. Verification only: the SDK
never holds a private signing key.
"""

_Q = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _Q - 2, _Q)) % _Q
_I = pow(2, (_Q - 1) // 4, _Q)


def _xrecover(y):
    xx = (y * y - 1) * pow(_D * y * y + 1, _Q - 2, _Q)
    x = pow(xx, (_Q + 3) // 8, _Q)
    if (x * x - xx) % _Q != 0:
        x = (x * _I) % _Q
    if (x * x - xx) % _Q != 0:
        raise ValueError("point not on curve")
    if x % 2 != 0:
        x = _Q - x
    return x


_BY = (4 * pow(5, _Q - 2, _Q)) % _Q
_B = (_xrecover(_BY), _BY)


def _edwards(p, q):
    x1, y1 = p
    x2, y2 = q
    denom = pow(1 + _D * x1 * x2 * y1 * y2, _Q - 2, _Q)
    x3 = (x1 * y2 + x2 * y1) * denom % _Q
    denom = pow(1 - _D * x1 * x2 * y1 * y2, _Q - 2, _Q)
    y3 = (y1 * y2 + x1 * x2) * denom % _Q
    return x3, y3


def _scalarmult(p, e):
    if e == 0:
        return (0, 1)
    q = _scalarmult(p, e // 2)
    q = _edwards(q, q)
    if e & 1:
        q = _edwards(q, p)
    return q


def _decode_int(data):
    return int.from_bytes(data, "little")


def _decode_point(data):
    if len(data) != 32:
        raise ValueError("bad point length")
    bits = _decode_int(data)
    y = bits & ((1 << 255) - 1)
    sign = (bits >> 255) & 1
    if y >= _Q:
        raise ValueError("point out of range")
    x = _xrecover(y)
    if x & 1 != sign:
        x = _Q - x
    return (x, y)


def _pure_verify(public_key: bytes, signature: bytes, message: bytes) -> bool:
    import hashlib

    if len(public_key) != 32 or len(signature) != 64:
        return False
    try:
        a = _decode_point(public_key)
        r_point = _decode_point(signature[:32])
    except ValueError:
        return False
    s = _decode_int(signature[32:])
    if s >= _L:
        return False
    h = _decode_int(hashlib.sha512(signature[:32] + public_key + message).digest()) % _L
    # [S]B == R + [H(R,A,M)]A
    return _scalarmult(_B, s) == _edwards(r_point, _scalarmult(a, h))


def verify(public_key: bytes, signature: bytes, message: bytes) -> bool:
    """Return True iff ``signature`` is a valid Ed25519 signature of ``message``."""
    if len(public_key) != 32 or len(signature) != 64:
        return False
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        return _pure_verify(public_key, signature, message)
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, message)
        return True
    except InvalidSignature:
        return False
