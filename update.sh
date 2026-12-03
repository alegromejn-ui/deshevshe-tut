#!/bin/bash
# Повне оновлення: ціни -> фото та історія цін -> сайт у папці site/
set -euo pipefail
cd "$(dirname "$0")"
python3 collector/collect.py
python3 collector/images.py
python3 collector/build.py
