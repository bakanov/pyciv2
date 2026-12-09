"""Rebuild the original road atlas and worker icon for the merchant edition."""

from pathlib import Path

from PIL import Image, ImageDraw

# These are half-tile vectors in the map renderer's atlas order.
DIRECTIONS = ((32, -16), (64, 0), (32, 16), (0, 32),
              (-32, 16), (-64, 0), (-32, -16), (0, -32))
COLORS = (
    (88, 76, 52), (122, 105, 71), (92, 88, 76), (124, 120, 104),
    (143, 140, 123), (155, 151, 133), (171, 166, 145), (188, 182, 158),
)


def stone_surface() -> Image.Image:
    image = Image.new('L', (128, 64), 2)
    draw = ImageDraw.Draw(image)
    for row, y in enumerate(range(0, 64, 4)):
        for column, x in enumerate(range(-7 + 3 * (row % 2), 128, 7)):
            color = 3 + (column * 13 + row * 17 + column * row * 7) % 4
            width = 4 + (column * 7 + row * 11) % 2
            draw.rounded_rectangle((x + 1, y + 1, x + width + 1, y + 3), radius=1, fill=color)
            draw.line((x + 2, y + 1, x + width, y + 1), fill=color + 1)
    return image


def road_tile(links: int, stone: Image.Image) -> Image.Image:
    center = (64, 32)
    arms = [(center, (64 + x, 32 + y)) for index, (x, y) in enumerate(DIRECTIONS) if links & (1 << index)]
    tile = Image.new('L', (128, 64), 255)
    for width, color in ((10, 0), (8, 1)):
        edge = ImageDraw.Draw(tile)
        radius = width // 2
        edge.ellipse((64 - radius, 32 - radius, 63 + radius, 31 + radius), fill=color)
        for arm in arms:
            edge.line(arm, width=width, fill=color)
    surface = Image.new('1', (128, 64))
    draw = ImageDraw.Draw(surface)
    draw.ellipse((61, 29, 66, 34), fill=1)
    for arm in arms:
        draw.line(arm, width=6, fill=1)
    tile.paste(stone, (0, 0), surface)
    return tile


def main() -> None:
    output = Path(__file__).resolve().parents[1] / 'C7/native/merchant_art'
    output.mkdir(exist_ok=True)
    atlas = Image.new('P', (16 * 128, 16 * 64), 255)
    palette = [component for rgb in COLORS for component in rgb]
    atlas.putpalette([*palette, *([0] * (765 - len(palette))), 255, 0, 255])
    stone = stone_surface()
    for mask in range(256):
        tile = road_tile(mask, stone)
        atlas.paste(Image.frombytes('P', tile.size, tile.tobytes()), (mask % 16 * 128, mask // 16 * 64))
    atlas.save(output / 'cobblestone.pcx')

    icon = Image.new('RGBA', (32, 30))
    draw = ImageDraw.Draw(icon)
    draw.rounded_rectangle((1, 1, 30, 28), radius=4, fill='#284644', outline='#ac996e')
    for row in range(4):
        for column in range(3):
            x = 5 + column * 7 + (row % 2)
            y = 6 + row * 4
            draw.rounded_rectangle((x, y, x + 5, y + 3), radius=1,
                                   fill=COLORS[3 + (row + column * 3) % 4] + (255,))
    icon.save(output / 'cobblestone_order.png')


if __name__ == '__main__':
    main()
