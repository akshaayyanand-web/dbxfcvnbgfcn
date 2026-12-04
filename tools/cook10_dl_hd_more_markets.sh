#!/bin/bash
cd "$(dirname "$0")"
for p in spxusd grxeur ukxgbp jpxjpy wtiusd xagusd gbpjpy eurusd usdjpy; do
  for y in 2019 2020 2021 2022 2023 2024 2025; do [ -s hd/${p^^}_$y.zip ] || timeout 300 python3 /home/user/dbxfcvnbgfcn/tools/histdata_get.py hd $p $y; sleep 3; done
  for m in 1 2 3 4 5 6 7 8 9 10 11; do [ -s hd/${p^^}_2026$(printf %02d $m).zip ] || timeout 300 python3 /home/user/dbxfcvnbgfcn/tools/histdata_get.py hd $p 2026 $m; sleep 3; done
done; echo DONE
