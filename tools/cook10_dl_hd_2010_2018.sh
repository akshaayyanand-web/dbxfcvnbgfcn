#!/bin/bash
cd "$(dirname "$0")"
for p in nsxusd spxusd xauusd usdjpy; do
  for y in 2010 2011 2012 2013 2014 2015 2016 2017 2018; do [ -s hd/${p^^}_$y.zip ] || timeout 300 python3 /home/user/dbxfcvnbgfcn/tools/histdata_get.py hd $p $y; sleep 3; done
done; echo DONE
