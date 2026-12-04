# SABR (Hagan 2002, beta = 1 for BTC) fitted per expiry to Deribit mark IVs; Dupire local vol from the fitted implied-variance surface
# via Gatheral's formula in log-moneyness k = ln(K/F):  sigma_loc^2 = (dw/dT) / (1 - k/w dw/dk + 1/4(-1/4 - 1/w + k^2/w^2)(dw/dk)^2 + 1/2 d2w/dk2)
import numpy as np, pandas as pd
from scipy.optimize import least_squares
def hagan(F, K, T, a, b, r, n):
    F, K = np.asarray(F, float), np.asarray(K, float); fk = F * K; lfk = np.log(F / K); fkb = fk ** ((1 - b) / 2)
    z = n / a * fkb * lfk; x = np.log((np.sqrt(1 - 2 * r * z + z * z) + z - r) / (1 - r)); zx = np.where(np.abs(z) < 1e-7, 1.0, z / np.where(np.abs(x) < 1e-12, 1e-12, x))
    den = fkb * (1 + (1 - b) ** 2 / 24 * lfk ** 2 + (1 - b) ** 4 / 1920 * lfk ** 4)
    corr = 1 + ((1 - b) ** 2 / 24 * a * a / fk ** (1 - b) + r * b * n * a / (4 * fkb) + (2 - 3 * r * r) / 24 * n * n) * T
    return a / den * zx * corr
def fit(F, K, T, iv):
    o = np.argsort(K); a0 = float(np.interp(F, K[o], iv[o]))
    f = lambda p: hagan(F, K, T, p[0], 1.0, p[1], p[2]) - iv
    r = least_squares(f, [a0, -0.1, 1.0], bounds=([1e-3, -0.999, 1e-3], [5, 0.999, 10])); return r.x, float(np.sqrt(np.mean(f(r.x) ** 2)))
if __name__ == "__main__":
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    ch = pd.read_pickle("chain_now.pkl"); now = pd.Timestamp(int(ch.creation_timestamp.max()), unit="ms", tz="UTC")
    p = ch.instrument_name.str.split("-", expand=True); ch["exp"] = pd.to_datetime(p[1], format="%d%b%y").dt.tz_localize("UTC") + pd.Timedelta(hours=8)
    ch["K"] = p[2].astype(float); ch["cp"] = p[3]; ch["T"] = (ch.exp - now).dt.total_seconds() / (365 * 86400); ch["F"] = ch.underlying_price.astype(float); ch["iv"] = ch.mark_iv.astype(float) / 100
    ch = ch[(ch["T"] > 5 / 365) & (ch.iv > 0)].copy(); ch["k"] = np.log(ch.K / ch.F)
    ch = ch[((ch.cp == "C") & (ch.k >= 0)) | ((ch.cp == "P") & (ch.k < 0))]
    rows = []; fits = {}
    for e, g in ch.groupby("exp"):
        g = g[np.abs(g.k) < 0.6]
        if len(g) < 6: continue
        F, T = g.F.median(), g["T"].iloc[0]; (a, r, n), err = fit(F, g.K.to_numpy(), T, g.iv.to_numpy()); fits[T] = (F, a, r, n)
        rows.append(dict(expiry=e.date(), days=round(T * 365, 1), forward=round(F), strikes=len(g), atm_iv=round(100 * float(hagan(F, F, T, a, 1, r, n)), 1), alpha=round(a, 3), rho=round(r, 3), nu=round(n, 3), fit_rmse_vol_pts=round(100 * err, 2)))
    S = pd.DataFrame(rows); pd.set_option("display.width", 200); print("SABR fits per expiry (beta = 1), snapshot", now); print(S.to_string(index=False))
    Ts = np.array(sorted(fits)); ks = np.linspace(-0.4, 0.4, 81)
    W = np.array([[float(hagan(fits[T][0], fits[T][0] * np.exp(k), T, fits[T][1], 1.0, fits[T][2], fits[T][3])) ** 2 * T for k in ks] for T in Ts])
    Tg = np.linspace(Ts[0], min(Ts[-1], 1.0), 60); Wg = np.array([[np.interp(t, Ts, W[:, j]) for j in range(len(ks))] for t in Tg])
    dk = ks[1] - ks[0]; wT = np.gradient(Wg, Tg, axis=0); wk = np.gradient(Wg, dk, axis=1); wkk = np.gradient(wk, dk, axis=1)
    den = 1 - ks / Wg * wk + .25 * (-.25 - 1 / Wg + ks ** 2 / Wg ** 2) * wk ** 2 + .5 * wkk; lv = np.where((wT > 0) & (den > 0), np.sqrt(np.clip(wT / np.where(den > 0, den, 1), 0, None)), np.nan)
    print(f"\nDupire local vol grid {lv.shape}: {100*np.mean(~np.isfinite(lv)):.1f}% of points arbitrage-flagged (calendar dw/dT<=0 or butterfly denominator<=0)")
    iv_g = np.sqrt(Wg / Tg[:, None]); j0 = np.argmin(np.abs(ks)); i30 = np.argmin(np.abs(Tg - 30 / 365)); jm = np.argmin(np.abs(ks + .2)); jp = np.argmin(np.abs(ks - .2))
    print(f"30-day: ATM implied {100*iv_g[i30, j0]:.1f}% local {100*lv[i30, j0]:.1f}% | 20% below: implied {100*iv_g[i30, jm]:.1f}% local {100*lv[i30, jm]:.1f}% | 20% above: implied {100*iv_g[i30, jp]:.1f}% local {100*lv[i30, jp]:.1f}%")
    fig, ax = plt.subplots(1, 3, figsize=(17, 4.6))
    for T in Ts[:8]:
        F, a, r, n = fits[T]; g = ch[np.isclose(ch["T"], T)]; kk = np.linspace(g.k.min(), g.k.max(), 100)
        ax[0].scatter(g.k, 100 * g.iv, s=8); ax[0].plot(kk, 100 * hagan(F, F * np.exp(kk), T, a, 1, r, n), lw=1.2, label=f"{T*365:.0f}d")
    ax[0].set(title="BTC smiles: Deribit marks (dots) vs SABR fits", xlabel="log-moneyness ln(K/F)", ylabel="implied vol %"); ax[0].legend(fontsize=7)
    im = ax[1].contourf(ks, Tg * 365, 100 * iv_g, 30); fig.colorbar(im, ax=ax[1]); ax[1].set(title="SABR implied vol surface (%)", xlabel="ln(K/F)", ylabel="days")
    im = ax[2].contourf(ks, Tg * 365, 100 * lv, 30); fig.colorbar(im, ax=ax[2]); ax[2].set(title="Dupire local vol surface (%)", xlabel="ln(K/F)", ylabel="days")
    fig.suptitle(f"Deribit BTC options {now:%Y-%m-%d %H:%M} UTC"); fig.tight_layout(); fig.savefig("btc_vol_surface.png", dpi=110); S.to_csv("sabr_today.csv", index=False)
