"""Layout and packaging checks independent of a live monitor."""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from minecraft_server_agent.interfaces.display import Screen


@pytest.mark.parametrize(("width", "height", "dpi"), [
    (1366, 720, 96), (1366, 720, 120), (1920, 1032, 144),
    (2560, 1392, 144), (2880, 1704, 192), (3840, 2064, 240),
])
def test_initial_window_and_minimum_fit_work_area(width, height, dpi):
    screen = Screen(width, height, dpi)
    for minimum, initial, limit in zip(screen.minimum, screen.initial, screen.available):
        assert 0 < minimum <= initial <= limit
    assert screen.factor <= dpi / 96


def test_native_200_percent_screen_doubles_pixels():
    screen = Screen(2880, 1704, 192)
    assert screen.initial == (2400, 1592)
    assert screen.px(14) == 28
    assert screen.px(0) == 0


def test_windows_manifest_enables_per_monitor_awareness():
    manifest = Path(__file__).resolve().parents[1] / "MCAgent.manifest"
    root = ET.parse(manifest)
    assert root.findtext(".//{http://schemas.microsoft.com/SMI/2016/WindowsSettings}dpiAwareness").startswith(
        "PerMonitorV2")
    assert root.findtext(".//{http://schemas.microsoft.com/SMI/2005/WindowsSettings}dpiAware") == "true/pm"
