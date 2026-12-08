"""Compact channel artwork using only curated logo URLs, never caller URLs."""
import io
import struct
import zlib
from functools import lru_cache
from urllib.request import Request, build_opener, HTTPRedirectHandler
from private_tv.live_artwork import chunk

WIDTH, HEIGHT = 640, 360
MAX_W, MAX_H = 384, 216

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def fetch_logo(url):
    with build_opener(NoRedirect()).open(Request(url, headers={"User-Agent": "TV-P artwork/1.0"}), timeout=5) as response:
        data = response.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise ValueError("Logo too large")
    return data

def paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p-a), abs(p-b), abs(p-c)
    return a if pa <= pb and pa <= pc else b if pb <= pc else c

def decode_png(raw):
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Not PNG")
    offset, blocks, palette, transparency = 8, [], b"", b""
    w = h = depth = mode = 0
    while offset + 12 <= len(raw):
        size, kind = struct.unpack_from(">I4s", raw, offset)
        if offset + 12 + size > len(raw):
            raise ValueError("Truncated PNG")
        data = raw[offset+8:offset+8+size]
        offset += 12 + size
        if kind == b"IHDR":
            w,h,depth,mode,compression,filter_method,interlace = struct.unpack(">IIBBBBB", data)
            if not (0 < w <= 2048 and 0 < h <= 2048 and w*h <= 2000000) or compression or filter_method or interlace:
                raise ValueError("Unsupported PNG")
        elif kind == b"PLTE":
            palette = data
        elif kind == b"tRNS":
            transparency = data
        elif kind == b"IDAT":
            blocks.append(data)
        elif kind == b"IEND":
            break
    channels = {0:1,2:3,3:1,4:2,6:4}.get(mode)
    if not channels or not w or not h or depth not in (1,2,4,8) or (mode not in (0,3) and depth != 8):
        raise ValueError("Unsupported PNG format")
    stride = (w*channels*depth+7)//8
    bpp = max(1,(channels*depth+7)//8)
    expected = (stride+1)*h
    decoder = zlib.decompressobj()
    decoded = decoder.decompress(b"".join(blocks), expected+1)
    if len(decoded) != expected or not decoder.eof:
        raise ValueError("Invalid PNG data")
    previous = bytearray(stride)
    pixels = bytearray(w*h*4)
    for y in range(h):
        pos = y*(stride+1)
        f = decoded[pos]
        row = bytearray(decoded[pos+1:pos+1+stride])
        if f > 4:
            raise ValueError("Invalid PNG filter")
        if f:
            for x in range(stride):
                a = row[x-bpp] if x >= bpp else 0
                b = previous[x]
                c = previous[x-bpp] if x >= bpp else 0
                row[x] = (row[x] + (a if f==1 else b if f==2 else (a+b)//2 if f==3 else paeth(a,b,c))) & 255
        previous = row
        for x in range(w):
            if depth < 8:
                v = (row[x*depth//8] >> (8-depth-(x*depth)%8)) & ((1<<depth)-1)
            else:
                v = row[x*channels]
            if mode == 6:
                rgba = row[x*4:x*4+4]
            elif mode == 2:
                rgb = row[x*3:x*3+3]
                rgba = bytes(rgb) + bytes([0 if len(transparency)==6 and tuple(rgb)==struct.unpack(">HHH", transparency) else 255])
            elif mode == 3:
                rgb = palette[v*3:v*3+3]
                if len(rgb) != 3:
                    raise ValueError("Invalid palette")
                rgba = rgb + bytes([transparency[v] if v < len(transparency) else 255])
            elif mode == 4:
                rgba = bytes([v,v,v,row[x*2+1]])
            else:
                g = v*255//((1<<depth)-1)
                rgba = bytes([g,g,g,0 if len(transparency)==2 and v==int.from_bytes(transparency,"big") else 255])
            start = (y*w+x)*4
            pixels[start:start+4] = rgba
    return w,h,pixels

def normalize(raw):
    # Use Pillow if installed; the built-in PNG decoder covers most existing logos.
    try:
        from PIL import Image
    except ImportError:
        w,h,pixels = decode_png(raw)
    else:
        with Image.open(io.BytesIO(raw)) as image:
            if image.width*image.height > 2000000:
                raise ValueError("Logo too large")
            image = image.convert("RGBA")
            w,h = image.size
            pixels = image.tobytes()
    # Trim only fully transparent margins. Never distort or crop opaque artwork.
    left,top,right,bottom = w,h,0,0
    for y in range(h):
        for x in range(w):
            if pixels[(y*w+x)*4+3] > 8:
                left,top,right,bottom = min(left,x),min(top,y),max(right,x+1),max(bottom,y+1)
    if right <= left or bottom <= top:
        raise ValueError("Empty logo")
    sw,sh = right-left,bottom-top
    scale = min(MAX_W/sw, MAX_H/sh)
    dw,dh = max(1,int(sw*scale)),max(1,int(sh*scale))
    ox,oy = (WIDTH-dw)//2,(HEIGHT-dh)//2
    # Transparent, uniformly padded 16:9 tile. Nuvio supplies its own background.
    canvas = bytearray((WIDTH*4+1)*HEIGHT)
    for y in range(dh):
        sy = top+min(sh-1,int((y+.5)*sh/dh))
        for x in range(dw):
            sx = left+min(sw-1,int((x+.5)*sw/dw))
            start = (sy*w+sx)*4
            dest = (oy+y)*(WIDTH*4+1)+1+(ox+x)*4
            canvas[dest:dest+4] = pixels[start:start+4]
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR",struct.pack(">IIBBBBB",WIDTH,HEIGHT,8,6,0,0,0))
            + chunk(b"IDAT",zlib.compress(canvas,6)) + chunk(b"IEND",b""))

@lru_cache(maxsize=128)
def compact_logo(url):
    return normalize(fetch_logo(url))
