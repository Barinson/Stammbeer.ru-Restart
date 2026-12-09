from __future__ import annotations

import re
from io import BytesIO
from urllib.parse import urlsplit

import qrcode
from PIL import Image, ImageDraw

from app.modules.encyclopedia.service import beer_path


def public_origin(content: dict) -> str:
    value = str(content["site"].get("site_public_base_url") or "").strip().rstrip("/")
    try:
        origin = urlsplit(value)
        # The CMS origin is authoritative. Never use the request host or a local app URL.
        if (origin.scheme == "https"
                and re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}", origin.netloc)
                and not re.search(r"(?:^|[.-])(?:dev|preview|stage|staging|test|sandbox)(?:[.-])", origin.netloc)
                and not origin.path and not origin.query and not origin.fragment
                and not origin.netloc.endswith((".localhost", ".local", ".test", ".example", ".invalid",
                                                ".onrender.com", ".ngrok.app", ".ngrok-free.app", ".vercel.app",
                                                ".chatgpt.site", ".codex.site", ".trycloudflare.com"))):
            return value
    except ValueError:
        pass
    return ""


def generate(url: str, extension: str) -> bytes:
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    qr.add_data(url)
    matrix = qr.get_matrix()
    width = len(matrix)
    if extension == "svg":
        path = "".join(
            f"M{x} {y}h1v1h-1z" for y, row in enumerate(matrix) for x, dark in enumerate(row) if dark
        )
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{width}" '
                f'viewBox="0 0 {width} {width}" shape-rendering="crispEdges">'
                f'<rect width="{width}" height="{width}" fill="#fff"/><path fill="#000" d="{path}"/></svg>').encode()
    size = 1024
    scale = size // width
    offset = (size - width * scale) // 2
    image = Image.new("1", (size, size), 1)
    draw = ImageDraw.Draw(image)
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                left, top = offset + x * scale, offset + y * scale
                draw.rectangle((left, top, left + scale - 1, top + scale - 1), fill=0)
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def permanent_url(content: dict, slug: str) -> str:
    origin = public_origin(content)
    return origin + beer_path(slug) if origin else ""
