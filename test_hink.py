"""Check the complete write sequence without importing GPIO or waking the panel."""

import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

import panel


class HinkTest(unittest.TestCase):
    def test_full_frame(self):
        commands = []
        io = Mock()
        io.module_init.return_value = 0
        io.digital_read.return_value = 0
        io.spi_writebyte2.side_effect = lambda data: commands[-1].append(data)

        class FakeEPD:
            width, height = panel.SIZE
            busy_pin, cs_pin, dc_pin = 24, 8, 25

            def reset(self):
                commands.append(["reset"])

            def send_command(self, command):
                commands.append([command])

            def send_data(self, value):
                commands[-1].append(value)

            def sleep(self):
                commands.append(["sleep"])

        black = Image.new("1", panel.SIZE, 255)
        red = black.copy()
        black.putpixel((0, 0), 0)
        red.putpixel((879, 527), 0)
        driver = SimpleNamespace(EPD=FakeEPD, epdconfig=io)
        package = SimpleNamespace(epd7in5b_HD=driver)
        with (
            patch.dict(sys.modules, {"waveshare_epd": package}),
            patch.object(sys, "path", sys.path.copy()),
            patch.object(panel, "time") as clock,
        ):
            clock.monotonic.side_effect = [0, 0.01, 1, 28.8]
            panel.refresh(black, red)

        self.assertEqual(
            commands[:11],
            [
                ["reset"],
                [0x12],
                [0x0C, 0xAE, 0xC7, 0xC3, 0xC0, 0x40],
                [0x01, 0xA7, 0x02, 1],
                [0x11, 1],
                [0x3C, 1],
                [0x18, 0x80],
                [0x44, 0, 0, 0x6F, 3],
                [0x45, 0xA7, 2, 0x98, 0],
                [0x4E, 0, 0],
                [0x4F, 0xA7, 2],
            ],
        )
        self.assertEqual(commands[11], [0x26, bytes(58079) + bytes([1])])
        self.assertEqual(commands[12], [0x24, bytes([127]) + bytes([255]) * 58079])
        self.assertEqual(commands[13:], [[0x22, 0xF7], [0x20], ["sleep"]])
        io.module_exit.assert_not_called()
