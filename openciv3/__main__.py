"""Inspect a Conquests scenario using the Python importer."""
import argparse
import json

from .scenario import Scenario
from .sprites import resource_sprite


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", help="path to the Conquests BIQ")
    parser.add_argument("--encoding", default="cp1252", help="use cp1251 for Russian Evolution")
    args = parser.parse_args()
    scenario = Scenario.load(args.scenario, args.encoding)
    result = {
        "title": scenario.title,
        "description": scenario.description,
        "sections": {key: len(rows) for key, rows in scenario.sections.items()},
        "resources": [
            {"name": name, "prerequisite_index": index, "technology": tech, "sprite": resource_sprite(icon)}
            for name, icon, index, tech in scenario.resources()
        ],
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
