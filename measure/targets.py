"""When each target's Swift files were compiled in a stamped build log, the timing summary, and how idle the CPU was."""

import collections
import pathlib
import re
import sys

STEP: re.Pattern[str] = re.compile(
    r"\s*([\d.]+) (Swift\w+|CompileAsset\w+|Ld|CodeSign|PhaseScript\w+) .*in target '([^']+)'"
)

log, cpu = (pathlib.Path(name).read_text(errors="replace").splitlines() for name in sys.argv[1:3])
seen: dict[tuple[str, str], list[float]] = collections.defaultdict(list)
for line in log:
    if found := STEP.match(line):
        seen[found[3], found[2]].append(float(found[1]))
for (target, kind), times in sorted(seen.items(), key=lambda row: min(row[1])):
    print(f"  {target:28} {kind:24} n {len(times):4} first {min(times):6.0f} last {max(times):6.0f}")
on = False
for line in log:
    on = on or "Build Timing Summary" in line
    if on and "seconds" in line:
        print("  ", line[8:].strip())
rows = [row.split() for row in cpu if re.match(r"\s*[\d.]+\s", row)]
# The first report of iostat is the mean since the machine started.
print("  CPU idle, every ten seconds:", [int(row[-4]) for row in rows if len(row) >= 6 and row[-4].isdigit()][1:])
