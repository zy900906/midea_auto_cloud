"""Shared floor-heating and outdoor-unit entities for Colmo central AC."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any, NamedTuple

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberMode,
)
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
    UpdateFailed,
)

from .const import DOMAIN
from .core.logger import MideaLogger

_LOGGER = logging.getLogger(__name__)

SHARED_QUERIES = (
    {},
    {"query_type": "water_model_run_status"},
    {"query_type": "out_run_status"},
)

WATER_FAULT_KEYS = (
    "dc_pump_stall_protection",
    "in_outdoor_fault",
    "indoor_e_parameter_water_heat",
    "indoor_e_water_heat",
    "standby_anti_freezing_fault",
    "standby_anti_freezing_protection",
    "t2w_fault",
    "temp_sensor_drop_fault",
    "tr_in_fault",
    "tr_out_fault",
    "tw1_fault",
    "tw1b_fault",
    "tw_in_fault",
    "tw_out_fault",
    "water_switch_fault",
    "water_templow_protection",
)

OUTDOOR_FAULT_KEYS = (
    "cold_fault",
    "compressor_current_circuit",
    "compressor_high_temp_protect",
    "compressor_lose_speed_protect",
    "compressor_over_current",
    "compressor_position_protect",
    "compressor_start",
    "compressor_temp_protect",
    "compressor_zero_protect",
    "condenser_high_temp_fre_limit",
    "current_fre_limit",
    "exhaust_high_temp_fre_limit",
    "four_way_valve_crossing",
    "four_way_valve_crossing_protect",
    "grid_protect",
    "in_out_ability_mismatch",
    "indoor_communication_lost",
    "new_wind_transport",
    "out_341_sync",
    "out_current_protect",
    "out_main_drive_transport",
    "out_voltage_project",
    "outdoor_e",
    "outdoor_fan_lose_speed",
    "outdoor_ipm",
    "pfc_fre_limit",
    "pfc_switch_stop",
    "phase_lost_protect",
    "refrigerant_tube_condensation",
    "sensor_cold_temp",
    "sensor_high_pressure",
    "sensor_inhale_temp",
    "sensor_low_pressure",
    "sensor_refrigerant_pipe_temp",
    "sensor_spray_enthalpy_enter_temp",
    "sensor_spray_enthalpy_out_temp",
    "sensor_t3",
    "sensor_t4",
    "sensor_tp",
    "system_pressure_high_fre_limit",
    "system_pressure_high_protect",
    "system_pressure_low_fre_limit",
    "system_pressure_low_protect",
    "system_pressure_protect",
    "voltage_fre_limit",
    "water_model_prevent_cold_protect",
)

FAULT_KEYS = WATER_FAULT_KEYS + OUTDOOR_FAULT_KEYS


class SharedFloorHeatingData(NamedTuple):
    """Shared data snapshot from one central AC controller."""

    attributes: dict[str, Any]
    connected: bool


class SharedFloorHeatingCoordinator(
    DataUpdateCoordinator[SharedFloorHeatingData]
):
    """Poll the shared water system and outdoor unit exactly once."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        cloud: Any,
        source_coordinator: Any,
    ) -> None:
        device = source_coordinator.device
        refresh_seconds = max(
            180, int(getattr(device, "_refresh_interval", 180) or 180)
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{device.device_name} shared floor heating",
            update_interval=timedelta(seconds=refresh_seconds),
            always_update=True,
        )
        self.cloud = cloud
        self.source_coordinator = source_coordinator
        self.source_device_id = device.device_id
        self._consecutive_failures = 0
        self._common_state_primed = False

    async def _async_update_data(self) -> SharedFloorHeatingData:
        attributes: dict[str, Any] = (
            dict(self.data.attributes) if self.data else {}
        )
        attributes.update(self.source_coordinator.device.attributes or {})
        successful_queries = 0

        queries = (
            SHARED_QUERIES
            if not self._common_state_primed
            else SHARED_QUERIES[1:]
        )
        for query in queries:
            try:
                result = await asyncio.wait_for(
                    self.cloud.get_device_status(self.source_device_id, query),
                    timeout=45,
                )
            except asyncio.TimeoutError:
                MideaLogger.warning(
                    "Shared floor-heating query timed out "
                    f"for {self.source_device_id}: {query}"
                )
                continue
            except Exception as err:
                MideaLogger.warning(
                    "Shared floor-heating query failed "
                    f"for {self.source_device_id}: {query}: {err}"
                )
                continue

            if isinstance(result, dict):
                attributes.update(result)
                successful_queries += 1

        if successful_queries:
            self._consecutive_failures = 0
            self._common_state_primed = True
            return SharedFloorHeatingData(attributes=attributes, connected=True)

        self._consecutive_failures += 1
        if self.data is not None and self._consecutive_failures < 3:
            return SharedFloorHeatingData(
                attributes=dict(self.data.attributes),
                connected=self.data.connected,
            )
        raise UpdateFailed(
            "No response from the shared floor-heating controller "
            f"({self.source_device_id})"
        )

    async def async_control(self, attributes: dict[str, Any]) -> None:
        """Send a command through the selected indoor controller."""
        await self.source_coordinator.async_set_attributes(attributes)
        current = dict(self.data.attributes) if self.data else {}
        current.update(attributes)
        self.async_set_updated_data(
            SharedFloorHeatingData(attributes=current, connected=True)
        )


class SharedFloorHeatingEntity(
    CoordinatorEntity[SharedFloorHeatingCoordinator]
):
    """Base entity for the virtual shared floor-heating device."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SharedFloorHeatingCoordinator,
        config_entry: ConfigEntry,
        entity_key: str,
        *,
        entity_category: EntityCategory | None = None,
    ) -> None:
        super().__init__(coordinator)
        self._config_entry = config_entry
        self._attr_unique_id = (
            f"{DOMAIN}.{config_entry.entry_id}.floor_heating.{entity_key}".lower()
        )
        self._attr_translation_key = entity_key
        if entity_category is not None:
            self._attr_entity_category = entity_category
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{config_entry.entry_id}_floor_heating")},
            name="地暖",
            manufacturer="Midea",
            model="中央空调共享地暖模块",
        )

    @property
    def available(self) -> bool:
        connected = bool(
            self.coordinator.last_update_success
            and self.coordinator.data
            and self.coordinator.data.connected
        )
        return connected and any(
            key in self.floor_attributes
            for key in ("water_model_power", "has_water_model")
        )

    @property
    def floor_attributes(self) -> dict[str, Any]:
        if not self.coordinator.data:
            return {}
        return self.coordinator.data.attributes

    @staticmethod
    def _is_on(value: Any) -> bool:
        if isinstance(value, str):
            return value.lower() in {"1", "on", "true", "yes"}
        return value in (1, True)

    @staticmethod
    def _as_float(value: Any) -> float | None:
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None


class FloorHeatingPowerSwitch(SharedFloorHeatingEntity, SwitchEntity):
    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_icon = "mdi:home-thermometer"

    @property
    def is_on(self) -> bool:
        return self._is_on(self.floor_attributes.get("water_model_power"))

    async def async_turn_on(self) -> None:
        await self.coordinator.async_control(
            {
                "water_model_power": "on",
                "water_model_go_out": "off",
                "water_model_clean": "off",
            }
        )

    async def async_turn_off(self) -> None:
        await self.coordinator.async_control(
            {
                "water_model_power": "off",
                "water_model_go_out": "off",
                "water_model_ptc": "off",
                "water_model_power_save": "off",
                "water_model_clean": "off",
            }
        )


class FloorHeatingAutoWaterSwitch(SharedFloorHeatingEntity, SwitchEntity):
    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_icon = "mdi:water-sync"

    @property
    def is_on(self) -> bool:
        return self._is_on(
            self.floor_attributes.get("water_model_temperature_auto")
        )

    async def async_turn_on(self) -> None:
        await self.coordinator.async_control(
            {
                "water_model_temperature_auto": "on",
                "water_model_go_out": "off",
                "water_temp_linkage_switch": 0,
            }
        )

    async def async_turn_off(self) -> None:
        await self.coordinator.async_control(
            {"water_model_temperature_auto": "off"}
        )


class FloorHeatingAuxHeatSwitch(SharedFloorHeatingEntity, SwitchEntity):
    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_icon = "mdi:radiator"

    @property
    def is_on(self) -> bool:
        return self._is_on(self.floor_attributes.get("water_model_ptc"))

    async def async_turn_on(self) -> None:
        await self.coordinator.async_control(
            {
                "water_model_ptc": "on",
                "water_model_power_save": "off",
            }
        )

    async def async_turn_off(self) -> None:
        await self.coordinator.async_control({"water_model_ptc": "off"})


class FloorHeatingEnergySaveSwitch(SharedFloorHeatingEntity, SwitchEntity):
    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_icon = "mdi:leaf"

    @property
    def is_on(self) -> bool:
        return self._is_on(
            self.floor_attributes.get("water_model_power_save")
        )

    async def async_turn_on(self) -> None:
        await self.coordinator.async_control(
            {
                "water_model_power_save": "on",
                "water_model_ptc": "off",
            }
        )

    async def async_turn_off(self) -> None:
        await self.coordinator.async_control(
            {"water_model_power_save": "off"}
        )


class FloorHeatingGoOutSwitch(SharedFloorHeatingEntity, SwitchEntity):
    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_icon = "mdi:home-export-outline"

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._previous_temperature: float | None = None

    @property
    def is_on(self) -> bool:
        return self._is_on(self.floor_attributes.get("water_model_go_out"))

    async def async_turn_on(self) -> None:
        self._previous_temperature = self._as_float(
            self.floor_attributes.get("water_model_temperature_set")
        )
        await self.coordinator.async_control(
            {
                "water_model_go_out": "on",
                "water_model_temperature_set": 25,
                "water_model_temperature_auto": "off",
                "water_temp_linkage_switch": 0,
            }
        )

    async def async_turn_off(self) -> None:
        command: dict[str, Any] = {"water_model_go_out": "off"}
        if self._previous_temperature is not None:
            command["water_model_temperature_set"] = self._previous_temperature
        await self.coordinator.async_control(command)


class FloorHeatingTargetTemperatureNumber(
    SharedFloorHeatingEntity, NumberEntity
):
    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_native_min_value = 25
    _attr_native_max_value = 60
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_mode = NumberMode.BOX
    _attr_icon = "mdi:water-thermometer"

    @property
    def native_value(self) -> float | None:
        return self._as_float(
            self.floor_attributes.get("water_model_temperature_set")
        )

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_control(
            {
                "water_model_temperature_set": value,
                "water_model_temperature_auto": "off",
                "water_model_go_out": "off",
                "water_temp_linkage_switch": 0,
            }
        )


class FloorHeatingTemperatureSensor(SharedFloorHeatingEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: SharedFloorHeatingCoordinator,
        config_entry: ConfigEntry,
        entity_key: str,
        attribute: str,
    ) -> None:
        super().__init__(coordinator, config_entry, entity_key)
        self._attribute = attribute

    @property
    def native_value(self) -> float | None:
        return self._as_float(self.floor_attributes.get(self._attribute))


class FloorHeatingTemperatureDeltaSensor(
    SharedFloorHeatingEntity, SensorEntity
):
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:delta"

    @property
    def native_value(self) -> float | None:
        supply = self._as_float(
            self.floor_attributes.get("tw1_out_water_temp")
        )
        return_temperature = self._as_float(
            self.floor_attributes.get("tw1_in_water_temp")
        )
        if supply is None or return_temperature is None:
            return None
        return round(supply - return_temperature, 2)


class FloorHeatingOutdoorModeSensor(SharedFloorHeatingEntity, SensorEntity):
    _attr_icon = "mdi:hvac"

    @property
    def native_value(self) -> int | None:
        value = self.floor_attributes.get("out_mode")
        try:
            return int(value)
        except (TypeError, ValueError):
            return None


class FloorHeatingFaultBinarySensor(
    SharedFloorHeatingEntity, BinarySensorEntity
):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:alert-circle-outline"

    @property
    def is_on(self) -> bool:
        return any(
            self._is_on(self.floor_attributes.get(key)) for key in FAULT_KEYS
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            key: self.floor_attributes[key]
            for key in FAULT_KEYS
            if key in self.floor_attributes
        }


def _get_floor_heating_coordinator(
    hass: HomeAssistant, config_entry: ConfigEntry
) -> SharedFloorHeatingCoordinator | None:
    return (
        hass.data.get(DOMAIN, {})
        .get("accounts", {})
        .get(config_entry.entry_id, {})
        .get("floor_heating_coordinator")
    )


def create_shared_floor_heating_coordinator(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    bucket: dict[str, Any],
    cloud: Any,
) -> SharedFloorHeatingCoordinator | None:
    """Select one central AC controller and create the shared coordinator."""
    candidates: list[Any] = []
    for coordinator in (bucket.get("coordinator_map") or {}).values():
        device = getattr(coordinator, "device", None)
        if (
            device is not None
            and device.device_type == 0xAC
            and device.category == "central-air-conditioner"
        ):
            candidates.append(coordinator)

    if not candidates:
        return None

    candidates.sort(
        key=lambda coordinator: (
            not bool(getattr(coordinator.device, "connected", False)),
            str(coordinator.device.device_id),
        )
    )
    source_coordinator = candidates[0]
    MideaLogger.info(
        "Using "
        f"{source_coordinator.device.device_name} "
        f"({source_coordinator.device.device_id}) as the shared "
        "floor-heating controller"
    )
    return SharedFloorHeatingCoordinator(
        hass=hass,
        config_entry=config_entry,
        cloud=cloud,
        source_coordinator=source_coordinator,
    )


async def async_add_floor_heating_switches(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = _get_floor_heating_coordinator(hass, config_entry)
    if coordinator is None:
        return
    async_add_entities(
        [
            FloorHeatingPowerSwitch(
                coordinator, config_entry, "floor_heating_power"
            ),
            FloorHeatingAutoWaterSwitch(
                coordinator, config_entry, "floor_heating_auto_water"
            ),
            FloorHeatingAuxHeatSwitch(
                coordinator, config_entry, "floor_heating_aux_heat"
            ),
            FloorHeatingEnergySaveSwitch(
                coordinator, config_entry, "floor_heating_energy_save"
            ),
            FloorHeatingGoOutSwitch(
                coordinator, config_entry, "floor_heating_go_out"
            ),
        ]
    )


async def async_add_floor_heating_numbers(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = _get_floor_heating_coordinator(hass, config_entry)
    if coordinator is None:
        return
    async_add_entities(
        [
            FloorHeatingTargetTemperatureNumber(
                coordinator,
                config_entry,
                "floor_heating_target_water_temperature",
            )
        ]
    )


async def async_add_floor_heating_sensors(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = _get_floor_heating_coordinator(hass, config_entry)
    if coordinator is None:
        return
    async_add_entities(
        [
            FloorHeatingTemperatureSensor(
                coordinator,
                config_entry,
                "floor_heating_current_water_temperature",
                "tw1_out_water_temp",
            ),
            FloorHeatingTemperatureSensor(
                coordinator,
                config_entry,
                "floor_heating_return_water_temperature",
                "tw1_in_water_temp",
            ),
            FloorHeatingTemperatureSensor(
                coordinator,
                config_entry,
                "floor_heating_secondary_water_temperature",
                "tw_out_water_temp",
            ),
            FloorHeatingTemperatureDeltaSensor(
                coordinator,
                config_entry,
                "floor_heating_temperature_delta",
            ),
            FloorHeatingTemperatureSensor(
                coordinator,
                config_entry,
                "outdoor_temperature",
                "outdoor_temperature",
            ),
            FloorHeatingOutdoorModeSensor(
                coordinator,
                config_entry,
                "floor_heating_outdoor_mode",
            ),
        ]
    )


async def async_add_floor_heating_binary_sensors(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = _get_floor_heating_coordinator(hass, config_entry)
    if coordinator is None:
        return
    async_add_entities(
        [
            FloorHeatingFaultBinarySensor(
                coordinator,
                config_entry,
                "floor_heating_fault",
            )
        ]
    )
