"""Run a real Home Assistant with the integration connected to the fake cloud.

Usage: python dev/run_demo.py CONFIG_DIR

The configuration directory is created on first use. Nothing leaves the computer
except for the packages that Home Assistant installs on its first start.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
import sys
import threading

from aiohttp import web
from yarl import URL

ROOT = Path(__file__).resolve().parent.parent
CLOUD_PORT = 8765
MARKER = ".ctek-demo"
HTTP_PORT = 8129

CONFIGURATION = f"""\
# No default_config: a demo has no business discovering devices on the network.
frontend:
config:
history:
logbook:
http:
  server_host: 127.0.0.1
  server_port: {HTTP_PORT}
logger:
  default: warning
  logs:
    custom_components.ctek_cs_one: debug
"""


def readings(minute: float) -> dict[str, float]:
    """Return the readings of a typical charge, repeated every four hours."""
    if minute < 85:
        volts = 12.9 + 1.1 * (minute / 85) ** 1.6
        return {
            "charger_state": 5,
            "sampled_voltage": volts * 1000,
            "sampled_current": 100 / volts * 1000,
            "state_of_charge": 48 + 34 * minute / 85,
        }
    if minute < 200:
        progress = (minute - 85) / 115
        return {
            "charger_state": 5,
            "sampled_voltage": 14160 + 20 * progress,
            "sampled_current": 6200 * (1 - progress) ** 2.2 + 400,
            "state_of_charge": 82 + 18 * progress,
        }
    return {
        "charger_state": 6,
        "sampled_voltage": 13620,
        "sampled_current": 120,
        "state_of_charge": 100,
    }


async def run_cloud() -> None:
    """Serve the fake cloud and send a message every five seconds."""
    from tests.fake_cloud import FakeCloud, device, state  # noqa: PLC0415

    cloud = FakeCloud()
    cloud.devices = [device(device_alias="Garage charger")]
    now = datetime.now(UTC).replace(tzinfo=None)
    for days, minutes, amp_hours in ((2, 259, 15.6), (6, 340, 9.4), (11, 645, 22.8)):
        ended = now - timedelta(days=days)
        cloud.history.setdefault(ended.date().replace(day=1).isoformat(), []).append(
            {"time": ended.isoformat(), "duration": minutes, "energy_used": amp_hours}
        )
    runner = web.AppRunner(cloud.app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", CLOUD_PORT).start()
    # One second stands for a minute of charging, so a charge takes four minutes.
    start = asyncio.get_running_loop().time()
    while True:
        minute = (asyncio.get_running_loop().time() - start + 30) % 240
        values = {key: round(number) for key, number in readings(minute).items()}
        cloud.last_state = state(**values, time_remaining=3)
        cloud.sockets = [socket for socket in cloud.sockets if not socket.closed]
        if cloud.sockets:
            await cloud.send(cloud.last_state)
        await asyncio.sleep(5)


def main() -> int:
    """Start both servers."""
    config = Path(sys.argv[1]).resolve()
    if config.exists() and any(config.iterdir()) and not (config / MARKER).exists():
        print(f"{config} is not empty and was not created by this demo")
        return 1
    (config / "custom_components").mkdir(parents=True, exist_ok=True)
    (config / MARKER).touch()
    link = config / "custom_components" / "ctek_cs_one"
    if not link.exists():
        link.symlink_to(ROOT / "custom_components" / "ctek_cs_one")
    if not (config / "configuration.yaml").exists():
        (config / "configuration.yaml").write_text(CONFIGURATION, encoding="utf-8")

    sys.path[0:0] = [str(config), str(ROOT)]
    from homeassistant.__main__ import main as run_home_assistant  # noqa: PLC0415, I001
    from custom_components.ctek_cs_one.api import CtekClient  # noqa: PLC0415

    CtekClient.__init__.__kwdefaults__["base_url"] = URL(
        f"http://127.0.0.1:{CLOUD_PORT}"
    )
    threading.Thread(target=lambda: asyncio.run(run_cloud()), daemon=True).start()
    sys.argv = ["hass", "--config", str(config)]
    return run_home_assistant()


if __name__ == "__main__":
    sys.exit(main())
