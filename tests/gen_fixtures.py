#!/usr/bin/env python3
"""Generate the small binary test fixtures (idempotent).

The image fixtures are generated rather than only committed so a fresh
clone can recreate them with Pillow (see tests/requirements.txt):
  python3 tests/gen_fixtures.py           # create any missing fixture
  python3 tests/gen_fixtures.py --force   # regenerate all three
"""
import os
import sys

from PIL import Image, ImageDraw

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures')


def make_cat(path):
    img = Image.new('RGB', (480, 360), (238, 226, 205))
    d = ImageDraw.Draw(img)
    # Simple synthetic cat-like shapes (not a real pet photo): body, head,
    # ears, tail, eyes and stripes, centred with clear contrast.
    d.ellipse([150, 190, 350, 335], fill=(214, 132, 62))          # body
    d.ellipse([175, 70, 325, 220], fill=(226, 148, 74))           # head
    d.polygon([(190, 95), (205, 35), (240, 80)], fill=(214, 132, 62))
    d.polygon([(310, 95), (295, 35), (260, 80)], fill=(214, 132, 62))
    d.polygon([(198, 88), (207, 55), (228, 80)], fill=(245, 190, 170))
    d.polygon([(302, 88), (293, 55), (272, 80)], fill=(245, 190, 170))
    d.arc([320, 210, 430, 340], start=300, end=120, fill=(190, 110, 48), width=16)
    for x in (215, 250, 285):
        d.line([(x, 82), (x - 6, 112)], fill=(170, 96, 40), width=7)
    d.ellipse([212, 138, 232, 162], fill=(40, 32, 28))            # eyes
    d.ellipse([268, 138, 288, 162], fill=(40, 32, 28))
    d.polygon([(242, 176), (258, 176), (250, 188)], fill=(205, 110, 120))
    d.arc([228, 182, 272, 212], start=15, end=165, fill=(120, 70, 45), width=4)
    for y in (178, 190):
        d.line([(165, y), (225, y - 4)], fill=(120, 100, 85), width=3)
        d.line([(335, y), (275, y - 4)], fill=(120, 100, 85), width=3)
    img.save(path, 'JPEG', quality=88)


def main():
    force = '--force' in sys.argv
    os.makedirs(FIX, exist_ok=True)
    jobs = [
        ('cat-synthetic.jpg', make_cat),
        ('dark.png', lambda p: Image.new('RGB', (480, 360), (24, 22, 30)).save(p)),
        ('bright.png', lambda p: Image.new('RGB', (480, 360), (246, 240, 228)).save(p)),
    ]
    for name, make in jobs:
        path = os.path.join(FIX, name)
        if force or not os.path.exists(path):
            make(path)
            print('generated', os.path.relpath(path))
        else:
            print('kept', os.path.relpath(path))


if __name__ == '__main__':
    main()
