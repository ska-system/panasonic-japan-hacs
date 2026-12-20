"""Tests for Rice Cooker (EOJ 03BB) Phase 1 read-only integration."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.const import EntityCategory

from custom_components.panasonic_japan.api import (
    PanasonicAPI,
    PanasonicAuthError,
    PanasonicMaintenanceError,
)
from custom_components.panasonic_japan.binary_sensor import (
    RICE_COOKER_BINARY_SENSORS,
    PanasonicDeviceErrorBinarySensor,
    PanasonicRiceCookerBinarySensor,
    async_setup_entry as setup_binary_sensors,
)
from custom_components.panasonic_japan.const import KAPF_API_BASE_URL, KAPF_USER_AGENT
from custom_components.panasonic_japan.coordinator import PanasonicDataUpdateCoordinator
from custom_components.panasonic_japan.handlers import (
    APIHandlerFactory,
    RiceCookerHandler,
)
from custom_components.panasonic_japan.sensor import (
    PanasonicRiceCookerStatusSensor,
    PanasonicRiceCookerTimeSensor,
    async_setup_entry as setup_sensors,
)
from custom_components.panasonic_japan.switch import async_setup_entry as setup_switches
from custom_components.panasonic_japan.utils import is_fridge_eoj, is_rice_cooker_eoj
from tests.test_api import MockClientResponse, create_mock_session


def test_is_rice_cooker_eoj():
    """Verify EOJ helper matches 03BB case-insensitively and rejects others."""
    assert is_rice_cooker_eoj("03BB") is True
    assert is_rice_cooker_eoj("03bb") is True
    assert is_rice_cooker_eoj("03B7") is False
    assert is_rice_cooker_eoj("03FA") is False
    assert is_rice_cooker_eoj(None) is False
    assert is_fridge_eoj("03BB") is False


async def test_api_async_get_rc_operation_status_success_and_headers(
    rc_operation_status_sample,
):
    """POST rc/devices/properties/operationStatus uses KAPF headers without X-Reizo-Date."""
    session = create_mock_session(
        MockClientResponse(status=200, json_data=rc_operation_status_sample)
    )
    api = PanasonicAPI(session=session, access_token="tok_rc")

    result = await api.async_get_rc_operation_status("rc_001+xyz/1")
    assert result["status"]["id"] == 1
    assert result["errorInfo"] is None

    call = session.request.call_args
    assert call.args[0] == "POST"
    assert call.args[1] == f"{KAPF_API_BASE_URL}/rc/devices/properties/operationStatus"
    assert call.kwargs["json"] == {"applianceId": "rc_001+xyz/1"}
    headers = call.kwargs["headers"]
    assert "X-Reizo-Date" not in headers
    assert headers["User-Agent"] == KAPF_USER_AGENT
    assert headers["Content-Type"] == "application/json"
    assert headers["Authorization"] == "Bearer tok_rc"


async def test_api_async_get_rc_operation_status_204_and_errors():
    """204 returns {}, while 401 and 503 propagate auth/maintenance errors."""
    api_204 = PanasonicAPI(
        session=create_mock_session(MockClientResponse(status=204)),
        access_token="tok",
    )
    assert await api_204.async_get_rc_operation_status("rc_001") == {}

    api_401 = PanasonicAPI(
        session=create_mock_session(MockClientResponse(status=401)),
        access_token="tok",
    )
    with pytest.raises(PanasonicAuthError):
        await api_401.async_get_rc_operation_status("rc_001")

    api_503 = PanasonicAPI(
        session=create_mock_session(MockClientResponse(status=503)),
        access_token="tok",
    )
    with pytest.raises(PanasonicMaintenanceError):
        await api_503.async_get_rc_operation_status("rc_001")


async def test_rice_cooker_handler_normal_and_error(
    rc_operation_status_sample, rc_operation_status_error_sample
):
    """RiceCookerHandler normalizes errorInfo for both normal and error payloads."""
    api = MagicMock(spec=PanasonicAPI)
    api.async_get_rc_operation_status = AsyncMock(return_value=rc_operation_status_sample)
    handler = APIHandlerFactory.create("03BB", api)
    assert isinstance(handler, RiceCookerHandler)

    normal_data = await handler.fetch_all_data("rc_001")
    assert normal_data["operation_status"] == rc_operation_status_sample
    assert normal_data["error_info"] == {
        "errors": [],
        "error_codes": [],
        "error_messages": [],
        "error_count": 0,
        "has_error": False,
    }

    # Placeholder errorInfo with zero/empty strings is safely ignored
    placeholder = dict(rc_operation_status_sample)
    placeholder["errorInfo"] = {
        "deviceErrorNumber": 0,
        "deviceErrorType": "",
        "deviceErrorTitle": "",
        "deviceErrorMessage": "",
        "deviceErrorImageUrl": "",
    }
    api.async_get_rc_operation_status = AsyncMock(return_value=placeholder)
    placeholder_data = await handler.fetch_all_data("rc_001")
    assert placeholder_data["error_info"]["has_error"] is False
    assert placeholder_data["error_info"]["error_count"] == 0

    # Active errorInfo (U10) is adapted cleanly
    api.async_get_rc_operation_status = AsyncMock(
        return_value=rc_operation_status_error_sample
    )
    err_data = await handler.fetch_all_data("rc_001")
    assert err_data["error_info"] == {
        "errors": [
            {
                "error_code": "U10",
                "error_message": "ふたをしっかり閉めてください",
                "error_title": "ふたが開いています",
                "image_url": "https://example.invalid/errors/u10.png",
            }
        ],
        "error_codes": ["U10"],
        "error_messages": ["ふたをしっかり閉めてください"],
        "error_count": 1,
        "has_error": True,
    }


def test_coordinator_normalize_error_info_accepts_rc_error_info():
    """Coordinator._normalize_error_info handles both adapted and raw errorInfo dicts."""
    # Adapted empty
    assert PanasonicDataUpdateCoordinator._normalize_error_info({"errors": []}) == {
        "errors": [],
        "error_codes": [],
        "error_messages": [],
        "error_count": 0,
        "has_error": False,
    }
    # Raw RCOperationStatusEntity.errorInfo (resolved/empty message)
    resolved_raw = {
        "deviceErrorNumber": 0,
        "deviceErrorType": "",
        "deviceErrorTitle": "",
        "deviceErrorMessage": "エラーは解消されています。",
    }
    norm_resolved = PanasonicDataUpdateCoordinator._normalize_error_info(resolved_raw)
    assert norm_resolved["has_error"] is False
    assert norm_resolved["error_count"] == 0

    # Raw RCOperationStatusEntity.errorInfo active error (single-digit zero-padded)
    active_raw = {
        "deviceErrorNumber": 5,
        "deviceErrorType": "H",
        "deviceErrorTitle": "本体異常",
        "deviceErrorMessage": "サービスへお問い合わせください",
    }
    norm_active = PanasonicDataUpdateCoordinator._normalize_error_info(active_raw)
    assert norm_active["has_error"] is True
    assert norm_active["error_count"] == 1
    assert norm_active["error_codes"] == ["H05"]
    assert norm_active["error_messages"] == ["サービスへお問い合わせください"]


async def test_coordinator_fetch_all_with_rice_cooker(rc_operation_status_error_sample):
    """Coordinator with EOJ 03BB uses RiceCookerHandler and normalizes error_info."""
    hass = MagicMock()
    entry = MagicMock()
    entry.entry_id = "entry_rc"
    entry.data = {"push_term_id": "term_1"}
    api = MagicMock(spec=PanasonicAPI)
    api.async_get_rc_operation_status = AsyncMock(
        return_value=rc_operation_status_error_sample
    )

    coordinator = PanasonicDataUpdateCoordinator(
        hass,
        entry,
        {"appliance_id": "rc_001", "product_code": "SR-VSX101", "eoj": "03BB"},
        api,
    )
    assert isinstance(coordinator.handler, RiceCookerHandler)

    data = await coordinator._fetch_all()
    assert data["appliance_id"] == "rc_001"
    assert data["eoj"] == "03BB"
    assert data["error_info"]["has_error"] is True
    assert data["error_info"]["error_codes"] == ["U10"]


async def test_multi_appliance_entity_setup_isolation(
    rc_operation_status_sample, rc_operation_status_error_sample
):
    """Multi-appliance setup creates fridge entities for 03B7, RC entities for 03BB, none for 03AC."""
    hass = MagicMock()

    fridge_coord = MagicMock(spec=PanasonicDataUpdateCoordinator)
    fridge_coord.appliance_id = "fridge_001"
    fridge_coord.product_code = "NR-F607HPX"
    fridge_coord.eoj = "03B7"
    fridge_coord.data = {
        "device_status": {"operation_mode": "econavi"},
        "electricity": {},
        "door_open_info": {},
        "device_error": {"error_list": []},
        "mac_address": "AA:BB:CC:DD:EE:FF",
    }
    fridge_coord.is_function_supported = MagicMock(return_value=True)

    rc_coord = MagicMock(spec=PanasonicDataUpdateCoordinator)
    rc_coord.appliance_id = "rc_001"
    rc_coord.product_code = "SR-VSX101"
    rc_coord.eoj = "03BB"
    rc_coord.data = {
        "operation_status": {
            **rc_operation_status_sample,
            "status": {"id": 3, "name": "炊飯中"},
            "time": "00:35",
            "isChildLock": True,
            "notEnoughWater": False,
            "notEnoughRice": None,
        },
        "device_status": {},
        "error_info": RiceCookerHandler.adapt_error_info(None),
    }
    rc_coord.is_function_supported = MagicMock(return_value=True)

    ac_coord = MagicMock(spec=PanasonicDataUpdateCoordinator)
    ac_coord.appliance_id = "ac_001"
    ac_coord.product_code = "NF-AC1000"
    ac_coord.eoj = "03AC"
    ac_coord.data = {}

    entry = MagicMock()
    entry.runtime_data.coordinators = {
        "fridge_001": fridge_coord,
        "rc_001": rc_coord,
        "ac_001": ac_coord,
    }

    sensors = []
    await setup_sensors(hass, entry, sensors.extend)
    rc_sensors = [s for s in sensors if s.appliance_id == "rc_001"]
    fridge_sensors = [s for s in sensors if s.appliance_id == "fridge_001"]
    ac_sensors = [s for s in sensors if s.appliance_id == "ac_001"]

    assert [type(s) for s in rc_sensors] == [
        PanasonicRiceCookerStatusSensor,
        PanasonicRiceCookerTimeSensor,
    ]
    assert all(not isinstance(s, PanasonicRiceCookerStatusSensor) for s in fridge_sensors)
    assert ac_sensors == []

    status_sensor, time_sensor = rc_sensors
    assert status_sensor.native_value == "炊飯中"
    assert status_sensor.extra_state_attributes["status_id"] == 3
    assert status_sensor.extra_state_attributes["course_name"] == "銀シャリ・ふつう"
    assert status_sensor.extra_state_attributes["remaining_rice"] == 80
    assert time_sensor.native_value == "00:35"
    assert time_sensor.extra_state_attributes["time_minutes"] == 35

    binary_sensors = []
    await setup_binary_sensors(hass, entry, binary_sensors.extend)
    rc_bins = [b for b in binary_sensors if b.appliance_id == "rc_001"]
    fridge_bins = [b for b in binary_sensors if b.appliance_id == "fridge_001"]
    ac_bins = [b for b in binary_sensors if b.appliance_id == "ac_001"]

    assert len(fridge_bins) == 1
    assert isinstance(fridge_bins[0], PanasonicDeviceErrorBinarySensor)
    assert ac_bins == []
    assert len(rc_bins) == 1 + len(RICE_COOKER_BINARY_SENSORS)
    assert isinstance(rc_bins[0], PanasonicDeviceErrorBinarySensor)
    assert rc_bins[0].is_on is False
    assert rc_bins[0].entity_category == EntityCategory.DIAGNOSTIC
    assert rc_bins[0].device_class == BinarySensorDeviceClass.PROBLEM

    rc_flag_map = {b.entity_description.key: b for b in rc_bins[1:]}
    assert rc_flag_map["rc_not_enough_water"].is_on is False
    assert rc_flag_map["rc_not_enough_rice"].is_on is None
    assert rc_flag_map["rc_child_lock"].is_on is True
    assert rc_flag_map["rc_child_lock"].device_class is None

    # Update RC coordinator to error payload -> error binary sensor turns ON
    rc_coord.data["error_info"] = RiceCookerHandler.adapt_error_info(
        rc_operation_status_error_sample["errorInfo"]
    )
    assert rc_bins[0].is_on is True
    assert rc_bins[0].extra_state_attributes["error_codes"] == ["U10"]
    assert rc_bins[0].extra_state_attributes["error_count"] == 1

    # Switch setup only creates fridge switches (0 for 03BB / 03AC)
    switches = []
    await setup_switches(hass, entry, switches.extend)
    assert all(sw.appliance_id == "fridge_001" for sw in switches)
