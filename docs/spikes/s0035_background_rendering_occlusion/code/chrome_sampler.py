"""Sum CPU ticks + wchar over all chrome processes in-container."""
import json
import os

total_ticks = 0
total_wchar = 0
pids = []
for pid in os.listdir("/proc"):
    if not pid.isdigit():
        continue
    try:
        cmd = open(f"/proc/{pid}/cmdline", "rb").read().decode("utf-8", "replace")
    except OSError:
        continue
    if "engine-cache" in cmd and "chrome" in cmd:
        try:
            stat = open(f"/proc/{pid}/stat").read()
            rest = stat[stat.rindex(")") + 2:].split()
            total_ticks += int(rest[11]) + int(rest[12])
            pids.append(int(pid))
        except (OSError, ValueError, IndexError):
            continue
        try:
            for line in open(f"/proc/{pid}/io"):
                if line.startswith("wchar:"):
                    total_wchar += int(line.split(":")[1])
        except (OSError, ValueError):
            pass  # io accounting needs ptrace; CPU ticks are the signal
print(json.dumps({"pids": pids, "cpu_ticks": total_ticks, "wchar": total_wchar}))
