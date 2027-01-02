"""Guard for the manifest the display downloads (FSD §10.1).

This document is the one artefact in the whole system that nobody can debug by
reading it: the panel either takes it or silently shows nothing. Its oddities
were found by reading the source of ``@weejewel/samsung-emdx`` — every ``/``
escaped over the finished string, ``file_size`` as a *string*, three fields that
pretend to be the phone app — and every one of them is the kind of detail a
well-meaning cleanup removes. Hence a test.

Pure stdlib, like ``test_translations.py``: ``delivery`` keeps Pillow behind
``TYPE_CHECKING`` so this runs on a bare CI runner.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "addon-epaperengine"))

import delivery  # noqa: E402


class TestContentJson(unittest.TestCase):
    """The shape the EM32DX was proven to accept on 2026-08-19."""

    def setUp(self) -> None:
        self.raw = delivery.build_content_json(
            image_url="http://192.168.178.98:8099/image", image_size=1_356_913
        )
        self.text = self.raw.decode("utf-8")
        self.document = json.loads(self.text)
        self.content = self.document["schedule"][0]["contents"][0]

    def test_every_slash_is_escaped(self) -> None:
        """The original does a blunt ``replaceAll('/', '\\\\/')``. So do we."""
        self.assertNotIn("http://", self.text)
        self.assertIn("http:\\/\\/", self.text)
        # Escaped only once — a double escape would reach the panel as a literal
        # backslash and break the URL.
        self.assertNotIn("\\\\/", self.text)

    def test_escaping_survives_a_json_parse(self) -> None:
        """``\\/`` is legal JSON, so the panel sees the plain URL again."""
        self.assertEqual(self.content["image_url"], "http://192.168.178.98:8099/image")

    def test_file_size_is_a_string(self) -> None:
        self.assertIsInstance(self.content["file_size"], str)
        self.assertEqual(self.content["file_size"], "1356913")

    def test_file_id_is_an_uppercase_uuid(self) -> None:
        file_id = self.content["file_id"]
        self.assertEqual(file_id, file_id.upper())
        self.assertEqual(len(file_id), 36)
        self.assertEqual(self.document["id"], file_id)

    def test_file_name_and_path_carry_the_id(self) -> None:
        file_id = self.content["file_id"]
        self.assertEqual(self.content["file_name"], f"{file_id}.png")
        self.assertEqual(
            self.content["file_path"],
            f"{delivery.CONTENT_FILE_PATH}/{file_id}/{file_id}.png",
        )

    def test_id_is_new_on_every_push(self) -> None:
        """[Festlegung A3] — the phone app does it, so the caching question never arises."""
        other = json.loads(delivery.build_content_json("http://x/image", 1).decode())
        self.assertNotEqual(
            self.content["file_id"], other["schedule"][0]["contents"][0]["file_id"]
        )

    def test_the_fields_that_pretend_to_be_the_phone_app(self) -> None:
        self.assertEqual(self.document["program_id"], "com.samsung.ios.ePaper")
        self.assertEqual(self.document["deploy_type"], "MOBILE")
        self.assertEqual(self.document["content_type"], "ImageContent")

    def test_duration_is_taken_over_unread(self) -> None:
        """Commented ``// TODO ?`` in the original — unexplained, kept verbatim."""
        self.assertEqual(self.content["duration"], 91326)

    def test_schedule_window_is_open_ended(self) -> None:
        window = self.document["schedule"][0]
        self.assertEqual(window["start_date"], "1970-01-01")
        self.assertEqual(window["stop_date"], "2999-12-31")


class TestBestEffortMediaCopy(unittest.TestCase):
    """FSD §3.4: a NAS that is away must not fail an otherwise good run."""

    def test_failure_is_reported_but_not_raised(self) -> None:
        # A path under a *file* can never be created — the cheapest stand-in for
        # an unavailable network share.
        blocker = pathlib.Path(__file__)
        warning = delivery.copy_to_media([(b"x", blocker / "nested" / "current.png")])
        self.assertIsNotNone(warning)
        self.assertIn("media copy failed", str(warning))

    def test_success_reports_nothing(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp) / "wall" / "current.png"
            self.assertIsNone(delivery.copy_to_media([(b"payload", target)]))
            self.assertEqual(target.read_bytes(), b"payload")


class TestWakeOnLan(unittest.TestCase):
    """The wake packet must reach a display in another subnet.

    ``@weejewel/samsung-mdc`` sends the magic packet to 255.255.255.255 by
    default, and a limited broadcast is not forwarded by routers. ``wake.mjs``
    therefore sends a second packet addressed to the display itself.

    The checks read the source, as in ``test_push_switch.py``, because Node is
    not available on the CI runner.
    """

    ADDON = REPO_ROOT / "addon-epaperengine"
    WAKE = (ADDON / "wake.mjs").read_text(encoding="utf-8")
    PUSH = (ADDON / "push.mjs").read_text(encoding="utf-8")
    PROBE = (ADDON / "probe.mjs").read_text(encoding="utf-8")

    def test_the_packet_is_also_addressed_to_the_display(self) -> None:
        self.assertRegex(
            self.WAKE,
            r"for \(const target of \[\{\}, \{ host \}\]\)",
            "wake.mjs no longer sends a wake packet to the display's own address",
        )
        self.assertIn("await device.wakeup(target)", self.WAKE)

    def test_the_broadcast_is_kept(self) -> None:
        """``{}`` selects the library default, the broadcast address."""
        self.assertNotIn("device.wakeup({ host })", self.WAKE)

    def test_a_wake_that_cannot_be_sent_is_not_an_error(self) -> None:
        wake = self.WAKE.split("export async function wake(", 1)[1]
        self.assertIn("try {", wake)
        self.assertIn("catch", wake)

    def test_a_push_wakes_before_it_connects(self) -> None:
        self.assertLess(
            self.PUSH.index("await wake(device, host)"),
            self.PUSH.index("await device.connect()"),
        )

    def test_the_probe_wakes_only_when_asked_to(self) -> None:
        """Without the flag the probe must report the current state. Waking the
        display would falsify the reachability sensor and drain the battery."""
        self.assertEqual(self.PROBE.count("wake(device"), 1)
        self.assertIn("if (wakeFirst && mac) await wake(device, host);", self.PROBE)
        self.assertNotIn("device.wakeup(", self.PROBE)

    def test_every_script_is_copied_into_the_image(self) -> None:
        dockerfile = (self.ADDON / "Dockerfile").read_text(encoding="utf-8")
        copied = next(line for line in dockerfile.splitlines() if line.startswith("COPY *.py"))
        for script in self.ADDON.glob("*.mjs"):
            self.assertIn(script.name, copied.split())


class TestProbeCommand(unittest.TestCase):
    """Only the explicit connection test may wake the display."""

    HOST, PIN, MAC = "192.0.2.10", "000000", "00:00:5e:00:53:01"

    def _command(self, *args: str, **kwargs: bool) -> list[str]:
        answer = subprocess.CompletedProcess([], 0, stdout="{}", stderr="")
        with mock.patch.object(delivery.subprocess, "run", return_value=answer) as run:
            delivery.probe(*args, **kwargs)
        command: list[str] = run.call_args.args[0]
        return command[2:]

    def test_the_sensor_does_not_wake(self) -> None:
        self.assertEqual(
            self._command(self.HOST, self.PIN, self.MAC), [self.HOST, self.PIN, self.MAC]
        )

    def test_the_connection_test_wakes(self) -> None:
        self.assertEqual(
            self._command(self.HOST, self.PIN, self.MAC, wake=True),
            ["--wake", self.HOST, self.PIN, self.MAC],
        )

    def test_without_a_mac_address_there_is_nothing_to_wake(self) -> None:
        self.assertEqual(
            self._command(self.HOST, self.PIN, wake=True), [self.HOST, self.PIN]
        )

    def test_only_the_uncached_request_wakes(self) -> None:
        """``fresh=1`` is sent by the panel's button, never by the timer."""
        server = (REPO_ROOT / "addon-epaperengine" / "server.py").read_text(encoding="utf-8")
        self.assertIn("max_age_s=0 if fresh else 30.0, wake=fresh)", server)
        self.assertEqual(server.count("wake=fresh"), 1)


if __name__ == "__main__":
    unittest.main()
