"""X25519 key pairs for WireGuard (RFC 7748), so keys can be made without any extra program."""
import base64, secrets
P = 2 ** 255 - 19
def multiply(k, u):
    k = bytearray(k); k[0] &= 248; k[31] = k[31] & 127 | 64; k = int.from_bytes(k, "little"); u = int.from_bytes(u, "little") % 2 ** 255; a, b, c, d, swap = 1, 0, u, 1, 0
    for t in range(254, -1, -1):
        bit = k >> t & 1
        if swap ^ bit: a, c, b, d = c, a, d, b
        swap = bit; e, f = (a + b) % P, (a - b) % P; g, h = e * e % P, f * f % P; i = g - h; j, l = (c - d) * e % P, (c + d) * f % P
        c, d, a, b = (j + l) ** 2 % P, u * (j - l) ** 2 % P, g * h % P, i * (g + 121665 * i) % P
    if swap: a, b = c, d
    return (a * pow(b, P - 2, P) % P).to_bytes(32, "little")
text = lambda b: base64.b64encode(b).decode()
def public(private): return text(multiply(base64.b64decode(private), (9).to_bytes(32, "little")))
def private(): b = bytearray(secrets.token_bytes(32)); b[0] &= 248; b[31] = b[31] & 127 | 64; return text(bytes(b))
