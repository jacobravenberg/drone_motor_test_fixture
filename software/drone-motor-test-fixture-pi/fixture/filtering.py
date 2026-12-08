"""Small causal filters; raw channels are never replaced."""
import math
from collections import deque

ANALOG = ("thrust_n", "current_a", "voltage_v")
DEFAULT_FILTER = {"kind": "butterworth", "cutoff_hz": 2.0, "window_m": 3}

def validate_filter(settings, fs):
    kind = settings.get("kind", "off")
    if kind not in ("off", "moving_average", "butterworth"):
        raise ValueError("Filter must be off, moving_average, or butterworth")
    m = settings.get("window_m", 3)
    if isinstance(m, bool) or not isinstance(m, int) or not 1 <= m <= 10000:
        raise ValueError("Moving-average m must be an integer from 1 to 10000")
    cutoff = settings.get("cutoff_hz", 2)
    if isinstance(cutoff, bool) or not isinstance(cutoff, (int, float)) or not math.isfinite(cutoff) or not 0 < cutoff < fs/2:
        raise ValueError("Cutoff must be greater than zero and below half the sampling rate")
    return dict(kind=kind, cutoff_hz=float(cutoff), window_m=m)

class MovingAverage:
    def __init__(self, m):
        self.m, self.values, self.total = m, deque(), 0.0
    def push(self, x):
        if len(self.values) == self.m:
            self.total -= self.values.popleft()
        self.values.append(x)
        self.total += x
        return self.total / len(self.values)

class Butterworth2:
    """Second-order low-pass; bilinear transform with prewarped -3 dB cutoff."""
    def __init__(self, fs, cutoff):
        k = math.tan(math.pi * cutoff / fs)
        norm = 1 / (1 + math.sqrt(2)*k + k*k)
        self.b0, self.b1, self.b2 = k*k*norm, 2*k*k*norm, k*k*norm
        self.a1, self.a2 = 2*(k*k-1)*norm, (1-math.sqrt(2)*k+k*k)*norm
        self.z1 = self.z2 = None
    def push(self, x):
        if self.z1 is None:  # Initialize to constant input, avoiding a fake zero transient.
            self.z1 = x * (1-self.b0)
            self.z2 = x * (self.b2-self.a2)
        y = self.b0*x + self.z1
        self.z1 = self.b1*x - self.a1*y + self.z2
        self.z2 = self.b2*x - self.a2*y
        return y

class FilterBank:
    def __init__(self, fs, settings):
        self.fs = fs
        self.settings = validate_filter(settings, fs)
        self.count = 0
        kind = self.settings["kind"]
        self.filters = {key: (MovingAverage(self.settings["window_m"]) if kind=="moving_average"
                             else Butterworth2(fs,self.settings["cutoff_hz"])) for key in ANALOG} if kind!="off" else {}
        self.warmup_count = (self.settings["window_m"] if kind=="moving_average"
                             else math.ceil(2*fs/self.settings["cutoff_hz"]) if kind=="butterworth" else 0)
    def process(self, values):
        self.count += 1
        result = {key: self.filters[key].push(values[key]) if key in self.filters else values[key] for key in ANALOG}
        result["temperature_c"] = values["temperature_c"]  # Separate, slower thermocouple channel.
        result["power_w"] = result["current_a"] * result["voltage_v"]
        result["efficiency_g_per_w"] = result["thrust_n"] / 9.80665 * 1000 / result["power_w"] if result["power_w"] > .5 else None
        return {"filtered_"+key:value for key,value in result.items()} | {"filter_warmup": int(self.count < self.warmup_count)}
