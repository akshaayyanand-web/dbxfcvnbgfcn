// FailedAuction - ATAS chart strategy (C#): "failed auction / trapped aggressors" at the previous day's high/low and value-area edges.
//
// Evidence (research/results/cook10/orderflow3_retest_failedauction.csv, real Binance BTC/ETH footprint 2024-2026): the flow-confirmed version leaned
// positive in 7 of 8 market/timeframe/level cells (about +0.03R to +0.16R per trade after realistic costs) and beat the same failed breakouts without the
// order-flow condition. NOT yet verified on NQ/ES: run it in ATAS Market Replay first (that IS the NQ test) and log the trades in journal/trades.csv.
//
// Rule (short at a high; long at a low is the mirror):
//   1. Levels for today: previous session's HIGH/LOW, and its VALUE AREA HIGH/LOW (70% of volume around the POC, built from the footprint).
//   2. Breakout bar: closes ABOVE a level with bar delta (ask - bid volume) z-score >= DeltaZ (aggressive buyers piled in).
//   3. Failure: within FailBars bars a bar closes back BELOW the level -> the breakout buyers are trapped.
//   4. Enter short at market on the next bar; stop StopAtr x ATR above the highest high since the breakout; target TargetR x risk; exit after MaxBars.
// Modes: AlertOnly = draw + alert, no orders (default - use this to practise / log); AutoTrade = send the orders.
// Risk: contracts = RiskDollars / (stop distance in points x point value), rounded down; MaxTradesPerDay; stop for the day after MaxLossesPerDay losses.
//
// Build: Visual Studio class library referencing ATAS.Indicators.dll, ATAS.Strategies.dll, ATAS.DataFeedsCore.dll (ATAS install folder); copy the DLL to
// Documents\ATAS\Strategies. Written without the ATAS SDK at hand: member names may need small fixes for your ATAS version. Research / practice tool.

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

    [DisplayName("Failed Auction (trapped aggressors)")]
    public class FailedAuction : ChartStrategy
    {
        [Display(Name = "Auto trade (off = alerts only)", GroupName = "Mode", Order = 1)] public bool AutoTrade { get; set; } = false;
        [Display(Name = "Use previous day high/low", GroupName = "Levels", Order = 10)] public bool UsePdhPdl { get; set; } = true;
        [Display(Name = "Use previous value area high/low", GroupName = "Levels", Order = 11)] public bool UseValueArea { get; set; } = true;
        [Display(Name = "Value area %", GroupName = "Levels", Order = 12)] public decimal ValueAreaPct { get; set; } = 70m;
        [Display(Name = "Session start (exchange time HHmm)", GroupName = "Levels", Order = 13)] public int SessionStart { get; set; } = 930;
        [Display(Name = "Session end (exchange time HHmm)", GroupName = "Levels", Order = 14)] public int SessionEnd { get; set; } = 1600;
        [Display(Name = "Trade from (HHmm)", GroupName = "Filters", Order = 20)] public int TradeFrom { get; set; } = 930;
        [Display(Name = "Trade until (HHmm)", GroupName = "Filters", Order = 21)] public int TradeUntil { get; set; } = 1200;
        [Display(Name = "Breakout delta z-score >=", GroupName = "Filters", Order = 22)] public decimal DeltaZ { get; set; } = 2m;
        [Display(Name = "Delta baseline (bars)", GroupName = "Filters", Order = 23)] public int DeltaBaseline { get; set; } = 78;
        [Display(Name = "Failure within (bars)", GroupName = "Filters", Order = 24)] public int FailBars { get; set; } = 3;
        [Display(Name = "Risk per trade ($)", GroupName = "Risk", Order = 30)] public decimal RiskDollars { get; set; } = 150m;
        [Display(Name = "Point value ($ per point per contract)", GroupName = "Risk", Order = 31)] public decimal PointValue { get; set; } = 2m;   // MNQ 2, NQ 20, MES 5, ES 50
        [Display(Name = "Stop beyond extreme (x ATR14)", GroupName = "Risk", Order = 32)] public decimal StopAtr { get; set; } = 0.25m;
        [Display(Name = "Target (x risk)", GroupName = "Risk", Order = 33)] public decimal TargetR { get; set; } = 2m;
        [Display(Name = "Time exit (bars)", GroupName = "Risk", Order = 34)] public int MaxBars { get; set; } = 24;
        [Display(Name = "Max trades per day", GroupName = "Risk", Order = 35)] public int MaxTradesPerDay { get; set; } = 3;
        [Display(Name = "Stop for the day after N losses", GroupName = "Risk", Order = 36)] public int MaxLossesPerDay { get; set; } = 2;

        private sealed class Setup { public decimal Level; public int Dir; public int BreakBar; public decimal Extreme; public string Name; }
        private readonly List<Setup> _pending = new();
        private readonly List<decimal> _deltas = new();
        private readonly Dictionary<decimal, decimal> _dayProfile = new();
        private decimal _pdh, _pdl, _vah, _val, _dayHigh = decimal.MinValue, _dayLow = decimal.MaxValue, _atr;
        private DateTime _sessionDate = DateTime.MinValue;
        private int _lastSeen = -1, _entryBar = -1, _tradesToday, _lossesToday;
        private decimal _entryPrice, _stopPrice;
        private int _posDir;
        private Order _stopOrder, _targetOrder;

        protected override void OnCalculate(int bar, decimal value)
        {
            if (bar < 2 || bar == _lastSeen) return;
            _lastSeen = bar;
            var k = bar - 1;                                   // evaluate the just-closed bar
            var c = GetCandle(k); var p = GetCandle(k - 1);
            var tr = Math.Max(c.High - c.Low, Math.Max(Math.Abs(c.High - p.Close), Math.Abs(c.Low - p.Close)));
            _atr = _atr == 0 ? tr : _atr + (tr - _atr) / 14m;
            var hhmm = c.Time.Hour * 100 + c.Time.Minute;      // NOTE: set the chart to exchange time (New York for CME index futures)

            // ---- new session: freeze yesterday's levels
            if (c.Time.Date != _sessionDate && hhmm >= SessionStart)
            {
                if (_sessionDate != DateTime.MinValue && _dayProfile.Count > 0)
                {
                    _pdh = _dayHigh; _pdl = _dayLow; ComputeValueArea(out _vah, out _val);
                }
                _sessionDate = c.Time.Date; _dayHigh = decimal.MinValue; _dayLow = decimal.MaxValue; _dayProfile.Clear();
                _pending.Clear(); _tradesToday = 0; _lossesToday = 0;
            }
            var inSession = hhmm >= SessionStart && hhmm < SessionEnd;
            decimal delta = 0;
            foreach (var lv in c.GetAllPriceLevels())
            {
                delta += lv.Ask - lv.Bid;
                if (inSession) _dayProfile[lv.Price] = (_dayProfile.TryGetValue(lv.Price, out var v) ? v : 0) + lv.Volume;
            }
            if (inSession) { _dayHigh = Math.Max(_dayHigh, c.High); _dayLow = Math.Min(_dayLow, c.Low); }
            var z = ZScore(delta); _deltas.Add(delta); if (_deltas.Count > DeltaBaseline) _deltas.RemoveAt(0);

            ManagePosition(k, c);
            if (_pdh == 0 || !inSession || bar < CurrentBar - 1) return;   // levels need one full session; act on live bars only

            // ---- 1) breakout bars with aggressive delta create pending setups
            foreach (var (lvl, name) in Levels())
            {
                if (lvl <= 0) continue;
                if (p.Close <= lvl && c.Close > lvl && z >= (double)DeltaZ) _pending.Add(new Setup { Level = lvl, Dir = -1, BreakBar = k, Extreme = c.High, Name = name });
                if (p.Close >= lvl && c.Close < lvl && z <= -(double)DeltaZ) _pending.Add(new Setup { Level = lvl, Dir = 1, BreakBar = k, Extreme = c.Low, Name = name });
            }
            // ---- 2) failure back inside within FailBars -> signal
            foreach (var s in _pending.ToList())
            {
                if (k == s.BreakBar) continue;
                s.Extreme = s.Dir < 0 ? Math.Max(s.Extreme, c.High) : Math.Min(s.Extreme, c.Low);
                if (k - s.BreakBar > FailBars) { _pending.Remove(s); continue; }
                var failed = s.Dir < 0 ? c.Close < s.Level : c.Close > s.Level;
                if (!failed) continue;
                _pending.Remove(s);
                if (hhmm < TradeFrom || hhmm >= TradeUntil || _tradesToday >= MaxTradesPerDay || _lossesToday >= MaxLossesPerDay || _posDir != 0) continue;
                var stop = s.Dir < 0 ? s.Extreme + StopAtr * _atr : s.Extreme - StopAtr * _atr;
                var risk = Math.Abs(c.Close - stop);
                if (risk <= InstrumentInfo.TickSize * 2) continue;
                var target = c.Close + s.Dir * TargetR * risk;
                var qty = Math.Floor(RiskDollars / (risk * PointValue));
                var msg = $"FAILED AUCTION {(s.Dir > 0 ? "LONG" : "SHORT")} at {s.Name} {s.Level}: stop {stop}, target {target}, {qty} contracts (risk {risk} pts)";
                AddAlert("Alert1", msg); this.LogInfo(msg);
                _tradesToday++;
                if (!AutoTrade || qty < 1) continue;
                Send(s.Dir, qty, stop, target, k);
            }
        }

        private IEnumerable<(decimal, string)> Levels()
        {
            if (UsePdhPdl) { yield return (_pdh, "PDH"); yield return (_pdl, "PDL"); }
            if (UseValueArea) { yield return (_vah, "VAH"); yield return (_val, "VAL"); }
        }

        private double ZScore(decimal d)
        {
            if (_deltas.Count < DeltaBaseline / 2) return 0;
            var m = _deltas.Average(); var sd = Math.Sqrt(_deltas.Select(x => Math.Pow((double)(x - m), 2)).Sum() / (_deltas.Count - 1));
            return sd > 0 ? (double)(d - m) / sd : 0;
        }

        private void ComputeValueArea(out decimal vah, out decimal val)
        {
            var lv = _dayProfile.OrderBy(x => x.Key).ToList(); var tot = lv.Sum(x => x.Value);
            var poc = lv.FindIndex(x => x.Value == lv.Max(y => y.Value)); int i = poc, j = poc; var s = lv[poc].Value;
            while (s < tot * ValueAreaPct / 100m && (i > 0 || j < lv.Count - 1))
            {
                var up = j < lv.Count - 1 ? lv[j + 1].Value : -1; var dn = i > 0 ? lv[i - 1].Value : -1;
                if (up >= dn) { j++; s += up; } else { i--; s += dn; }
            }
            vah = lv[j].Key; val = lv[i].Key;
        }

        private void Send(int dir, decimal qty, decimal stop, decimal target, int bar)
        {
            OpenOrder(new Order { Portfolio = Portfolio, Security = Security, Direction = dir > 0 ? OrderDirections.Buy : OrderDirections.Sell, Type = OrderTypes.Market, QuantityToFill = qty, Comment = "FA entry" });
            var oco = Guid.NewGuid().ToString(); var exitDir = dir > 0 ? OrderDirections.Sell : OrderDirections.Buy;
            _stopOrder = new Order { Portfolio = Portfolio, Security = Security, Direction = exitDir, Type = OrderTypes.Stop, TriggerPrice = Round(stop), QuantityToFill = qty, OCOGroup = oco, Comment = "FA stop" };
            _targetOrder = new Order { Portfolio = Portfolio, Security = Security, Direction = exitDir, Type = OrderTypes.Limit, Price = Round(target), QuantityToFill = qty, OCOGroup = oco, Comment = "FA target" };
            OpenOrder(_stopOrder); OpenOrder(_targetOrder);
            _posDir = dir; _entryBar = bar; _stopPrice = stop; _entryPrice = GetCandle(bar).Close;
        }

        private void ManagePosition(int k, IndicatorCandle c)
        {
            if (_posDir == 0) return;
            if (CurrentPosition == 0)                          // closed by stop or target
            {
                if ((_posDir > 0 && c.Close < _entryPrice) || (_posDir < 0 && c.Close > _entryPrice)) _lossesToday++;
                _posDir = 0; return;
            }
            if (k - _entryBar >= MaxBars)
            {
                foreach (var o in new[] { _stopOrder, _targetOrder }) if (o != null && o.State == OrderStates.Active) CancelOrder(o);
                OpenOrder(new Order { Portfolio = Portfolio, Security = Security, Direction = CurrentPosition > 0 ? OrderDirections.Sell : OrderDirections.Buy, Type = OrderTypes.Market, QuantityToFill = Math.Abs(CurrentPosition), Comment = "FA time exit" });
                _posDir = 0;
            }
        }

        private decimal Round(decimal p) { var t = InstrumentInfo.TickSize; return t > 0 ? Math.Round(p / t) * t : p; }
    }
}
