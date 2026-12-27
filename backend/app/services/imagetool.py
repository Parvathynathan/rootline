"""Turns an uploaded picture into a clean JPEG. Runs as its own short-lived process with no access to the application's
settings, because the picture comes from outside and the libraries that decode it are native code.

    python -I imagetool.py        picture on stdin, JPEG on stdout

Making a new file also leaves out what phones hide in photos, such as the place where they were taken.
"""
import io
import sys

MAX_PIXELS, SIDE_PX = 60_000_000, 2000


def fail(message):
    sys.stdout.write(message)
    sys.exit(3)


def main():
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
        resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    except ImportError:  # Windows has no such limits; the caller's timeout still applies
        pass
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = None  # checked below, with a message a person can use
    try:
        im = Image.open(io.BytesIO(sys.stdin.buffer.read()), formats=["JPEG", "PNG", "WEBP"])
    except Exception:
        fail("This file is not a photo that can be used. Send a JPEG, PNG or WebP picture.")
    if im.width * im.height > MAX_PIXELS:
        fail("This photo is too large. Take it at a lower resolution.")
    try:
        im.draft("RGB", (SIDE_PX, SIDE_PX))  # lets a large JPEG decode at a reduced size
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
            im = im.convert("RGBA")
            page = Image.new("RGB", im.size, "white")
            page.paste(im, mask=im.getchannel("A"))
            im = page
        im = im.convert("RGB")
        im.thumbnail((SIDE_PX, SIDE_PX))
        out = io.BytesIO()
        Image.frombytes("RGB", im.size, im.tobytes()).save(out, "JPEG", quality=82)
    except Exception:
        fail("This photo is damaged and cannot be opened.")
    sys.stdout.buffer.write(out.getvalue())


main()
