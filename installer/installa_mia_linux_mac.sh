#!/usr/bin/env bash
# Installa MIA e crea un'icona avviabile con doppio clic (Linux/macOS).
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
if [ "$(uname)" = "Darwin" ]; then
  APP="$HOME/Desktop/MIA.app/Contents/MacOS"; mkdir -p "$APP"
  printf '#!/usr/bin/env bash\ncd "%s"\nexec "%s/.venv/bin/python" main.py\n' "$ROOT" "$ROOT" > "$APP/MIA"; chmod +x "$APP/MIA"
else
  D="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"; mkdir -p "$D"
  printf '[Desktop Entry]\nType=Application\nName=MIA\nExec=%s/.venv/bin/python %s/main.py\nPath=%s\nIcon=%s/assets/images/mia_icon.png\nTerminal=false\n' "$ROOT" "$ROOT" "$ROOT" "$ROOT" > "$D/MIA.desktop"
  chmod +x "$D/MIA.desktop"
fi
echo "Fatto: icona MIA sul Desktop."
