"""Test fixtures: a fake IoLIFE cloud built on aioclient_mock."""

from __future__ import annotations

from pathlib import Path

import pytest
from urllib.parse import parse_qs

from custom_components.toshiba_iolife import api

DRYING = "00ff03011d14000f14000000ab00fe40004230120000501d0300000000000e03030e0300aaaa11116363190a30ada1"
RECALC = "00ff03010c14003913000000ab00fe4000423012000050840300000200000e03030e0300aaaa11116363190a30ab9d"
SOFT_KEEP = "00ff03011c14001c14000000ab00fe4000422014000050000000000000000e03030e0300aaaa11116363190a30b0a2"
FINISHED_DOOR = "00ff03012214002214000000ab00fe400042000b000050000000000100000e03030e0300aaaa11116363190a30b1a3"

DATA_KEY = "0123456789abcdef"
APPLIANCE_ID = "123456789012345"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations, hass):
    capture = Path(hass.config.path("toshiba_iolife_capture.csv"))
    capture.unlink(missing_ok=True)
    yield
    capture.unlink(missing_ok=True)


def reply_for(body_hex: str, device_type: int = 0xDB) -> str:
    """Encrypt a status body the way the cloud relay returns it."""
    body = bytes.fromhex(body_hex)
    frame = bytearray(b"\x55\xAA\xCC\x33") + (len(body) + 14).to_bytes(2, "little")
    frame += bytes([0x01, device_type]) + bytes(6)
    frame += (0x8003).to_bytes(2, "little") + body
    frame += api.crc16_ccitt(bytes(frame)).to_bytes(2, "little")
    dg = api.datagram(bytes(frame), APPLIANCE_ID)
    return api.aes_encrypt(api.to_csv(dg), DATA_KEY)


class FakeCloud:
    """Configurable fake of the IoLIFE endpoints used by the integration."""

    def __init__(self, aioclient_mock) -> None:
        self.mock = aioclient_mock
        self.password_ok = True
        # Appliance list returned by the cloud. 0xFC is not a supported type and must be ignored.
        self.appliances: list[dict] = [
            {"id": APPLIANCE_ID, "type": "0xDB", "name": "Washer", "modelName": "TW-127XP4L",
             "pluginType": "0xDB24", "onlineStatus": "1"},
            {"id": "999", "type": "0xFC", "name": "Unknown thing"},
        ]
        # Status body (hex) per appliance id; None -> offline (errorCode 1307).
        self.bodies: dict[str, str | None] = {APPLIANCE_ID: DRYING}
        self.expire_next_send = False
        self.expire_always = False
        self.login_code: str | None = None  # e.g. "9999" to simulate a busy login
        self.sent_frames: list[bytes] = []
        self.sent_to: list[str] = []
        self.logins = 0
        self._register()

    @property
    def body(self) -> str | None:
        """The washer's status body."""
        return self.bodies[APPLIANCE_ID]

    @body.setter
    def body(self, value: str | None) -> None:
        self.bodies[APPLIANCE_ID] = value

    def add(self, appliance_id: str, type_str: str, name: str, body: str | None) -> None:
        self.appliances.append({"id": appliance_id, "type": type_str, "name": name, "onlineStatus": "1"})
        self.bodies[appliance_id] = body

    def _url(self, ep: str) -> str:
        return f"{api.HOST}/v1/{ep}"

    def _register(self) -> None:
        self.mock.post(self._url("user/login/id/get"), side_effect=self._login_id)
        self.mock.post(self._url("user/login"), side_effect=self._login)
        self.mock.post(self._url("appliance/user/home/page/list/info"), side_effect=self._list)
        self.mock.post(self._url("appliance/transparent/send"), side_effect=self._send)

    async def _login_id(self, method, url, data):
        from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse
        return AiohttpClientMockResponse(method, url, json={"errorCode": "0", "result": {"loginId": "LID"}})

    async def _login(self, method, url, data):
        from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse
        if self.login_code:
            return AiohttpClientMockResponse(method, url, json={"errorCode": self.login_code, "msg": "busy"})
        if not self.password_ok:
            return AiohttpClientMockResponse(method, url, json={"errorCode": "3102", "msg": "bad password"})
        self.logins += 1
        token = api.aes_encrypt(DATA_KEY.encode(), api._md5(api.APP_KEY)[:16])
        return AiohttpClientMockResponse(method, url, json={
            "errorCode": "0", "result": {"sessionId": f"S{self.logins}", "accessToken": token}})

    async def _list(self, method, url, data):
        from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse
        return AiohttpClientMockResponse(method, url, json={"errorCode": "0", "result": self.appliances})

    async def _send(self, method, url, data):
        from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse
        form = data if isinstance(data, dict) else {k: v[0] for k, v in parse_qs(data).items()}
        dg = api.from_csv(api.aes_decrypt(form["order"], DATA_KEY))
        frame = dg[40:40 + int.from_bytes(dg[4:6], "little") - 56]
        self.sent_frames.append(frame)
        self.sent_to.append(form["applianceId"])
        if self.expire_next_send or self.expire_always:
            self.expire_next_send = False
            return AiohttpClientMockResponse(method, url, json={"errorCode": "3106", "msg": "invalidSession"})
        body = self.bodies.get(form["applianceId"])
        if body is None:
            return AiohttpClientMockResponse(method, url, json={"errorCode": "1307", "msg": "The appliance is offline"})
        return AiohttpClientMockResponse(method, url, json={
            "errorCode": "0", "result": {"reply": reply_for(body, frame[7])}})


@pytest.fixture
def cloud(aioclient_mock) -> FakeCloud:
    return FakeCloud(aioclient_mock)
