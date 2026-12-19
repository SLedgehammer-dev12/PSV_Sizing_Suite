#!/bin/bash
set -euo pipefail

# Read version from core module (suppress WeasyPrint warnings on stderr)
VERSION=$(python3 -c "import sys; sys.path.insert(0,'.'); from core import __version_tag__; print(__version_tag__)" 2>&1 | grep -E '^v[0-9]' || echo "v2.3.0")
APPNAME="PSV_Sizing_Suite_${VERSION}"

echo "============================================="
echo "PSV Sizing Suite ${VERSION} - macOS Build"
echo "============================================="
echo ""

ARCH=$(uname -m)
echo "Architecture: ${ARCH}"

# ---------- Check Python ----------
if ! command -v python3 &> /dev/null; then
    echo "[ERROR] Python 3 not found. Install Python 3.13+"
    echo "  brew install python@3.13"
    exit 1
fi

# ---------- Virtual Environment ----------
echo "[1/6] Creating virtual environment..."
python3 -m venv .venv
source .venv/bin/activate

# ---------- Install Dependencies ----------
echo "[2/6] Installing dependencies..."
pip3 install --upgrade pip --quiet
pip3 install -r requirements.txt --quiet
pip3 install pyinstaller --quiet
pip3 install dmgbuild --quiet

# ---------- Clean ----------
echo "[3/6] Cleaning previous builds..."
rm -rf "dist/${APPNAME}" build "dist/${APPNAME}.app" "dist/${APPNAME}.dmg" "*.spec"

# ---------- PyInstaller Build ----------
echo "[4/6] Building .app bundle (this may take several minutes)..."

pyinstaller --noconsole \
    --name "${APPNAME}" \
    --icon "assets/icon.icns" \
    --add-data "vendor_data:vendor_data" \
    --osx-bundle-identifier "com.psv.sizing-suite" \
    --target-architecture "${ARCH}" \
    --noupx \
    --hidden-import desktop.auth \
    --hidden-import desktop.base_tab \
    --hidden-import desktop.theme \
    --hidden-import desktop.tabs \
    --hidden-import desktop.tabs_extra \
    --hidden-import desktop.workers \
    --hidden-import desktop.graph_window \
    --hidden-import desktop.vendor_window \
    --hidden-import desktop.report_generator \
    --hidden-import desktop.db_window \
    --hidden-import desktop.piping_window \
    --hidden-import desktop.self_test_window \
    --hidden-import desktop.unit_converter_window \
    --hidden-import desktop.viewer_3d \
    --hidden-import core.kb_coefficient \
    --hidden-import core.units \
    --hidden-import core.piping \
    --hidden-import core.valve_types \
    --hidden-import core.advanced_sizing \
    --hidden-import core.direct_integration \
    --hidden-import core.geometry_3d \
    --hidden-import core.self_test \
    --hidden-import core.storage \
    --hidden-import core.engine \
    --hidden-import core.thermo_props \
    --hidden-import core.constants \
    --hidden-import core.updater \
    --hidden-import core.validation \
    --hidden-import core.noise \
    --hidden-import core.reaction_force \
    --hidden-import core.unit_converter \
    --hidden-import core.vendor_catalog \
    --hidden-import core.valve_selection \
    --hidden-import core.liquid_relief \
    --hidden-import core.gas_relief \
    --hidden-import core.two_phase \
    --hidden-import core.fire_scenarios \
    --hidden-import core.thermal_expansion \
    --hidden-import core.blowby \
    --hidden-import core \
    --hidden-import desktop.app \
    --hidden-import sqlite3 \
    --hidden-import certifi \
    --hidden-import cryptography \
    --hidden-import cryptography.hazmat.primitives.asymmetric.ed25519 \
    --hidden-import PyQt5 \
    --hidden-import PyQt5.QtCore \
    --hidden-import PyQt5.QtGui \
    --hidden-import PyQt5.QtWidgets \
    --hidden-import PyQt5.QtSvg \
    --hidden-import matplotlib \
    --hidden-import matplotlib.backends.backend_qt5agg \
    --hidden-import matplotlib.figure \
    --hidden-import matplotlib.pyplot \
    --hidden-import mpl_toolkits.mplot3d \
    --hidden-import mpl_toolkits.mplot3d.art3d \
    --hidden-import numpy \
    --hidden-import CoolProp \
    --hidden-import CoolProp.CoolProp \
    --hidden-import pydantic \
    --hidden-import email \
    --hidden-import email.mime.text \
    --hidden-import email.mime.multipart \
    --hidden-import email.parser \
    --hidden-import email.header \
    --hidden-import email.utils \
    --hidden-import email.message \
    --hidden-import email.policy \
    --hidden-import importlib.metadata \
    --exclude-module PyQt5.QtSql \
    --exclude-module PyQt5.QtQml \
    --exclude-module PyQt5.QtNetwork \
    --exclude-module PyQt5.QtTest \
    --exclude-module PyQt5.QtXml \
    main.py 2>&1 | tail -5

if [ ! -d "dist/${APPNAME}.app" ]; then
    echo "[ERROR] Build failed. Check output above."
    exit 1
fi
echo "  ✓ .app bundle created"

# Remove quarantine flag from the app bundle
xattr -cr "dist/${APPNAME}.app" 2>/dev/null || true
echo "  ✓ Quarantine flag removed"

# ---------- Code Sign (optional) ----------
echo "[5/6] Code signing..."
if security find-identity -v -p basic 2>/dev/null | grep -q "Developer ID"; then
    codesign --deep --force --verify --verbose \
        --options runtime \
        --sign "Developer ID Application" \
        "dist/${APPNAME}.app" 2>&1 | tail -3
    echo "  ✓ Signed with Developer ID"
else
    echo "  - No Developer ID certificate found — skipping sign (Gatekeeper warning expected)"
fi

# ---------- Create DMG ----------
echo "[6/6] Creating DMG (hdiutil)..."
rm -f "dist/${APPNAME}.dmg"
hdiutil create -srcfolder "dist/${APPNAME}.app" \
    -volname "${APPNAME}" \
    -fs HFS+ -format UDRW -size 500m \
    "dist/${APPNAME}-tmp.dmg"
hdiutil convert "dist/${APPNAME}-tmp.dmg" \
    -format UDZO -imagekey zlib-level=9 \
    -o "dist/${APPNAME}.dmg"
rm -f "dist/${APPNAME}-tmp.dmg"
echo "  ✓ DMG created: dist/${APPNAME}.dmg"

if [ ! -f "dist/${APPNAME}.dmg" ]; then
    echo "[ERROR] DMG creation failed"
    exit 1
fi

# ---------- Notarize (optional) ----------
if [ -n "${APPLE_ID:-}" ] && [ -n "${APPLE_PASSWORD:-}" ] && [ -n "${APPLE_TEAM_ID:-}" ]; then
    echo "[+] Notarizing with Apple..."
    xcrun notarytool submit "dist/${APPNAME}.dmg" \
        --apple-id "${APPLE_ID}" \
        --password "${APPLE_PASSWORD}" \
        --team-id "${APPLE_TEAM_ID}" \
        --wait 2>&1 | tail -5
    xcrun stapler staple "dist/${APPNAME}.dmg" 2>&1
    echo "  ✓ Notarized"
else
    echo "  - Apple ID not configured — skipping notarization"
    echo "  - To enable: export APPLE_ID, APPLE_PASSWORD, APPLE_TEAM_ID"
fi

# ---------- Summary ----------
echo ""
echo "============================================="
echo "BUILD COMPLETE!"
echo "============================================="
echo ""
echo "Output:"
ls -lh "dist/${APPNAME}.dmg" 2>/dev/null || echo "  DMG not found"
echo ""
echo "NOTE: This build is unsigned. macOS Gatekeeper may show a warning."
echo "  To run: Right-click → Open, then click 'Open' in the dialog."
echo ""
