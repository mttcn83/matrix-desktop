"""Exercise collector maths, hardware discovery and drivers without real GPU changes."""
import ctypes
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / "tubes@local"))
import sensors


class FakeNVML:
    def nvmlInit_v2(self):
        return 0

    def nvmlDeviceGetHandleByPciBusId_v2(self, address, out):
        if address != b"0000:01:00.0":
            return 6
        out._obj.value = 17
        return 0

    def nvmlDeviceGetUtilizationRates(self, device, out):
        if device.value != 17:
            return 3
        out[0], out[1] = 76, 38
        return 0

    def nvmlDeviceGetMemoryInfo(self, device, out):
        out[0], out[1], out[2] = 8 << 30, 6 << 30, 2 << 30
        return 0

    def nvmlDeviceGetTemperature(self, device, sensor, out):
        out._obj.value = 71
        return sensor

    def nvmlDeviceGetFieldValues(self, device, count, out):
        field=out._obj
        if count!=1 or field.field != 82 or ctypes.sizeof(field)!=40:
            return 3
        field.kind, field.status, field.value = 1, 0, 80
        return 0

    def nvmlShutdown(self):
        return 0


class Sensors(unittest.TestCase):
    def test_cpu_delta(self):
        self.assertEqual(sensors.load((100, 34), (200, 118)), 16)
        self.assertEqual(sensors.load((0, 0), (8, 8)), 0)
        self.assertIsNone(sensors.load((10, 50), (6, 2)))
        self.assertIsNone(sensors.load(None, (7, 5)))

    def test_memory_uses_available(self):
        data = {}
        with patch.object(sensors, 'read', return_value='MemTotal: 800 kB\nMemFree: 3 kB\nMemAvailable: 600 kB\n'):
            sensors.memory(data)
        self.assertEqual(data['ram'], 25)
        self.assertEqual(data['ramUsed'], 200 * 1024)

    def test_missing_and_renumbered(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            for idx, chip, value in [(22,'spd5118',42000),(1,'spd5118',47000),
                                     (30,'coretemp',76000),(4,'asus',0)]:
                dev=root/f'hwmon{idx}'
                dev.mkdir()
                (dev/'name').write_text(chip)
                (dev/'temp1_input').write_text(str(value))
                if chip=='asus':
                    (dev/'fan2_label').write_text('gpu_fan')
                    (dev/'fan2_input').write_text('0')
                if chip=='coretemp':
                    (dev/'temp1_label').write_text('Package id 0')
            paths=sensors.thermals(root)
            data={}
            sensors.temperatures(data,paths)
            self.assertEqual(data, {'cpuTemp':76, 'ramTemp':47, 'gpuFan':0})
            (root/'hwmon1/temp1_input').unlink()
            sensors.temperatures(data,paths)
            self.assertEqual(data['ramTemp'],42)

    def test_nvml_and_unavailable(self):
        with tempfile.TemporaryDirectory() as name, patch.object(ctypes, 'CDLL',return_value=FakeNVML()):
            root=Path(name)
            dev=root/'0000:01:00.0'
            (dev/'power').mkdir(parents=True)
            (dev/'class').write_text('0x030000')
            (dev/'driver').symlink_to(root/'nvidia')
            card=sensors.Graphics(root)
            data={}
            card.sample(data)
            self.assertEqual(data,dict(driver='nvidia',gpu=76,vram=25,vramTotal=8<<30,
                vramUsed=2<<30,gpuTemp=71,vramTemp=80))
            with patch.object(FakeNVML,'nvmlDeviceGetFieldValues',return_value=3), \
                 patch.object(FakeNVML,'nvmlDeviceGetUtilizationRates',return_value=3):
                data={}
                card.sample(data)
                self.assertNotIn('gpu',data)
                self.assertNotIn('vramTemp',data)
                self.assertEqual(data['gpuTemp'],71)
            (dev/'power/runtime_status').write_text('suspended')
            data={}
            card.sample(data)
            self.assertEqual(data,dict(driver='nvidia',sleeping=True))
            self.assertIsNone(card.nvml)
            (dev/'power/runtime_status').write_text('active')
            with patch.object(FakeNVML,'nvmlInit_v2',return_value=9):
                data={}
                card.sample(data)
                self.assertEqual(data,dict(driver='nvidia'))

    def test_no_dedicated_card(self):
        with tempfile.TemporaryDirectory() as root:
            data={}
            sensors.Graphics(Path(root)).sample(data)
            self.assertEqual(data,{})

    def test_missing_pci_bus(self):
        with tempfile.TemporaryDirectory() as root:
            data = {'cpu': 15, 'ram': 30}
            card = sensors.Graphics(Path(root) / 'missing')
            card.sample(data)
            card.close()
            self.assertEqual(data, {'cpu': 15, 'ram': 30})


if __name__ == '__main__':
    unittest.main()
