#!/usr/bin/env bash
# Regenerate every derived file from the figure sources, in place:
#   graphml -> *.sdl.yaml          (ax25sdl Packet.Sdl.Transcribe)
#   graphml -> spec-sdl/**/svg/    (tools/render/render_all.py)
#   doc/figure-src/*.seq -> the v2.3 draft's sequence diagrams
#              (tools/render/render_sequence.py)
#   yaml    -> the v2.3 draft's SDL figures and figure entries, its state
#              tables (between the GENERATED state-tables markers), and the
#              whole-state figures the site's viewer shows (ax25sdl
#              Packet.Sdl.Render, into doc/media/ax.25.2.3-draft/ and its whole/)
#
# Usage, from this repo's root:
#   tools/regenerate.sh <path-to-ax25sdl-checkout>
#
# The ax25sdl checkout should be at the commit in .github/ax25sdl-tooling-ref,
# which is what CI checks against. CI's regenerate job runs exactly this.
set -euo pipefail

tooling="${1:?usage: tools/regenerate.sh <path-to-ax25sdl-checkout>}"
tooling="$(cd "$tooling" && pwd)"
repo="$(cd "$(dirname "$0")/.." && pwd)"
cd "$repo"

pin="$(cat .github/ax25sdl-tooling-ref)"
have="$(git -C "$tooling" rev-parse HEAD 2>/dev/null || echo unknown)"
if [ "$have" != "$pin" ]; then
  echo "note: $tooling is at $have, not the pinned $pin; CI may disagree" >&2
fi

dotnet build "$tooling/codegen/src/Packet.Sdl.Transcribe" --configuration Release -v quiet -nologo >/dev/null
dotnet build "$tooling/codegen/src/Packet.Sdl.Render" --configuration Release -v quiet -nologo >/dev/null

shopt -s nullglob
for sdl in spec-sdl/*/*/sdl; do
  dotnet run --no-build --project "$tooling/codegen/src/Packet.Sdl.Transcribe" --configuration Release -- \
    -i "$sdl/" -o "$(dirname "$sdl")/yaml/" >/dev/null
done

python3 tools/render/render_all.py >/dev/null
python3 tools/render/render_sequence.py >/dev/null

dotnet run --no-build --project "$tooling/codegen/src/Packet.Sdl.Render" --configuration Release -- \
  --spec-sdl spec-sdl -o doc/media/ax.25.2.3-draft --doc doc/ax.25.2.3-draft.md \
  --whole doc/media/ax.25.2.3-draft/whole >/dev/null

echo "regenerated: yaml, graphml renders, draft figures, state tables, sequence diagrams"
