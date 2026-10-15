#!/bin/sh
# Usage: spike/run.sh <schedule> <outdir> [extra mame args...]
# Runs Utopia under spike/driver.lua. Headless and unthrottled unless overridden.
set -e
sched=$1; outdir=$2; shift 2
mkdir -p "$outdir"
SPIKE_SCHEDULE=$sched SPIKE_OUT=$outdir/out.txt \
  mame intv -rompath roms -cart roms/Utopia_1981_Mattel.bin \
  -autoboot_script spike/driver.lua -autoboot_delay 0 \
  -snapshot_directory "$outdir/snap" -cfg_directory "$outdir/cfg" \
  -nvram_directory "$outdir/nvram" -diff_directory "$outdir/diff" \
  -sound none -skip_gameinfo -video none -seconds_to_run 600 -nothrottle "$@" \
  > "$outdir/mame.log" 2>&1
