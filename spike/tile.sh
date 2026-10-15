#!/bin/sh
# Usage: spike/tile.sh <snapdir> <out.png> [cols]  — tile all snapshots, in order, into one image.
cols=${3:-4}; n=$(ls "$1"/*.png | wc -l | tr -d ' '); rows=$(( (n + cols - 1) / cols ))
ffmpeg -loglevel error -y -pattern_type glob -i "$1/*.png" -vf "scale=iw*2:ih*2:flags=neighbor,pad=iw+8:ih+8:4:4:white,tile=${cols}x${rows}" -frames:v 1 "$2"
