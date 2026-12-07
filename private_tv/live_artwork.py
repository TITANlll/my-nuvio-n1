"""Static LIVE TV artwork: 1920x1080 indexed PNG, no external dependencies."""
import base64
import struct
import zlib
from functools import lru_cache

# Rasterized bold sans-serif lettering; one-bit mask, 816 x 149.
MASK = "eNrN20FyozAQhWGptNBSR9BRdDQ4GkfhCCy1oNDYgwFhkLqbVzGwcE3I++tLUjU2SYgyKaVRZUd4neg+j59j3rwfs6PP35sfY6G9VekBpWcpPl/a1xuRrxTaW5UBUAaW4vLl/AZbKbS3KfMnmi17vlJoKcUDir9f2Z326ymWUmgpJQBKuF/Rr8cpP9XylUJLKQ2gNDVFfS8VXym0BSUBSpIrCVBSVWn2y0minLclpQWU9kFK2JZ6nvCV8/Zepasvd0f+Xkb7mfhtaeZncr7CaH+quO1Lb+bXcb7CaI+KBRT7BMVulzt2jvgKoz0qDlDcExSzXe647QxPYbRHxQOKrysaULRIGbdlK1WI9qgEQAl1Re2XSqIw2kyZAGWSKg2gNITS5MtJptBtpiRASU9Swrr8LAQK3f5W8evljlyh24OyPCtdUYrtbxW3XO7oz2uSQKHbg2IAxTxDscvljvn8Q6DQ7UGxgGIpxQCKESnDsuzkSr09KA5QHKXofNnKFLrNlQgoUaZ4QPGUovKlkil0mysjoIwyJWTL7YgsJZBKsy0nqXLWFpUJUCaeEgAliJXls7+i5G1RSYCSeIrfllGqnLV1JQFKeoiyPNMtz68S5aytKhpQNK1YQLEi5fNtbH9F+W6rigEUQysGUIxI6ddArny3VcUCiqUVvS1bqXLWlpUBUAaJ4gDF0YralkqqnLVlJQJK5Cnzi4O/pJy0lDIBysRQxtqSUEaeEpblKFeo9lsJgBJ4ygQoE0/xyzLKFar9VhpAaRiKAxQnUdL/5XBJqbbfSgKUxFAsoFiR0qr1t09ipdZ+KRpQNEcxy7KTK1S7VzpA6R6k/B+Z9Ye2IoVq90oPKD1LUYCiZIpdf5guVyrtz5X3k91VhWiPygQoE09xgOJYSpiX4xWFaPdKBJTIU14v3tFfVIj2qERAiSxlBJSRpzhAcSIlrDc3yJVK+3Pl/X837G7T4StEe4vSAErDUsy87K4oRLtXEqAknqIBRYuU7RY9uVJp/0zZfRef/5VEZbndHVr4GKSKAhT1GOV9l8Z6q7FQqbS3KAFQgkwZAWV8juIBxcuUCCjxOYoDFCdTBkAZOIoFFCtTekDpn6MYQDEypQOU7jmKBhQtU1pAaZ+j7P5eRqhU2j9S/gH3qFUv"

def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)

@lru_cache(maxsize=1)
def poster_png():
    width, height = 1920, 1080
    mask = zlib.decompress(base64.b64decode(MASK))
    assert len(mask) == 102 * 149
    stride = width + 1
    pixels = bytearray(stride * height)
    left = (width - (96 + 72 + 816)) // 2
    top = (height - 149) // 2
    for y in range(149):
        for x in range(816):
            if mask[y * 102 + x // 8] & (128 >> (x % 8)):
                pixels[(top + y) * stride + 1 + left + 168 + x] = 1
    for y in range(-48, 49):
        for x in range(-48, 49):
            if x*x + y*y <= 48*48:
                pixels[(540 + y) * stride + 1 + left + 48 + x] = 2
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0))
            + chunk(b"PLTE", bytes((16,16,16,255,255,255,255,48,48)))
            + chunk(b"IDAT", zlib.compress(pixels, 9)) + chunk(b"IEND", b""))
