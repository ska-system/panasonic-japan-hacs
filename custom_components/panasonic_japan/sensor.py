"""Sensor platform for Panasonic Japan."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import ATTR_APPLIANCE_ID, ATTR_PRODUCT_CODE, DOMAIN
from .coordinator import PanasonicDataUpdateCoordinator
from .data import PanasonicConfigEntry
from .entity import PanasonicEntity
from .utils import is_fridge_eoj, is_rice_cooker_eoj


def _parse_hhmm_minutes(time_str: Any) -> int | None:
    """Parse 'HH:MM' string into total minutes, returning None on invalid input."""
    if not isinstance(time_str, str) or ":" not in time_str:
        return None
    parts = time_str.strip().split(":", 1)
    try:
        hours = int(parts[0])
        minutes = int(parts[1])
    except ValueError:
        return None
    if hours < 0 or minutes < 0:
        return None
    return hours * 60 + minutes


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PanasonicConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Panasonic Japan sensors from a config entry."""
    coordinators = entry.runtime_data.coordinators

    sensors = []
    for coordinator in coordinators.values():
        if is_fridge_eoj(coordinator.eoj):
            sensors.append(PanasonicCostReductionSensor(coordinator))
            sensors.append(PanasonicOperationModeSensor(coordinator))

            if coordinator.is_function_supported("firmwareUpdate", default=True):
                sensors.append(PanasonicFirmwareSensor(coordinator))
            if coordinator.is_function_supported("coolOven", default=True):
                sensors.append(PanasonicCoolovenStateSensor(coordinator))
            if coordinator.is_function_supported("doorOpenInfo", default=True):
                sensors.append(PanasonicDoorOpenSensor(coordinator))
            if (coordinator.data or {}).get("mac_address"):
                sensors.append(PanasonicMacAddressSensor(coordinator))
        elif is_rice_cooker_eoj(coordinator.eoj):
            sensors.append(PanasonicRiceCookerStatusSensor(coordinator))
            sensors.append(PanasonicRiceCookerTimeSensor(coordinator))

    async_add_entities(sensors)


class PanasonicSensor(PanasonicEntity, SensorEntity):
    """Base class for Panasonic sensors."""

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        """Return extra state attributes."""
        data = self.coordinator.data or {}
        return {
            ATTR_APPLIANCE_ID: data.get("appliance_id", self.coordinator.appliance_id),
            ATTR_PRODUCT_CODE: data.get("product_code", self.coordinator.product_code),
        }


class PanasonicCostReductionSensor(PanasonicSensor):
    """Sensor for electricity cost reduction."""

    _attr_translation_key = "electricity_cost_reduction"
    _attr_native_unit_of_measurement = "yen"
    _attr_icon = "mdi:currency-jpy"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: PanasonicDataUpdateCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.appliance_id}_cost_reduction"

    @property
    def native_value(self) -> int:
        """Return the cost reduction in yen."""
        data = self.coordinator.data or {}
        electricity_data = data.get("electricity", {})
        return electricity_data.get("current_reduction_amount", 0)

    @property
    def extra_state_attributes(self) -> dict:
        """Return extra state attributes."""
        attrs = super().extra_state_attributes
        data = self.coordinator.data or {}
        electricity_data = data.get("electricity", {})
        attrs.update(
            {
                "last_month_reduction": electricity_data.get(
                    "lastmonth_reduction_amount", 0
                ),
                "last_year_reduction": electricity_data.get(
                    "lastyear_reduction_amount", 0
                ),
            }
        )
        return attrs


class PanasonicOperationModeSensor(PanasonicSensor):
    """Sensor for operation mode."""

    _attr_translation_key = "operation_mode"
    _attr_icon = "mdi:air-conditioner"

    def __init__(self, coordinator: PanasonicDataUpdateCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.appliance_id}_operation_mode"

    @property
    def native_value(self) -> str:
        """Return the operation mode."""
        data = self.coordinator.data or {}
        device_status = data.get("device_status", {})
        return device_status.get("operation_mode", "unknown")

    @property
    def extra_state_attributes(self) -> dict:
        """Return extra state attributes."""
        attrs = super().extra_state_attributes
        data = self.coordinator.data or {}
        device_status = data.get("device_status", {})
        attrs.update(
            {
                "winter_setting": device_status.get("winter_setting_status", False),
                "house_sitting": device_status.get("house_sitting_status", False),
                "pre_cooling": device_status.get("pre_cooling_status", False),
                "outage_prepare": device_status.get("outage_prepare_status", False),
            }
        )
        ai_econavi_conditions = data.get("ai_econavi_conditions")
        if isinstance(ai_econavi_conditions, dict) and ai_econavi_conditions:
            attrs["ai_econavi_conditions"] = ai_econavi_conditions
        return attrs


class PanasonicFirmwareSensor(PanasonicSensor):
    """Sensor for firmware version."""

    _attr_translation_key = "firmware_version"
    _attr_icon = "mdi:chip"

    def __init__(self, coordinator: PanasonicDataUpdateCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.appliance_id}_firmware_version"

    @property
    def native_value(self) -> str:
        """Return the firmware version."""
        data = self.coordinator.data or {}
        device_status = data.get("device_status", {})
        return device_status.get("firmware_current_version", "unknown")

    @property
    def extra_state_attributes(self) -> dict:
        """Return extra state attributes."""
        attrs = super().extra_state_attributes
        data = self.coordinator.data or {}
        device_status = data.get("device_status", {})
        attrs.update(
            {
                "latest_version": device_status.get("firmware_latest_version", ""),
                "update_status": device_status.get("firmware_update_status", ""),
            }
        )
        return attrs


class PanasonicCoolovenStateSensor(PanasonicSensor):
    """Representation of a Panasonic Cooloven State Sensor."""

    _attr_translation_key = "cooloven_state"
    _attr_icon = "mdi:fire"

    def __init__(self, coordinator: PanasonicDataUpdateCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.appliance_id}_cooloven_state"

    @property
    def native_value(self) -> str:
        """Return the state of the sensor."""
        data = self.coordinator.data or {}
        device_status = data.get("device_status", {})
        return device_status.get("cooloven_mode", "off")

class PanasonicDoorOpenSensor(PanasonicSensor):
    """Sensor for door open count."""

    _attr_icon = "mdi:door-open"
    _attr_translation_key = "door_open_count"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: PanasonicDataUpdateCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.appliance_id}_door_open_count"

    @property
    def native_value(self) -> int:
        """Return the open count for the current day."""
        data = self.coordinator.data or {}
        door_data = data.get("door_open_info", {})
        
        # 週間リストから本日の日付に一致するデータを抽出
        weekly_list = door_data.get("weekly", {}).get("door_open_list", [])
        today_str = dt_util.now().strftime('%Y-%m-%d')
        
        entry = next((item for item in weekly_list if item.get("date") == today_str), None)
        return entry.get("open_count", 0) if entry else 0

    @property
    def extra_state_attributes(self) -> dict:
        """Return extra state attributes with weekly history and average."""
        attrs = super().extra_state_attributes
        data = self.coordinator.data or {}
        door_data = data.get("door_open_info", {})
        
        weekly_data = door_data.get("weekly", {})
        attrs.update({
            "weekly_door_open_list": weekly_data.get("door_open_list", []),
            "average_open_count": weekly_data.get("average_open_count", 0),
        })
        return attrs


class PanasonicMacAddressSensor(PanasonicSensor):
    """Diagnostic sensor for refrigerator MAC address."""

    _attr_translation_key = "mac_address"
    _attr_icon = "mdi:lan"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: PanasonicDataUpdateCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.appliance_id}_mac_address"

    @property
    def native_value(self) -> str | None:
        """Return the refrigerator MAC address."""
        mac_address = (self.coordinator.data or {}).get("mac_address")
        return mac_address if isinstance(mac_address, str) and mac_address else None


class PanasonicRiceCookerSensor(PanasonicSensor):
    """Base class for Panasonic rice cooker sensors."""

    def _operation_status(self) -> dict[str, Any]:
        """Return rice cooker operation status dict from coordinator data."""
        data = self.coordinator.data or {}
        op_status = data.get("operation_status")
        if isinstance(op_status, dict):
            return op_status
        device_status = data.get("device_status")
        return device_status if isinstance(device_status, dict) else {}


class PanasonicRiceCookerStatusSensor(PanasonicRiceCookerSensor):
    """Sensor for rice cooker operation status."""

    _attr_translation_key = "rc_operation_status"
    _attr_icon = "mdi:rice"

    def __init__(self, coordinator: PanasonicDataUpdateCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.appliance_id}_rc_operation_status"

    @property
    def native_value(self) -> str | None:
        """Return the current operation status name or ID."""
        status = self._operation_status().get("status")
        if not isinstance(status, dict):
            return None
        name = status.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
        status_id = status.get("id")
        return str(status_id) if status_id is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes from RCOperationStatusEntity."""
        attrs: dict[str, Any] = dict(super().extra_state_attributes)
        op_status = self._operation_status()
        status = op_status.get("status")
        attrs.update(
            {
                "status_id": status.get("id") if isinstance(status, dict) else None,
                "time": op_status.get("time"),
                "reservation_changeable_time": op_status.get("reservationChangeableTime"),
            }
        )
        cooking_props = op_status.get("cookingProperties")
        if isinstance(cooking_props, dict):
            attrs.update(
                {
                    "course_name": cooking_props.get("courseName"),
                    "recipe_name": cooking_props.get("recipeName"),
                    "how_to_cook_id": cooking_props.get("howToCookId"),
                    "rice_brand_id": cooking_props.get("riceBrandId"),
                    "rice_type_id": cooking_props.get("riceTypeId"),
                    "volume": cooking_props.get("volume"),
                    "setting_volume": cooking_props.get("settingVolume"),
                    "water_volume": cooking_props.get("waterVolume"),
                }
            )
        remaining = op_status.get("remainingAmount")
        if isinstance(remaining, dict):
            attrs.update(
                {
                    "remaining_rice": remaining.get("rice"),
                    "remaining_water": remaining.get("water"),
                }
            )
        return attrs


class PanasonicRiceCookerTimeSensor(PanasonicRiceCookerSensor):
    """Sensor for rice cooker remaining, warm-keeping, or reservation time."""

    _attr_translation_key = "rc_time"
    _attr_icon = "mdi:timer-outline"

    def __init__(self, coordinator: PanasonicDataUpdateCoordinator) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.appliance_id}_rc_time"

    @property
    def native_value(self) -> str | None:
        """Return the raw HH:MM time string from operation status."""
        time_val = self._operation_status().get("time")
        if isinstance(time_val, str) and time_val.strip():
            return time_val.strip()
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return parsed minutes and reservation time metadata."""
        attrs: dict[str, Any] = dict(super().extra_state_attributes)
        op_status = self._operation_status()
        status = op_status.get("status")
        time_val = op_status.get("time")
        attrs.update(
            {
                "status_id": status.get("id") if isinstance(status, dict) else None,
                "reservation_changeable_time": op_status.get("reservationChangeableTime"),
                "time_minutes": _parse_hhmm_minutes(time_val),
            }
        )
        return attrs