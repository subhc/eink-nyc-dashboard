"""SPI transport and SSD1677 addressing for the HINK-E075A07-A0."""

import logging
import sys
import time

from PIL import Image, ImageChops

from screen import SIZE
from settings import CONFIG, ROOT

DRIVERS = ROOT / CONFIG["panel"]["driver_path"]
LOG = logging.getLogger(__name__)


def buffers(black: Image.Image, red: Image.Image) -> tuple[bytes, bytes]:
    for layer in (black, red):
        if layer.size != SIZE or layer.mode != "1":
            raise ValueError("Expected native one-bit image planes")
    if ImageChops.logical_or(black, red).getextrema()[0] != 255:
        raise ValueError("Overlapping inks")
    # Pillow packs the leftmost pixel into bit 7, matching Waveshare getbuffer.
    # RAM 0x24 takes black=0, RAM 0x26 takes red=1.
    return black.tobytes(), ImageChops.invert(red).tobytes()


# HINK-E075A07-A0, SSD1677 B/W/R. See ESPHome's ssd1677_bwr model.
# Only the last 528 of the 680 gates connect to the visible panel.
GATE_OFFSET = 152
LAST_GATE = GATE_OFFSET + SIZE[1] - 1
LAST_COLUMN = SIZE[0] - 1


def configure_hink(write):
    write(0x0C, 0xAE, 0xC7, 0xC3, 0xC0, 0x40)  # booster soft start
    write(0x01, LAST_GATE & 255, LAST_GATE >> 8, 0x01)
    write(0x11, 0x01)  # X increases, Y decreases
    write(0x3C, 0x01)  # white border
    write(0x18, 0x80)  # internal temperature sensor
    write(0x44, 0, 0, LAST_COLUMN & 255, LAST_COLUMN >> 8)
    write(0x45, LAST_GATE & 255, LAST_GATE >> 8, GATE_OFFSET & 255, GATE_OFFSET >> 8)
    write(0x4E, 0, 0)
    write(0x4F, LAST_GATE & 255, LAST_GATE >> 8)


def refresh(black: Image.Image, red: Image.Image) -> None:
    black_bytes, red_bytes = buffers(black, red)
    sys.path.insert(0, str(DRIVERS))
    try:
        from waveshare_epd import epd7in5b_HD as driver
    finally:
        sys.path.pop(0)
    io = driver.epdconfig

    class Panel(driver.EPD):
        def register(self, command, *data):
            self.send_command(command)
            for value in data:
                self.send_data(value)

        def init(self):
            if io.module_init() != 0:
                return -1
            self.reset()
            self.send_command(0x12)
            self.ReadBusy()
            configure_hink(self.register)
            return 0

        def ReadBusy(self):
            start = time.monotonic()
            while io.digital_read(self.busy_pin):
                if time.monotonic() - start > CONFIG["panel"]["busy_timeout_seconds"]:
                    raise TimeoutError("Panel BUSY pin did not return to idle")
                time.sleep(0.02)
            self.last_busy = time.monotonic() - start
            io.delay_ms(200)

        def write_frame(self):
            # Each full plane wraps to the origin of the visible window.
            for command, data in ((0x26, red_bytes), (0x24, black_bytes)):
                self.send_command(command)
                io.digital_write(self.dc_pin, 1)
                io.digital_write(self.cs_pin, 0)
                try:
                    io.spi_writebyte2(data)
                finally:
                    io.digital_write(self.cs_pin, 1)
            # Load temperature and waveform as part of the full update.
            self.register(0x22, 0xF7)
            self.send_command(0x20)
            io.delay_ms(200)
            self.ReadBusy()

    panel = Panel()
    try:
        if (panel.width, panel.height) != SIZE or panel.init() != 0:
            raise RuntimeError("HD panel initialization failed")
        LOG.info("HINK-E075A07-A0 gates %d..%d, full update 0xF7", GATE_OFFSET, LAST_GATE)
        panel.write_frame()
        panel.sleep()
        if panel.last_busy < 1:
            raise RuntimeError("No full refresh observed on BUSY pin")
        LOG.info("Full refresh completed, BUSY %.1fs, panel asleep", panel.last_busy)
    except Exception:
        io.module_exit()
        raise
