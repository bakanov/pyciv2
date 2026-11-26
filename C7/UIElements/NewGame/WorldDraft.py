from dataclasses import replace
from secrets import randbelow

from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from openciv3.quick_start import QuickStartDraft, load_quick_start
from openciv3.runtime import services
from openciv3.world_generation import WorldSettings
from openciv3.world_size import WorldSize
from openciv3.world_shape import Landform
from openciv3.world_biomes import Temperature
from openciv3.world_elevation import WorldAge
from openciv3.world_vegetation import Climate

_ACTIVITIES = ('None', 'Sedentary', 'Roaming', 'Restless', 'Raging')


@gdclass
class WorldDraft(Node):
    _draft: QuickStartDraft
    _sizes: list[WorldSize]

    def OpenDraft(self) -> str:
        try:
            self._draft = load_quick_start(services().settings, randbelow(2147483647))
            self._sizes = list(self._draft.sizes)
            if self._draft.world.size not in self._sizes:
                self._sizes.append(self._draft.world.size)
            return ''
        except (OSError, ValueError, LookupError) as error:
            return str(error)

    def SizeCount(self) -> int:
        return len(self._sizes)

    def SizeName(self, index: int) -> str:
        return self._sizes[index].name

    def DefaultSize(self) -> int:
        return self._sizes.index(self._draft.world.size)

    def ActivityCount(self) -> int:
        return len(_ACTIVITIES)

    def ActivityName(self, index: int) -> str:
        return _ACTIVITIES[index]

    def DefaultActivity(self) -> str:
        return _ACTIVITIES[self._draft.world.barbarian_activity + 1]

    def DefaultLand(self) -> str:
        return self._draft.world.landform.value + str(self._draft.world.ocean_percent)

    def DefaultClimate(self) -> str:
        return self._draft.world.climate.value

    def DefaultTemperature(self) -> str:
        return self._draft.world.temperature.value

    def DefaultAge(self) -> str:
        return 'Billion' + str(int(self._draft.world.age))

    def Commit(self, seed: int, size: int, activity: str, land: str, ocean: int,
               climate: str, temperature: str, age: int) -> str:
        try:
            if not 0 <= size < len(self._sizes):
                raise ValueError('Select a world size')
            world = WorldSettings(self._sizes[size], randbelow(2147483647) if seed == -1 else seed, Landform(land), ocean, WorldAge(age),
                                  Climate(climate), Temperature(temperature), _ACTIVITIES.index(activity) - 1)
            world.validate()
            services().pending_setup = replace(self._draft, world=world)
            return ''
        except (ValueError, IndexError) as error:
            return str(error)
