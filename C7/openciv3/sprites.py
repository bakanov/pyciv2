"""Sprite descriptors ported from civ3/textures/resources and building_icons."""


from typing import TypedDict

from .atlas import crop_region


class Sprite(TypedDict):
    path: str
    crop_region: tuple[int, int, int, int]


class ResourceSprite(Sprite):
    shadows: bool


def resource_sprite(icon: int, *, small: bool = False) -> ResourceSprite:
    if small:
        return {
            "path": "Art/city screen/luxuryicons_small.pcx",
            "crop_region": crop_region("luxury", icon),
            "shadows": False,
        }

    return {
        "path": "Art/resources.pcx",
        "crop_region": crop_region("resource", icon),
        "shadows": False,
    }


def building_sprite(icon_row: int, *, small: bool = False) -> Sprite:

    sheet = "small" if small else "large"
    return {
        "path": f"Art/city screen/buildings-{sheet}.pcx",
        "crop_region": crop_region(f"building_{sheet}", icon_row),
    }
