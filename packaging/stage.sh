#!/usr/bin/env bash
set -euo pipefail
install -D -m 0755 qr-share.py "$STAGE$INSTALL_PREFIX/bin/$PKG_NAME"
