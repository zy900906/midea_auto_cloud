"""Regression tests for Colmo central AC room-heating controls."""

from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

MAPPING = (
    Path(__file__).resolve().parents[1] / "device_mapping" / "T0xAC.py"
)
COLMO_KEYS = (
    "22396961",
    "22396963",
    "22396965",
    "22396969",
    "22396973",
    "22397057",
    "22397059",
    "22397061",
    "22397063",
    "22397065",
    "22397067",
)


def _load_mapping():
    package_root = Path(__file__).resolve().parents[1]
    stubs = {
        name: mock.MagicMock()
        for name in (
            "homeassistant",
            "homeassistant.const",
            "homeassistant.components",
            "homeassistant.components.sensor",
            "homeassistant.components.binary_sensor",
            "homeassistant.components.switch",
        )
    }
    package_stubs = {
        "midea_auto_cloud": types.ModuleType("midea_auto_cloud"),
        "midea_auto_cloud.device_mapping": types.ModuleType(
            "midea_auto_cloud.device_mapping"
        ),
        "midea_auto_cloud.const": types.ModuleType("midea_auto_cloud.const"),
    }
    package_stubs["midea_auto_cloud"].__path__ = [str(package_root)]
    package_stubs["midea_auto_cloud.device_mapping"].__path__ = [
        str(package_root / "device_mapping")
    ]
    package_stubs["midea_auto_cloud.const"].CONCENTRATION_PARTS_PER_MILLION = (
        "ppm"
    )
    package_stubs[
        "midea_auto_cloud.const"
    ].CONCENTRATION_MICROGRAMS_PER_CUBIC_METER = "µg/m³"
    with mock.patch.dict(sys.modules, {**stubs, **package_stubs}):
        spec = importlib.util.spec_from_file_location(
            "midea_auto_cloud.device_mapping.T0xAC", MAPPING
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return (
            module.DEVICE_MAPPING,
            stubs["homeassistant.const"].Platform.SWITCH,
        )


class ColmoFloorHeatingMappingTest(unittest.TestCase):
    def test_room_heating_switch_uses_stop_warm(self):
        mapping, switch = _load_mapping()
        controls = mapping[COLMO_KEYS]["entities"][switch]
        room_heating = controls["room_heating"]

        self.assertEqual(room_heating["attribute"], "stop_warm")
        self.assertEqual(room_heating["rationale"], ["off", "on"])
        self.assertEqual(
            room_heating["condition"], {"eq": ["has_stop_warm", 1]}
        )
        self.assertEqual(
            room_heating["command_on"], {"water_model_power": "on"}
        )


if __name__ == "__main__":
    unittest.main()
