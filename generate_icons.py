import os
from PIL import Image, ImageDraw
import numpy as np


def _remove_light_background(arr, threshold=242):
    """Convierte el fondo claro/blanco en transparente conservando bordes suaves."""
    rgb = arr[:, :, :3].astype(np.float32)
    # Distancia al blanco puro
    min_ch = rgb.min(axis=2)
    max_ch = rgb.max(axis=2)
    sat = max_ch - min_ch
    is_bg = (min_ch >= threshold) & (sat < 18)

    out = arr.copy()
    out[is_bg, 3] = 0
    # Suavizado anti-aliasing en píxeles casi blancos
    soft = (min_ch >= 215) & (min_ch < threshold) & (sat < 22)
    alpha_scale = np.clip((threshold - min_ch[soft]) / (threshold - 215), 0.0, 1.0)
    out[soft, 3] = (out[soft, 3].astype(np.float32) * alpha_scale).astype(np.uint8)
    return out


def _convert_to_dark_theme(arr):
    """Convierte trazos carbón/negros a #F8FAFC y realza el oro a #E5C76B manteniendo alfa."""
    out = arr.copy()
    alpha = out[:, :, 3]
    visible = alpha > 10

    r = out[:, :, 0].astype(np.float32)
    g = out[:, :, 1].astype(np.float32)
    b = out[:, :, 2].astype(np.float32)

    # Píxeles neutros oscuros (carbón / negro / gris) -> blanco marfil #F8FAFC
    sat = np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b)
    is_neutral_dark = visible & (sat < 35)
    out[is_neutral_dark, 0] = 248
    out[is_neutral_dark, 1] = 250
    out[is_neutral_dark, 2] = 252

    # Píxeles dorados/cálidos -> realzar brillo hacia oro claro #E5C76B
    is_gold = visible & (sat >= 35) & (r > b)
    out[is_gold, 0] = np.clip(r[is_gold] * 1.28 + 30, 0, 255).astype(np.uint8)
    out[is_gold, 1] = np.clip(g[is_gold] * 1.32 + 28, 0, 255).astype(np.uint8)
    out[is_gold, 2] = np.clip(b[is_gold] * 1.45 + 32, 0, 255).astype(np.uint8)

    return out


def _crop_non_transparent(pil_img, pad=20):
    arr = np.array(pil_img)
    coords = np.argwhere(arr[:, :, 3] > 15)
    if len(coords) == 0:
        return pil_img
    y0, x0 = coords.min(axis=0)
    y1, x1 = coords.max(axis=0)
    return pil_img.crop((
        max(0, x0 - pad),
        max(0, y0 - pad),
        min(pil_img.width, x1 + pad),
        min(pil_img.height, y1 + pad),
    ))


def _make_rounded_badge_icon(isotipo_rgba, size, padding_ratio=0.14, rounded=True):
    """Genera icono cuadrado (con o sin esquinas redondeadas y borde oro sutil) optimizado para pestañas claras/oscuras."""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0) if rounded else (255, 255, 255, 255))
    if rounded:
        mask = Image.new("L", (size, size), 0)
        draw_m = ImageDraw.Draw(mask)
        radius = max(3, int(size * 0.20))
        draw_m.rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)

        bg = Image.new("RGBA", (size, size), (255, 255, 255, 255))
        draw_bg = ImageDraw.Draw(bg)
        border_w = max(1, int(round(size * 0.025)))
        draw_bg.rounded_rectangle(
            (border_w // 2, border_w // 2, size - 1 - border_w // 2, size - 1 - border_w // 2),
            radius=radius,
            outline=(212, 175, 55, 255),
            width=border_w,
        )
        canvas = Image.composite(bg, canvas, mask)

    inner = int(size * (1 - 2 * padding_ratio))
    w, h = isotipo_rgba.size
    scale = min(inner / w, inner / h)
    new_w, new_h = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    resized = isotipo_rgba.resize((new_w, new_h), Image.Resampling.LANCZOS)

    ox = (size - new_w) // 2
    oy = (size - new_h) // 2
    canvas.paste(resized, (ox, oy), resized)
    return canvas


def generate_all_icons(source_path="static/img/logo.png"):
    if not os.path.exists(source_path):
        print(f"No se encontró imagen fuente en {source_path}.")
        return

    src = Image.open(source_path).convert("RGBA")
    arr = np.array(src)

    # 1. Logo completo transparente (Light y Dark)
    full_light_arr = _remove_light_background(arr)
    full_light_img = _crop_non_transparent(Image.fromarray(full_light_arr), pad=24)

    full_dark_arr = _convert_to_dark_theme(np.array(full_light_img))
    full_dark_img = Image.fromarray(full_dark_arr)

    full_light_img.save("static/img/logo_light.png")
    full_dark_img.save("static/img/logo_dark.png")

    # 2. Extraer únicamente el isotipo del frasco SS (banda superior de la imagen fuente)
    non_white = np.any(arr[:, :, :3] < 242, axis=2)
    row_has_ink = non_white.sum(axis=1) > 0
    # Buscar primer bloque vertical continuo (el frasco)
    y_start, y_end = 0, src.height
    in_band = False
    for y, has in enumerate(row_has_ink):
        if has and not in_band:
            in_band = True
            y_start = y
        elif not has and in_band:
            y_end = y
            break

    bottle_crop = src.crop((0, max(0, y_start - 15), src.width, min(src.height, y_end + 15)))
    bottle_light_arr = _remove_light_background(np.array(bottle_crop))
    isotipo_light = _crop_non_transparent(Image.fromarray(bottle_light_arr), pad=16)

    isotipo_dark_arr = _convert_to_dark_theme(np.array(isotipo_light))
    isotipo_dark = Image.fromarray(isotipo_dark_arr)

    isotipo_light.save("static/img/isotipo_light.png")
    isotipo_dark.save("static/img/isotipo_dark.png")

    os.makedirs("static/img/icons", exist_ok=True)

    # 3. Iconos PWA redondeados (any) y maskable (fondo blanco sólido con padding seguro)
    _make_rounded_badge_icon(isotipo_light, 512, padding_ratio=0.14, rounded=True).save("static/img/icons/icon-512x512.png")
    _make_rounded_badge_icon(isotipo_light, 192, padding_ratio=0.14, rounded=True).save("static/img/icons/icon-192x192.png")
    _make_rounded_badge_icon(isotipo_light, 512, padding_ratio=0.20, rounded=False).save("static/img/icons/icon-maskable-512x512.png")
    _make_rounded_badge_icon(isotipo_light, 192, padding_ratio=0.20, rounded=False).save("static/img/icons/icon-maskable-192x192.png")
    _make_rounded_badge_icon(isotipo_light, 180, padding_ratio=0.14, rounded=False).save("static/img/icons/apple-touch-icon.png")

    # 4. Favicons optimizados para pestañas claras y oscuras
    fav_48 = _make_rounded_badge_icon(isotipo_light, 48, padding_ratio=0.12, rounded=True)
    fav_32 = _make_rounded_badge_icon(isotipo_light, 32, padding_ratio=0.12, rounded=True)
    fav_16 = _make_rounded_badge_icon(isotipo_light, 16, padding_ratio=0.10, rounded=True)
    fav_64 = _make_rounded_badge_icon(isotipo_light, 64, padding_ratio=0.12, rounded=True)

    fav_48.save("static/img/icons/favicon-48x48.png")
    fav_32.save("static/img/icons/favicon-32x32.png")
    fav_16.save("static/img/icons/favicon-16x16.png")

    fav_64.save(
        "static/favicon.ico",
        format="ICO",
        append_images=[fav_48, fav_32, fav_16],
    )
    print("Iconos PWA e isotipos Light/Dark de PERFUMERÍA SS generados con éxito.")


if __name__ == "__main__":
    generate_all_icons()
