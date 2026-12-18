"""Generate high-contrast 1080x1080 social media deal cards using Pillow."""

from __future__ import annotations

import io
import logging
import os
from pathlib import Path
from typing import Optional

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

logger = logging.getLogger(__name__)

CANVAS_SIZE = (1080, 1080)
BG_COLOR = (11, 13, 20)  # #0b0d14
CARD_SHADOW_COLOR = (0, 0, 0, 165)

EMERALD_BADGE = (16, 185, 129)  # #10b981
CORAL_BADGE = (239, 68, 68)  # #ef4444

STEAM_BG = (27, 40, 56)  # #1b2838
STEAM_BORDER = (102, 192, 244)  # #66c0f4
EPIC_BG = (42, 42, 42)  # #2a2a2a
EPIC_BORDER = (255, 255, 255)  # #ffffff

TEXT_WHITE = (248, 250, 252)
TEXT_MUTED = (148, 163, 184)
DIVIDER_COLOR = (30, 41, 59)

FONT_BOLD_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]

FONT_REGULAR_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
]

DEFAULT_OUTPUT_PATH = Path("output/deal_card.jpg")
HTTP_TIMEOUT = 15


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = FONT_BOLD_CANDIDATES if bold else FONT_REGULAR_CANDIDATES
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    logger.warning("No bundled TrueType font found; falling back to Pillow default font.")
    return ImageFont.load_default()


def _download_image(url: str, timeout: int = HTTP_TIMEOUT) -> Optional[Image.Image]:
    if not url:
        return None
    try:
        resp = requests.get(
            url,
            timeout=timeout,
            headers={"User-Agent": "GameDealsBot/1.0 (+https://github.com)"},
        )
        resp.raise_for_status()
        img = Image.open(io.BytesIO(resp.content)).convert("RGB")
        return img
    except Exception as exc:
        logger.warning("Failed to download thumbnail (%s): %s", url, exc)
        return None


def _build_placeholder_image(size: tuple[int, int] = (920, 430)) -> Image.Image:
    img = Image.new("RGB", size, (22, 27, 42))
    draw = ImageDraw.Draw(img)
    w, h = size
    for y in range(h):
        shade = int(20 + (y / h) * 18)
        draw.line([(0, y), (w, y)], fill=(shade, shade + 6, shade + 22))
    return img


def _make_blurred_backdrop(source: Image.Image) -> Image.Image:
    backdrop = ImageOps.fit(source, CANVAS_SIZE, method=Image.Resampling.LANCZOS)
    backdrop = backdrop.filter(ImageFilter.GaussianBlur(radius=38)).convert("RGBA")

    # Dark obsidian tint overlay
    overlay = Image.new("RGBA", CANVAS_SIZE, (*BG_COLOR, 195))
    backdrop = Image.alpha_composite(backdrop, overlay)

    # Vertical gradient to anchor bottom typography in solid obsidian
    grad = Image.new("RGBA", CANVAS_SIZE, (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grad)
    w, h = CANVAS_SIZE
    for y in range(h):
        if y < 480:
            alpha = int(40 * (y / 480))
        else:
            progress = min(1.0, (y - 480) / 420)
            alpha = int(40 + 215 * progress)
        gdraw.line([(0, y), (w, y)], fill=(*BG_COLOR, alpha))
    backdrop = Image.alpha_composite(backdrop, grad)
    return backdrop


def _fit_contain_artwork(source: Image.Image, target_size: tuple[int, int]) -> Image.Image:
    """Fit full artwork inside target_size without cropping over a subtle dark blurred fill."""
    fill_bg = ImageOps.fit(
        source,
        target_size,
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.2),
    ).filter(ImageFilter.GaussianBlur(radius=22)).convert("RGBA")
    tint = Image.new("RGBA", target_size, (*BG_COLOR, 145))
    frame = Image.alpha_composite(fill_bg, tint)

    contained = ImageOps.contain(source, target_size, method=Image.Resampling.LANCZOS).convert("RGBA")
    paste_x = (target_size[0] - contained.width) // 2
    paste_y = (target_size[1] - contained.height) // 2
    frame.paste(contained, (paste_x, paste_y), contained)
    return frame.convert("RGB")



def _rounded_mask(size: tuple[int, int], radius: int) -> Image.Image:
    scale = 2
    w, h = size
    mask = Image.new("L", (w * scale, h * scale), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle(
        [(0, 0), (w * scale - 1, h * scale - 1)],
        radius=radius * scale,
        fill=255,
    )
    return mask.resize(size, Image.Resampling.LANCZOS)


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
    max_lines: int = 2,
) -> list[str]:
    words = text.strip().split()
    if not words:
        return ["Untitled Deal"]

    lines: list[str] = []
    current = ""
    for idx, word in enumerate(words):
        candidate = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
            if len(lines) == max_lines - 1:
                remainder = " ".join(words[idx:])
                # Truncate remainder cleanly with ellipsis if needed
                if draw.textbbox((0, 0), remainder, font=font)[2] <= max_width:
                    lines.append(remainder)
                else:
                    trimmed = remainder
                    while trimmed and draw.textbbox((0, 0), trimmed + "…", font=font)[2] > max_width:
                        trimmed = trimmed[:-1].rstrip()
                    lines.append((trimmed or word) + "…")
                return lines

    if current:
        if len(lines) < max_lines:
            if draw.textbbox((0, 0), current, font=font)[2] > max_width:
                trimmed = current
                while trimmed and draw.textbbox((0, 0), trimmed + "…", font=font)[2] > max_width:
                    trimmed = trimmed[:-1].rstrip()
                lines.append(trimmed + "…")
            else:
                lines.append(current)

    return lines[:max_lines]


def _draw_pill(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    bg_color: tuple[int, int, int],
    text_color: tuple[int, int, int] = TEXT_WHITE,
    border_color: Optional[tuple[int, int, int]] = None,
    border_width: int = 2,
    pad_x: int = 28,
    pad_y: int = 16,
    radius: int = 18,
    align_right: bool = False,
) -> tuple[int, int, int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]

    pw = tw + pad_x * 2
    ph = th + pad_y * 2

    x1 = xy[0] - pw if align_right else xy[0]
    y1 = xy[1]
    x2 = x1 + pw
    y2 = y1 + ph

    draw.rounded_rectangle(
        [(x1, y1), (x2, y2)],
        radius=radius,
        fill=bg_color,
        outline=border_color,
        width=border_width if border_color else 0,
    )
    tx = x1 + pad_x - bbox[0]
    ty = y1 + pad_y - bbox[1]
    draw.text((tx, ty), text, font=font, fill=text_color)
    return (x1, y1, x2, y2)


def _format_price(value: float) -> str:
    if value <= 0:
        return "FREE"
    return f"${value:.2f}"


def generate_deal_card(
    title: str,
    store_name: str,
    normal_price: float,
    sale_price: float,
    savings_pct: float,
    thumb_url: Optional[str] = None,
    image_path: Optional[str | Path] = None,
    output_path: str | Path = DEFAULT_OUTPUT_PATH,
) -> Path:
    """Generate a 1080x1080 deal card image and save it to ``output_path``."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    is_free = sale_price <= 0.001 or savings_pct >= 99.9
    savings_int = 100 if is_free else max(1, min(99, round(savings_pct)))

    source_img: Optional[Image.Image] = None
    if image_path and Path(image_path).exists():
        try:
            source_img = Image.open(image_path).convert("RGB")
        except Exception as exc:
            logger.warning("Failed to open local image (%s): %s", image_path, exc)
    if source_img is None:
        source_img = _download_image(thumb_url or "")
    if source_img is None:
        source_img = _build_placeholder_image()

    # 1. Backdrop
    canvas = _make_blurred_backdrop(source_img)
    draw = ImageDraw.Draw(canvas)

    # 2. Top-bar badges (Store pill on left, Discount badge on right)
    badge_font = _load_font(28, bold=True)
    discount_font = _load_font(30, bold=True)

    store_upper = store_name.strip().upper()
    if "EPIC" in store_upper:
        store_label = "EPIC GAMES"
        store_bg = EPIC_BG
        store_border = EPIC_BORDER
    else:
        store_label = "STEAM"
        store_bg = STEAM_BG
        store_border = STEAM_BORDER

    _draw_pill(
        draw,
        xy=(60, 52),
        text=store_label,
        font=badge_font,
        bg_color=store_bg,
        border_color=store_border,
        border_width=2,
        pad_x=28,
        pad_y=15,
        radius=30,
    )

    if is_free:
        discount_text = "FREE 100% OFF"
        discount_bg = EMERALD_BADGE
    else:
        discount_text = f"-{savings_int}% OFF"
        discount_bg = CORAL_BADGE

    _draw_pill(
        draw,
        xy=(1020, 52),
        text=discount_text,
        font=discount_font,
        bg_color=discount_bg,
        pad_x=30,
        pad_y=15,
        radius=30,
        align_right=True,
    )

    # 3. Centered game header artwork with soft drop shadow & thin accent border
    art_w, art_h = 960, 480
    art_x = (CANVAS_SIZE[0] - art_w) // 2
    art_y = 160
    art_radius = 24

    art_fitted = _fit_contain_artwork(source_img, (art_w, art_h))
    art_mask = _rounded_mask((art_w, art_h), art_radius)

    # Soft shadow layer
    shadow = Image.new("RGBA", CANVAS_SIZE, (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    sdraw.rounded_rectangle(
        [(art_x - 4, art_y + 10), (art_x + art_w + 4, art_y + art_h + 22)],
        radius=art_radius + 4,
        fill=CARD_SHADOW_COLOR,
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=18))
    canvas = Image.alpha_composite(canvas, shadow)

    # Paste rounded artwork
    canvas.paste(art_fitted.convert("RGBA"), (art_x, art_y), art_mask)

    # Thin accent border
    draw = ImageDraw.Draw(canvas)
    border_col = EMERALD_BADGE if is_free else (71, 85, 105)
    draw.rounded_rectangle(
        [(art_x, art_y), (art_x + art_w, art_y + art_h)],
        radius=art_radius,
        outline=border_col,
        width=3,
    )

    # 4. Typography section (Game title + Prices + Footer)
    content_x = 60
    max_text_w = CANVAS_SIZE[0] - 120

    # Auto-scale title slightly if very long
    title_font = _load_font(54, bold=True)
    title_lines = _wrap_text(draw, title, title_font, max_text_w, max_lines=2)
    if len(title_lines) == 2 and draw.textbbox((0, 0), title_lines[1], font=title_font)[2] > max_text_w * 0.94:
        title_font = _load_font(46, bold=True)
        title_lines = _wrap_text(draw, title, title_font, max_text_w, max_lines=2)

    title_y = 688
    line_height = int((title_font.size if hasattr(title_font, "size") else 48) * 1.24)
    for idx, line in enumerate(title_lines):
        draw.text((content_x, title_y + idx * line_height), line, font=title_font, fill=TEXT_WHITE)

    # Price row
    price_y = 852
    orig_font = _load_font(40, bold=False)
    sale_font = _load_font(68, bold=True)

    orig_text = _format_price(normal_price) if normal_price > 0 else ""
    sale_text = "FREE" if is_free else _format_price(sale_price)
    sale_color = EMERALD_BADGE if is_free else TEXT_WHITE

    cursor_x = content_x
    if orig_text and not (normal_price <= 0):
        orig_bbox = draw.textbbox((0, 0), orig_text, font=orig_font)
        orig_h = orig_bbox[3] - orig_bbox[1]
        sale_bbox_ref = draw.textbbox((0, 0), sale_text, font=sale_font)
        sale_h = sale_bbox_ref[3] - sale_bbox_ref[1]

        orig_draw_y = price_y + (sale_h - orig_h) // 2 + 4
        draw.text((cursor_x, orig_draw_y), orig_text, font=orig_font, fill=TEXT_MUTED)

        # Crisp strikethrough line centered over original price
        strike_y = orig_draw_y + orig_bbox[1] + orig_h // 2 + 1
        strike_x1 = cursor_x + orig_bbox[0] - 4
        strike_x2 = cursor_x + orig_bbox[2] + 4
        draw.line([(strike_x1, strike_y), (strike_x2, strike_y)], fill=CORAL_BADGE, width=4)

        cursor_x += (orig_bbox[2] - orig_bbox[0]) + 34

    sale_bbox = draw.textbbox((0, 0), sale_text, font=sale_font)
    draw.text((cursor_x, price_y - sale_bbox[1] + 6), sale_text, font=sale_font, fill=sale_color)

    # Divider & Footer
    draw.line([(content_x, 962), (CANVAS_SIZE[0] - content_x, 962)], fill=DIVIDER_COLOR, width=2)
    footer_font = _load_font(24, bold=False)
    footer_text = "Limited-time deal • Check first comment / link in bio"
    draw.text((content_x, 984), footer_text, font=footer_font, fill=TEXT_MUTED)

    canvas.convert("RGB").save(out, format="JPEG", quality=95, optimize=True)
    logger.info("Generated deal card at %s", out)
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    generate_deal_card(
        title="Sample Epic Adventure Game: Ultimate Edition",
        store_name="STEAM",
        normal_price=39.99,
        sale_price=5.99,
        savings_pct=85.0,
        output_path=DEFAULT_OUTPUT_PATH,
    )
