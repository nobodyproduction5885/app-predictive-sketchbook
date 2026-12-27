from __future__ import annotations

import math
from PIL import Image, ImageDraw

from .media import diagnostics, png_bytes
from .models import AssetCreate, ProjectCreate
from .store import Workspace


def sample_frame(index: int, count: int = 24) -> bytes:
    """A visibly labeled, deterministic test fixture, never substituted for AI generation."""
    image = Image.new("RGBA", (768, 768), (249, 247, 239, 255))
    draw = ImageDraw.Draw(image)
    ink, soft = (61, 66, 62, 255), (156, 155, 144, 255)
    # A friendly ink-and-graphite owl fixture used for review/export tests only.
    phase = math.sin(index / count * math.tau)
    dx = round(phase * 6)
    draw.ellipse((257, 640, 511, 659), fill=(226, 223, 213, 255))
    draw.rounded_rectangle((299 + dx, 330, 469 + dx, 642), radius=78, fill=(226, 222, 209, 255), outline=ink, width=3)
    draw.ellipse((314 + dx, 422, 454 + dx, 636), fill=(246, 242, 229, 255), outline=soft, width=2)
    draw.polygon([(260 + dx, 372), (238 + dx, 514), (281 + dx, 576), (320 + dx, 390)], fill=(220, 216, 203, 255), outline=ink, width=3)
    draw.polygon([(448 + dx, 391), (491 + dx, 575), (531 + dx, 516), (506 + dx, 369)], fill=(220, 216, 203, 255), outline=ink, width=3)
    for x in range(331, 451, 18):
        for y in range(460, 600, 25):
            draw.line([(x + dx, y), (x + dx + 5, y + 7), (x + dx + 10, y)], fill=soft, width=1)
    draw.polygon([(263 + dx, 245), (259 + dx, 152), (330 + dx, 213)], fill=(228, 225, 213, 255), outline=ink, width=3)
    draw.polygon([(438 + dx, 213), (509 + dx, 152), (505 + dx, 245)], fill=(228, 225, 213, 255), outline=ink, width=3)
    draw.ellipse((243 + dx, 193, 525 + dx, 432), fill=(236, 232, 219, 255), outline=ink, width=3)
    draw.ellipse((264 + dx, 238, 388 + dx, 375), fill=(251, 247, 232, 255), outline=soft, width=2)
    draw.ellipse((380 + dx, 238, 504 + dx, 375), fill=(251, 247, 232, 255), outline=soft, width=2)
    blink = index in {10, 11}
    for x in [326 + dx, 442 + dx]:
        draw.ellipse((x - 49, 261, x + 49, 359), outline=ink, width=4)
        if blink:
            draw.arc((x - 23, 294, x + 23, 316), 0, 180, fill=ink, width=4)
        else:
            draw.ellipse((x - 10 + round(phase * 2), 297, x + 10 + round(phase * 2), 322), fill=ink)
            draw.ellipse((x - 4, 299, x + 2, 305), fill=(255, 255, 255, 255))
    draw.arc((374 + dx, 293, 394 + dx, 317), 185, 350, fill=ink, width=3)
    draw.polygon([(371 + dx, 347), (397 + dx, 347), (384 + dx, 375)], fill=(171, 138, 90, 255), outline=ink)
    draw.line([(305 + dx, 378), (322 + dx, 388), (330 + dx, 380)], fill=soft, width=2)
    draw.line([(438 + dx, 380), (446 + dx, 388), (465 + dx, 378)], fill=soft, width=2)
    for x in [339, 424]:
        draw.line([(x, 632), (x - 17, 650), (x + 21, 650)], fill=ink, width=3)
    for offset in [3, 6]:
        draw.arc((245 + dx + offset, 196, 523 + dx, 433 - offset), 198, 333, fill=soft, width=1)
    return png_bytes(image)


def create_sample(workspace: Workspace) -> str:
    project_id, store = workspace.create(ProjectCreate(title="The curious professor · sample"))
    asset = store.add_asset(AssetCreate(name="Professor Owl", description="A curious graphite owl with round glasses.",
                                        identity="Round glasses, short beak, warm paper, two wings."))
    provenance = {"origin": "synthetic-test-fixture", "notice": "Hand-coded sample. Not AI-generated and not predictive output."}
    anchor = store.add_anchor(asset["id"], sample_frame(0), provenance)
    store.review_anchor(anchor["id"], "approved", store.asset(asset["id"])["revision"], "Sample anchor")
    images = [sample_frame(index) for index in range(24)]
    clip = store.add_clip(asset["id"], images, [2] * 24, 24, "A curious little pause", provenance,
                          {"diagnostics": diagnostics(images), "entry_state": "neutral", "exit_state": "neutral", "loop_requested": True})
    store.review_clip(clip["id"], "approved", store.asset(asset["id"])["revision"], "Sample review")
    return project_id
