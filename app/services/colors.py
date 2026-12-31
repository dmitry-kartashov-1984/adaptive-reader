"""Цветовая шкала результатов: фиолетовый — 100 % верно, красный — 0 %."""

from __future__ import annotations

NEUTRAL_COLOR = {
    "background": "hsl(220 12% 93%)",
    "border": "hsl(220 10% 72%)",
    "text": "hsl(220 15% 28%)",
}


def ratio_to_color(ratio: float | None) -> dict[str, str]:
    """Линейно переводит долю верных ответов 0..1 в оттенок HSL (0° красный → 270° фиолетовый)."""

    if ratio is None:
        return dict(NEUTRAL_COLOR)
    clamped = max(0.0, min(1.0, float(ratio)))
    hue = 270.0 * clamped
    return {
        "background": f"hsl({hue:.0f} 72% 88%)",
        "border": f"hsl({hue:.0f} 55% 56%)",
        "text": f"hsl({hue:.0f} 45% 22%)",
    }


__all__ = ["NEUTRAL_COLOR", "ratio_to_color"]
