#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 ARMSX2 Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

set -eu
git -C "$(dirname "$0")" archive --format=zip --output="${1:?pass a ZIP output path}" HEAD -- \
  panel-kit/{README.md,FONTS.md,MCP.md,COPYING,pine_debug_live.py} \
  panel-kit/pine_debug/{__init__,analysis,android,client}.py
