#!/bin/sh
# usage: sampler.sh outfile intervalseconds ; runs until killed
out="$1"; iv="${2:-5}"
echo "ts,name,cpu,mem,memperc" > "$out"
while true; do
  ts=$(date +%s)
  docker stats --no-stream --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}},{{.MemPerc}}' | grep '^peak-sales' | sed "s/^/$ts,/" >> "$out"
  vm_stat | awk -v ts=$ts 'NR==1{ps=16384} /Pages free/{f=$3} /Pages inactive/{i=$3} /Swapouts/{so=$2} END{printf "%s,HOST_free_plus_inactive_MB,%d\n", ts, (f+i)*16384/1048576}' >> "$out"
  sleep "$iv"
done
