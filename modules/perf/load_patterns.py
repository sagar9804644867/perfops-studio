"""Load shape designer. Produces both a preview series and JMeter thread-group XML."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Dict, List, Tuple

PATTERNS = {
    "smoke": "1-2 users, minutes — proves the script works before you burn a window",
    "ramp": "Linear ramp to target, hold, ramp down — the default load test",
    "step": "Staircase — finds the exact concurrency where latency breaks",
    "spike": "Sudden surge and release — tests elasticity and recovery",
    "soak": "Target load held for hours — surfaces leaks and pool exhaustion",
    "breakpoint": "Ramp until failure — establishes true capacity ceiling",
    "sawtooth": "Repeating up/down — tests autoscaler oscillation",
}


@dataclass
class LoadShape:
    pattern: str
    users: int
    ramp_up_s: int
    hold_s: int
    ramp_down_s: int
    steps: int = 5
    iterations: int = -1

    @property
    def total_duration_s(self) -> int:
        if self.pattern == "step":
            return (self.ramp_up_s + self.hold_s) * self.steps + self.ramp_down_s
        if self.pattern == "sawtooth":
            return (self.ramp_up_s + self.hold_s + self.ramp_down_s) * self.steps
        return self.ramp_up_s + self.hold_s + self.ramp_down_s

    def series(self, resolution: int = 120) -> Tuple[List[int], List[float]]:
        """(seconds, active users) for charting."""
        total = max(self.total_duration_s, 1)
        step = max(total // resolution, 1)
        xs = list(range(0, total + step, step))
        return xs, [self.users_at(x) for x in xs]

    def users_at(self, t: int) -> float:
        u, ru, hold, rd = self.users, self.ramp_up_s, self.hold_s, self.ramp_down_s
        if self.pattern == "spike":
            if t < ru:
                return u * 0.1
            if t < ru + hold:
                return u
            return max(u * 0.1 * (1 - (t - ru - hold) / max(rd, 1)), 0)
        if self.pattern == "step":
            block = ru + hold
            idx = min(int(t // max(block, 1)) + 1, self.steps)
            if t >= block * self.steps:
                remain = t - block * self.steps
                return max(u * (1 - remain / max(rd, 1)), 0)
            return u * idx / self.steps
        if self.pattern == "sawtooth":
            cycle = ru + hold + rd
            t = t % max(cycle, 1)
        if self.pattern == "breakpoint":
            return u * min(t / max(self.total_duration_s, 1), 1.0)
        if t < ru:
            return u * t / max(ru, 1)
        if t < ru + hold:
            return u
        return max(u * (1 - (t - ru - hold) / max(rd, 1)), 0)

    def describe(self) -> str:
        return (f"{self.pattern.title()} — {self.users} users, "
                f"{self.ramp_up_s}s ramp, {self.hold_s}s hold, "
                f"{self.ramp_down_s}s down, total ~{self.total_duration_s//60}m "
                f"{self.total_duration_s % 60}s")


def standard_thread_group_xml(shape: LoadShape, name: str = "Thread Group") -> str:
    """Portable — needs no plugins, works on any vanilla JMeter."""
    duration = shape.total_duration_s
    return f"""<ThreadGroup guiclass="ThreadGroupGui" testclass="ThreadGroup" testname="{name}" enabled="true">
  <stringProp name="ThreadGroup.num_threads">{shape.users}</stringProp>
  <stringProp name="ThreadGroup.ramp_time">{shape.ramp_up_s}</stringProp>
  <boolProp name="ThreadGroup.scheduler">true</boolProp>
  <stringProp name="ThreadGroup.duration">{duration}</stringProp>
  <stringProp name="ThreadGroup.delay">0</stringProp>
  <stringProp name="ThreadGroup.on_sample_error">continue</stringProp>
  <elementProp name="ThreadGroup.main_controller" elementType="LoopController" guiclass="LoopControlPanel" testclass="LoopController" testname="Loop Controller" enabled="true">
    <boolProp name="LoopController.continue_forever">false</boolProp>
    <stringProp name="LoopController.loops">-1</stringProp>
  </elementProp>
</ThreadGroup>
<hashTree/>"""


def ultimate_thread_group_xml(shape: LoadShape, name: str = "Load Profile") -> str:
    """Requires jpgc-casutg plugin — richer shapes."""
    rows = []
    if shape.pattern == "step":
        per = max(shape.users // shape.steps, 1)
        for i in range(shape.steps):
            rows.append((per, i * (shape.ramp_up_s + shape.hold_s),
                         shape.ramp_up_s, shape.hold_s, shape.ramp_down_s))
    elif shape.pattern == "spike":
        rows = [(max(shape.users // 10, 1), 0, 5, shape.total_duration_s, 5),
                (shape.users, shape.ramp_up_s, 1, shape.hold_s, 1)]
    else:
        rows = [(shape.users, 0, shape.ramp_up_s, shape.hold_s, shape.ramp_down_s)]

    coll = "\n".join(
        f"""      <collectionProp name="{i}">
        <stringProp name="s">{u}</stringProp>
        <stringProp name="d">{delay}</stringProp>
        <stringProp name="r">{ru}</stringProp>
        <stringProp name="h">{hold}</stringProp>
        <stringProp name="sd">{rd}</stringProp>
      </collectionProp>""" for i, (u, delay, ru, hold, rd) in enumerate(rows))

    return f"""<kg.apc.jmeter.threads.UltimateThreadGroup guiclass="kg.apc.jmeter.threads.UltimateThreadGroupGui" testclass="kg.apc.jmeter.threads.UltimateThreadGroup" testname="{name}" enabled="true">
  <collectionProp name="ultimatethreadgroupdata">
{coll}
  </collectionProp>
  <elementProp name="ThreadGroup.main_controller" elementType="LoopController" guiclass="LoopControlPanel" testclass="LoopController" testname="Loop Controller" enabled="true">
    <boolProp name="LoopController.continue_forever">false</boolProp>
    <intProp name="LoopController.loops">-1</intProp>
  </elementProp>
  <stringProp name="ThreadGroup.on_sample_error">continue</stringProp>
</kg.apc.jmeter.threads.UltimateThreadGroup>
<hashTree/>"""


def preset(pattern: str, users: int = 50) -> LoadShape:
    table: Dict[str, Dict[str, int]] = {
        "smoke": dict(users=2, ramp_up_s=10, hold_s=120, ramp_down_s=10),
        "ramp": dict(users=users, ramp_up_s=300, hold_s=900, ramp_down_s=120),
        "step": dict(users=users, ramp_up_s=60, hold_s=300, ramp_down_s=60, steps=5),
        "spike": dict(users=users, ramp_up_s=15, hold_s=120, ramp_down_s=60),
        "soak": dict(users=max(users // 2, 1), ramp_up_s=600, hold_s=14400, ramp_down_s=300),
        "breakpoint": dict(users=users * 4, ramp_up_s=1800, hold_s=0, ramp_down_s=60),
        "sawtooth": dict(users=users, ramp_up_s=120, hold_s=180, ramp_down_s=120, steps=4),
    }
    return LoadShape(pattern=pattern, **table.get(pattern, table["ramp"]))
