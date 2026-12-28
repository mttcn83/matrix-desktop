"""Read-only samples for the expanded Matrix island. One JSON line per second."""
import fcntl
import json
import os
from pathlib import Path
import re
import struct
import time


def read(path):
    try:
        return path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return ""


def number(path):
    try:
        return int(read(path))
    except ValueError:
        return None


def cpu_ticks():
    # guest and guest_nice are already included in user and nice.
    try:
        with open("/proc/stat", encoding="ascii") as stat:
            fields = list(map(int, stat.readline().split()[1:9]))
        return sum(fields), fields[3] + fields[4]
    except (OSError, ValueError, IndexError):
        return None


def load(before, after):
    if before is None or after is None:
        return None
    total, idle = after[0] - before[0], after[1] - before[1]
    if total <= 0 or not 0 <= idle <= total:
        return None
    return round((1 - idle / total) * 100, 1)


def capacity(data, key, used, total):
    if used is not None and total and 0 <= used <= total:
        data[key] = round(100 * used / total, 1)
        data[key + 'Used'] = used
        data[key + 'Total'] = total


def memory(data):
    match = dict(re.findall(r"^(MemAvailable|MemTotal):\s+(\d+) kB", read(Path('/proc/meminfo')), re.M))
    if len(match) == 2:
        total = int(match['MemTotal']) * 1024
        capacity(data, 'ram', total - int(match['MemAvailable']) * 1024, total)


def thermals(root=Path('/sys/class/hwmon')):
    # hwmon indices can change each boot. Prefer package sensors over a
    # random core. Show the hottest DIMM when both modules have a sensor.
    paths = {'cpuTemp': [], 'ramTemp': []}
    for dev in root.glob("hwmon*"):
        chip = read(dev / 'name')
        if chip in ('coretemp', 'k10temp', 'zenpower'):
            for label in dev.glob('temp*_label'):
                if read(label).startswith(('Package id', 'Tctl', 'Tdie')):
                    paths['cpuTemp'].append(label.with_name(label.name.replace('label', 'input')))
        elif chip in ('spd5118', 'jc42'):
            paths['ramTemp'].append(dev / 'temp1_input')
        elif chip.startswith('asus'):
            for label in dev.glob('fan*_label'):
                name = read(label).lower().split('_')[0]
                if name in ('cpu', 'gpu'):
                    paths[name + 'Fan'] = [label.with_name(label.name.replace('label', 'input'))]
    return paths


def temperatures(data, paths):
    for key, files in paths.items():
        values = [v for p in files if (v := number(p)) is not None]
        if key.endswith('Temp'):
            valid = [v for v in values if 0 < v < 150000]
            if valid:
                data[key] = round(max(valid) / 1000)
        elif values and 0 <= max(values) < 30000:
            data[key] = max(values)


def nouveau(data, device):
    # Linux drm_nouveau_getparam, on a render node opened read-only.
    node = next((device / 'drm').glob('renderD*'), None)
    if not node:
        return
    with open('/dev/dri/' + node.name, 'rb', buffering=0) as drm:
        def query(param):
            result = fcntl.ioctl(drm, 0xc0106440, struct.pack('=QQ', param, 0))
            return struct.unpack('=QQ', result)[1]
        capacity(data, 'vram', query(19), query(8))


class Nvidia:
    """NVML is available with the NVIDIA driver, independent of CUDA."""
    def __init__(self, device):
        import ctypes as c
        self.api = api = c.CDLL("libnvidia-ml.so.1")
        self.dev = c.c_void_p()
        if api.nvmlInit_v2():
            raise OSError('NVML unavailable')
        if api.nvmlDeviceGetHandleByPciBusId_v2(device.name.encode('ascii'), c.byref(self.dev)):
            api.nvmlShutdown()
            raise OSError('GPU unavailable')

        # nvmlFieldValue_t. A field can fail even when the batch succeeds.
        class Field(c.Structure):
            _fields_ = [('field', c.c_uint), ('scope', c.c_uint),
                        ('timestamp', c.c_int64), ('latency', c.c_int64),
                        ('kind', c.c_uint), ('status', c.c_int), ('value', c.c_uint64)]
        self.field = Field
        self.c = c

    def sample(self, data):
        api, dev, c = self.api, self.dev, self.c
        util = (c.c_uint * 2)()
        if not api.nvmlDeviceGetUtilizationRates(dev, util) and util[0] <= 100:
            data['gpu'] = util[0]
        mem = (c.c_uint64 * 3)()  # total, free, used
        if not api.nvmlDeviceGetMemoryInfo(dev, mem):
            capacity(data, 'vram', mem[2], mem[0])
        temp = c.c_uint()
        if not api.nvmlDeviceGetTemperature(dev, 0, c.byref(temp)) and 0 < temp.value < 150:
            data['gpuTemp'] = temp.value
        if hasattr(api, 'nvmlDeviceGetFieldValues'):
            field = self.field(field=82)  # NVML_FI_DEV_MEMORY_TEMP
            if not api.nvmlDeviceGetFieldValues(dev, 1, c.byref(field)) and not field.status:
                if field.kind in (1, 2, 3, 4) and 0 < field.value < 150:
                    data['vramTemp'] = field.value

    def close(self):
        self.api.nvmlShutdown()


class Graphics:
    def __init__(self, root=Path('/sys/bus/pci/devices')):
        self.nvml = None
        self.device = None
        self.driver = None
        # Some VMs and systems without PCI have no bus directory at all.
        # CPU, memory and hwmon sampling should still run on those systems.
        for dev in root.glob('*'):
            if not read(dev / 'class').startswith('0x03'):
                continue
            driver = (dev / 'driver').resolve().name
            if driver in ('nvidia', 'nouveau', 'amdgpu'):
                self.device, self.driver = dev, driver
                if driver != 'amdgpu':
                    break

    def sample(self, data):
        dev = self.device
        if dev is None:
            return
        data['driver'] = self.driver
        # A glance at the clock must not wake a sleeping discrete card.
        if read(dev / 'power/runtime_status') in ('suspended', 'suspending', 'resuming'):
            data['sleeping'] = True
            self.close()
            return
        try:
            if self.driver == 'nvidia':
                if not self.nvml:
                    self.nvml = Nvidia(dev)
                self.nvml.sample(data)
            elif self.driver == 'nouveau':
                nouveau(data, dev)
            elif self.driver == 'amdgpu':
                capacity(data, 'vram', number(dev / 'mem_info_vram_used'), number(dev / 'mem_info_vram_total'))
        except (OSError, AttributeError, struct.error):
            self.close()
        busy = number(dev / 'gpu_busy_percent')
        if busy is not None and 0 <= busy <= 100:
            data.setdefault('gpu', busy)
        for chip in (dev / 'hwmon').glob('hwmon*'):
            for path in chip.glob('temp*_input'):
                label = read(path.with_name(path.name.replace('input', 'label'))).lower()
                key = 'vramTemp' if label in ('mem', 'memory', 'vram') else 'gpuTemp'
                if label in ('gpu', 'edge', 'mem', 'memory', 'vram') or path.name == 'temp1_input':
                    value = number(path)
                    if value and 0 < value < 150000:
                        data.setdefault(key, round(value / 1000))

    def close(self):
        if self.nvml:
            self.nvml.close()
            self.nvml = None


def main():
    before = cpu_ticks()
    deadline = time.monotonic() + .12
    sensors = thermals()
    gpu = Graphics()
    try:
        while True:
            # One short CPU baseline during the opening morph, then 1 Hz.
            time.sleep(max(0, deadline - time.monotonic()))
            deadline = time.monotonic() + 1
            after = cpu_ticks()
            data = {'cpu': load(before, after)}
            before = after
            memory(data)
            temperatures(data, sensors)
            gpu.sample(data)
            print(json.dumps(data, separators=(',', ':')), flush=True)
    finally:
        gpu.close()


if __name__ == '__main__':
    try:
        main()
    except BrokenPipeError:
        os._exit(0)
