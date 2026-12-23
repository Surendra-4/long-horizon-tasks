#!/bin/bash
set -e

cp -R --preserve=mode /solution/app/. /app/
chmod +x /app/bin/rebuild
