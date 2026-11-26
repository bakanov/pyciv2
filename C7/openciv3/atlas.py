"""Pixel coordinates in the Civ III sprite sheets."""


def crop_region(layout: str, index: int, era: int = 0, kind: str = "") -> tuple[int, int, int, int]:
    if layout == "resource":
        return (index % 6 * 50, index // 6 * 50, 50, 50)
    if layout == "luxury":
        if index < 8:
            raise ValueError("Invalid small resource icon index")
        return ((index - 8) * 22, 0, 22, 22)
    if layout == "building_small":
        return (33, 33 + index * 33, 32, 32)
    if layout == "building_large":
        return (33, 33 + index * 41, 50, 40)
    if layout == "unit":
        return (1 + index % 14 * 33, 1 + index // 14 * 33, 32, 32)
    if layout == "terrain":
        return (index % 9 * 128, index // 9 * 64, 128, 64)
    if layout == "city":
        return (index * 166, era * 95, 166, 95)
    if layout == "advisor":
        column = {"Happy": 0, "Angry": 1, "Sad": 2, "Surprised": 3}[kind]
        return (1 + column * 150, (era + 1) * 150 - 110, 149, 110)
    if layout == "citizen":
        if kind == "specialist":
            return (1 + 50 * era, 801 + (index - 1) * 50, 48, 48)
        row = {"Content": 0, "Happy": 1, "Unhappy": 3}[kind]
        return (1, 1 + (4 * era + row) * 50, 48, 48)
    if layout == "border":
        row = {"NORTHWEST": 0, "NORTHEAST": 1, "SOUTHWEST": 2, "SOUTHEAST": 3}[kind]
        return (index * 128, row * 72, 128, 72)
    if layout == "leader":
        return (era * 115, 115, 115, 115)
    raise ValueError("Unknown sprite sheet layout: " + layout)
