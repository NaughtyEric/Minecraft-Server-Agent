"""Exercise the real loopback listener with a simulated game process."""

import json
import secrets
from http.client import HTTPConnection
from unittest.mock import Mock

import pytest

from minecraft_server_agent.application.controller import MinecraftController
from minecraft_server_agent.interfaces.api import LocalAPI
from test_controller import FakeServer


@pytest.fixture
def service(tmp_path, monkeypatch):
    jar = tmp_path / "server.jar"
    jar.touch()
    controller = MinecraftController(jar)
    monkeypatch.setattr("minecraft_server_agent.application.controller.Server", FakeServer)
    token = secrets.token_urlsafe(32)
    servers = []

    def open_service(control=False):
        api = LocalAPI(controller, 0, token, control)
        servers.append(api)
        assert api.server.server_address[0] == "127.0.0.1"
        api.start()

        def request(path, method="GET", body=None, auth=token, **headers):
            sock = HTTPConnection("127.0.0.1", api.port, timeout=5)
            headers.setdefault("Content-Type", "application/json")
            if auth:
                headers["Authorization"] = "Bearer " + auth
            try:
                data = json.dumps(body).encode() if body is not None else None
                sock.request(method, "/v1/" + path, data, headers)
                response = sock.getresponse()
                return response.status, json.loads(response.read())
            finally:
                sock.close()

        return request

    yield controller, open_service
    for server in servers:
        server.close()


def test_read_only_auth_and_scope(service):
    controller, start = service
    request = start()
    assert request("status", auth=None)[0] == 401
    assert request("status", auth="wrong")[0] == 401
    assert request("status", Origin="http://example.test")[0] == 403
    assert request("start", "POST")[0] == 403
    assert request("status") == (200, {"ok": True, "result": {"state": "stopped", "pid": None}})
    assert request("mods")[1]["result"] == []
    assert controller.server is None
    with pytest.raises(ValueError):
        LocalAPI(controller, 0, "short")


def test_allowlisted_control_and_results(service):
    controller, start = service
    request = start(True)
    assert request("start", "POST", {})[0] == 200
    assert request("logs")[1]["result"].startswith("12:00:00 Done")
    assert request("say", "POST", {"message": "你好"})[0] == 200
    assert request("save", "POST")[0] == 200
    assert controller.server.commands == ["say 你好", "save-all flush"]
    controller.players = Mock(return_value={"online": 0, "max": 20, "players": []})
    assert request("players")[1]["result"]["max"] == 20
    with controller.actions:
        assert request("stop", "POST")[0] == 409
    assert request("stop", "POST")[1]["result"]["exit_code"] == 0
    assert request("status")[1]["result"]["state"] == "stopped"


def test_api_cannot_run_arbitrary_tools_or_commands(service):
    controller, start = service
    request = start(True)
    for path in ("command", "install_mod", "restore_snapshot", "agent"):
        assert request(path, "POST", {"command": "stop"})[0] == 404
    for body in ({"message": "hello\nstop"}, {"message": "hi", "actor": "operator"},
                 {"message": False}, {"message": "x" * 5000}, [], {"message": "@a"}):
        assert request("say", "POST", body)[0] == 400
    assert request("start", "POST", {"other": 1})[0] == 400
    assert request("start", "POST", {}, **{"Content-Type": "text/plain"})[0] == 415
    assert controller.server is None
