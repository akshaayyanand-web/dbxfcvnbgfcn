#!/bin/bash
# Binance USD-M BTCUSDT daily "metrics" (5-min open interest etc.), sequential with a pause. Args: START END
cd "$(dirname "$0")/metrics_raw"; d=$1
while [[ "$d" < "$2" || "$d" == "$2" ]]; do
  f="BTCUSDT-metrics-$d.zip"
  if [ ! -s "$f" ]; then code=$(curl -s --retry 3 -o "$f" -w "%{http_code}" "https://data.binance.vision/data/futures/um/daily/metrics/BTCUSDT/$f"); [ "$code" != "200" ] && rm -f "$f"; sleep 0.25; fi
  d=$(date -I -d "$d + 1 day")
done; echo DONE
