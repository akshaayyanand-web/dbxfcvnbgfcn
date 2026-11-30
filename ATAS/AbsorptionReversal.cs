// AbsorptionReversal - ATAS chart strategy (C#). Trades "heavy absorption" read from ATAS's REAL footprint (bid/ask volume per price level).
//
// RESEARCH / DEMO ONLY. The same rules were tested on a real footprint (Binance BTC futures, every trade with its aggressor side,
// Nov 2024 - Oct 2026) before this file was written: see research/results/cook10/fptest.csv and the README in this folder.
// Run it in ATAS Market Replay or on a demo/sim account first. Never on a funded account until it has a positive replay record
// on the market you trade (NQ / ES / GC footprints are NOT the same as BTC's).
//
// Rule (long; short is the mirror at the bar high):
//   1. The closed bar makes a new N-bar low.
//   2. Sellers hit the bid hard at the low: volume traded AT THE BID in the bottom `ZoneTicks` of the bar is
//      >= `HeavyMult` x its median over the last `BaselineBars` bars, and >= `MinShare` of the bar's volume.
//   3. Price did not follow: the bar closes in its upper half.
//   -> buy at market on the next bar; stop `StopAtr` x ATR below the bar low; optional target `TargetR` x risk (default off); flat after
//      `MaxBars` bars (default 24 = 2 hours on a 5-minute chart). Tested on BTC: gross +0.25R/trade, +0.12R after 0.01% costs, -0.9R at CFD costs.
//   Optional (A3): also require bid volume >= `ImbalanceMult` x ask volume inside that zone.
//
// Build: Visual Studio, .NET class library targeting the framework your ATAS version uses; reference ATAS.Indicators.dll,
// ATAS.Strategies.dll, ATAS.DataFeedsCore.dll (and Utils.Common.dll if your version needs it) from the ATAS install folder.
// Copy the built DLL to  Documents\ATAS\Strategies  and restart ATAS; it appears in the chart's Strategies list.
// NOTE: written without access to the ATAS SDK, so member names may need small fixes for your ATAS version (compile errors will
// point at them). The trading logic itself does not depend on those names.

namespace ATAS.Strategies.Chart.Custom
{
    using System;
    using System.Collections.Generic;
    using System.ComponentModel;
    using System.ComponentModel.DataAnnotations;
    using System.Linq;
    using ATAS.DataFeedsCore;
    using ATAS.Indicators;
    using ATAS.Strategies.Chart;

    [DisplayName("Absorption Reversal (research)")]
    public class AbsorptionReversal : ChartStrategy
    {
        [Display(Name = "Lookback for new low/high (bars)", GroupName = "Signal", Order = 10)] public int Lookback { get; set; } = 20;
        [Display(Name = "Zone at the extreme (ticks)", GroupName = "Signal", Order = 20)] public int ZoneTicks { get; set; } = 4;
        [Display(Name = "Heavy = x median of zone volume", GroupName = "Signal", Order = 30)] public decimal HeavyMult { get; set; } = 3m;
        [Display(Name = "Zone volume >= share of bar volume", GroupName = "Signal", Order = 40)] public decimal MinShare { get; set; } = 0.25m;
        [Display(Name = "Baseline (bars) for the median", GroupName = "Signal", Order = 50)] public int BaselineBars { get; set; } = 288;
        [Display(Name = "Require bid/ask imbalance (A3)", GroupName = "Signal", Order = 60)] public bool UseImbalance { get; set; } = false;
        [Display(Name = "Imbalance: bid >= x ask in zone", GroupName = "Signal", Order = 70)] public decimal ImbalanceMult { get; set; } = 3m;
        [Display(Name = "Trade longs", GroupName = "Signal", Order = 80)] public bool TradeLongs { get; set; } = true;
        [Display(Name = "Trade shorts", GroupName = "Signal", Order = 90)] public bool TradeShorts { get; set; } = true;

        [Display(Name = "Contracts", GroupName = "Risk", Order = 100)] public decimal Contracts { get; set; } = 1m;
        [Display(Name = "Stop beyond extreme (x ATR14)", GroupName = "Risk", Order = 110)] public decimal StopAtr { get; set; } = 0.25m;
        [Display(Name = "Target (x risk, 0 = none)", GroupName = "Risk", Order = 120)] public decimal TargetR { get; set; } = 0m;      // tested best: no target, time exit
        [Display(Name = "Time exit (bars)", GroupName = "Risk", Order = 130)] public int MaxBars { get; set; } = 24;
        [Display(Name = "Max trades per day", GroupName = "Risk", Order = 140)] public int MaxTradesPerDay { get; set; } = 4;
        [Display(Name = "Session start (exchange time, HHmm)", GroupName = "Risk", Order = 150)] public int SessionStart { get; set; } = 930;
        [Display(Name = "Session end (exchange time, HHmm)", GroupName = "Risk", Order = 160)] public int SessionEnd { get; set; } = 1530;

        private readonly List<decimal> _bidZone = new();     // history of bottom-zone bid volume (sellers at the low)
        private readonly List<decimal> _askZone = new();     // history of top-zone ask volume (buyers at the high)
        private int _lastSeenBar = -1, _entryBar = -1, _tradesToday;
        private DateTime _day = DateTime.MinValue;
        private decimal _atr;
        private Order _stopOrder, _targetOrder;

        protected override void OnCalculate(int bar, decimal value)
        {
            // Work once per CLOSED bar: when bar `bar` starts forming, evaluate bar - 1.
            if (bar < 2 || bar == _lastSeenBar) return;
            _lastSeenBar = bar;
            var closed = bar - 1;
            var c = GetCandle(closed);
            var prev = GetCandle(closed - 1);

            var tr = Math.Max(c.High - c.Low, Math.Max(Math.Abs(c.High - prev.Close), Math.Abs(c.Low - prev.Close)));
            _atr = _atr == 0 ? tr : _atr + (tr - _atr) / 14m;

            // footprint zones at the bar's extremes
            var tick = InstrumentInfo.TickSize;
            decimal bidLow = 0, askLow = 0, askHigh = 0, bidHigh = 0;
            foreach (var lv in c.GetAllPriceLevels())
            {
                if (lv.Price <= c.Low + ZoneTicks * tick) { bidLow += lv.Bid; askLow += lv.Ask; }      // Bid = volume that hit the bid (sell aggression)
                if (lv.Price >= c.High - ZoneTicks * tick) { askHigh += lv.Ask; bidHigh += lv.Bid; }   // Ask = volume that lifted the offer (buy aggression)
            }
            var medBid = Median(_bidZone); var medAsk = Median(_askZone);
            Push(_bidZone, bidLow); Push(_askZone, askHigh);
            if (bar < BaselineBars / 2 + Lookback || !IsLiveBar(bar)) return;         // history only builds the baseline; trade on live bars

            var t = c.Time;                                                            // NOTE: convert to exchange time if your ATAS shows UTC
            if (t.Date != _day) { _day = t.Date; _tradesToday = 0; }
            var hhmm = t.Hour * 100 + t.Minute;

            // time exit
            if (CurrentPosition != 0 && _entryBar >= 0 && closed - _entryBar >= MaxBars) { Flatten(); return; }
            if (CurrentPosition != 0 || hhmm < SessionStart || hhmm >= SessionEnd || _tradesToday >= MaxTradesPerDay) return;

            decimal lowestPrev = decimal.MaxValue, highestPrev = decimal.MinValue;
            for (var i = closed - Lookback; i < closed; i++) { var x = GetCandle(i); lowestPrev = Math.Min(lowestPrev, x.Low); highestPrev = Math.Max(highestPrev, x.High); }
            var range = Math.Max(c.High - c.Low, tick);

            var longSig = TradeLongs && c.Low < lowestPrev && medBid > 0 && bidLow >= HeavyMult * medBid && bidLow >= MinShare * c.Volume
                          && (c.Close - c.Low) >= 0.5m * range && (!UseImbalance || bidLow >= ImbalanceMult * askLow);
            var shortSig = TradeShorts && c.High > highestPrev && medAsk > 0 && askHigh >= HeavyMult * medAsk && askHigh >= MinShare * c.Volume
                           && (c.High - c.Close) >= 0.5m * range && (!UseImbalance || askHigh >= ImbalanceMult * bidHigh);
            if (longSig == shortSig) return;

            var dir = longSig ? 1 : -1;
            var stop = longSig ? c.Low - StopAtr * _atr : c.High + StopAtr * _atr;
            var entryRef = c.Close;
            var risk = Math.Abs(entryRef - stop);
            if (risk < 2 * tick) return;
            stop = RoundToTick(stop, tick);
            var target = TargetR > 0 ? RoundToTick(entryRef + dir * TargetR * risk, tick) : 0m;

            OpenOrder(new Order { Portfolio = Portfolio, Security = Security, Direction = longSig ? OrderDirections.Buy : OrderDirections.Sell, Type = OrderTypes.Market, QuantityToFill = Contracts, Comment = "ABS entry" });
            var oco = Guid.NewGuid().ToString();
            _stopOrder = new Order { Portfolio = Portfolio, Security = Security, Direction = longSig ? OrderDirections.Sell : OrderDirections.Buy, Type = OrderTypes.Stop, TriggerPrice = stop, QuantityToFill = Contracts, OCOGroup = oco, Comment = "ABS stop" };
            OpenOrder(_stopOrder);
            if (target > 0)
            {
                _targetOrder = new Order { Portfolio = Portfolio, Security = Security, Direction = longSig ? OrderDirections.Sell : OrderDirections.Buy, Type = OrderTypes.Limit, Price = target, QuantityToFill = Contracts, OCOGroup = oco, Comment = "ABS target" };
                OpenOrder(_targetOrder);
            }
            _entryBar = closed; _tradesToday++;
            this.LogInfo($"ABS {(longSig ? "LONG" : "SHORT")} {t:yyyy-MM-dd HH:mm} zoneVol={(longSig ? bidLow : askHigh)} median={(longSig ? medBid : medAsk)} stop={stop} target={target}");
        }

        private bool IsLiveBar(int bar) => bar >= CurrentBar - 1;

        private void Flatten()
        {
            foreach (var o in new[] { _stopOrder, _targetOrder }) if (o != null && o.State == OrderStates.Active) CancelOrder(o);
            var q = Math.Abs(CurrentPosition);
            if (q > 0) OpenOrder(new Order { Portfolio = Portfolio, Security = Security, Direction = CurrentPosition > 0 ? OrderDirections.Sell : OrderDirections.Buy, Type = OrderTypes.Market, QuantityToFill = q, Comment = "ABS time exit" });
            _entryBar = -1;
        }

        private void Push(List<decimal> l, decimal v) { l.Add(v); if (l.Count > BaselineBars) l.RemoveAt(0); }
        private static decimal Median(List<decimal> l)
        {
            if (l.Count == 0) return 0;
            var s = l.OrderBy(x => x).ToList(); var m = s.Count / 2;
            return s.Count % 2 == 1 ? s[m] : (s[m - 1] + s[m]) / 2;
        }
        private static decimal RoundToTick(decimal p, decimal tick) => tick > 0 ? Math.Round(p / tick) * tick : p;
    }
}
