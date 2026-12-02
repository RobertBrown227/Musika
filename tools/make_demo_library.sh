#!/usr/bin/env bash
# Generates a small demo library with real MP3s, ID3 tags and embedded cover art.
# Usage: tools/make_demo_library.sh [output-dir]
set -euo pipefail

OUT="${1:-$(cd "$(dirname "$0")/.." && pwd)/demo-library}"
mkdir -p "$OUT"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

make_cover() { # file, top colour, bottom colour, label
  magick -size 600x600 "gradient:$2-$3" \
    -gravity center -fill 'rgba(255,255,255,0.92)' \
    -font DejaVu-Sans-Bold -pointsize 40 -annotate +0+0 "$4" \
    -blur 0x0 "$1"
}

make_track() { # path, seconds, frequency, title, artist, album, genre, year, trackno, cover
  ffmpeg -loglevel error -y \
    -f lavfi -i "sine=frequency=$3:duration=$2" \
    -i "${10}" \
    -map 0:a -map 1:v -c:a libmp3lame -b:a 128k -ac 2 -ar 44100 \
    -c:v mjpeg -id3v2_version 3 \
    -metadata title="$4" -metadata artist="$5" -metadata album="$6" \
    -metadata album_artist="$5" -metadata genre="$7" -metadata date="$8" \
    -metadata track="$9" \
    -metadata:s:v title="Album cover" -metadata:s:v comment="Cover (front)" \
    "$1"
}

# --- Aurora Fields / Northern Lights -------------------------------------------------
ALBUM="$OUT/Aurora Fields - Northern Lights"
mkdir -p "$ALBUM"
make_cover "$WORK/nl.png" '#101c33' '#5b3fd6' 'Northern Lights'
make_track "$ALBUM/01 - First Light.mp3" 26 220 "First Light" "Aurora Fields" "Northern Lights" "Electronic" "2021" "1/3" "$WORK/nl.png"
make_track "$ALBUM/02 - Polaris.mp3"     32 247 "Polaris"     "Aurora Fields" "Northern Lights" "Electronic" "2021" "2/3" "$WORK/nl.png"
make_track "$ALBUM/03 - Long Exposure.mp3" 29 262 "Long Exposure" "Aurora Fields" "Northern Lights" "Electronic" "2021" "3/3" "$WORK/nl.png"

# --- The Quiet Hours / Paper Boats ---------------------------------------------------
ALBUM="$OUT/The Quiet Hours - Paper Boats"
mkdir -p "$ALBUM"
make_cover "$WORK/pb.png" '#3d2a1c' '#c98a4b' 'Paper Boats'
make_track "$ALBUM/01 - Harbour Lights.mp3" 30 196 "Harbour Lights" "The Quiet Hours" "Paper Boats" "Folk" "2019" "1/4" "$WORK/pb.png"
make_track "$ALBUM/02 - Paper Boats.mp3"    35 208 "Paper Boats"    "The Quiet Hours" "Paper Boats" "Folk" "2019" "2/4" "$WORK/pb.png"
make_track "$ALBUM/03 - Low Tide.mp3"       28 175 "Low Tide"       "The Quiet Hours" "Paper Boats" "Folk" "2019" "3/4" "$WORK/pb.png"
make_track "$ALBUM/04 - Salt and Wood.mp3"  33 185 "Salt and Wood"  "The Quiet Hours" "Paper Boats" "Folk" "2019" "4/4" "$WORK/pb.png"

# --- Vela / Static Bloom --------------------------------------------------------------
ALBUM="$OUT/Vela - Static Bloom"
mkdir -p "$ALBUM"
make_cover "$WORK/sb.png" '#0f2b26' '#4ec9a4' 'Static Bloom'
make_track "$ALBUM/01 - Drift.mp3"  40 174 "Drift"  "Vela" "Static Bloom" "Ambient" "2023" "1/2" "$WORK/sb.png"
make_track "$ALBUM/02 - Bloom.mp3"  38 329 "Bloom"  "Vela" "Static Bloom" "Ambient" "2023" "2/2" "$WORK/sb.png"

echo "Demo library written to: $OUT"
find "$OUT" -name '*.mp3' | sort
