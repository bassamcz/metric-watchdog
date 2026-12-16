"""Pick detector thresholds on the TUNE split only. The holdout split is never read here.

Selection rule, fixed before looking at results: the highest tune recall with at most
MAX_FALSE_PER_30 false-alarm days per 30 clean days (about one false card a week in morning triage).
Ties go to fewer false alarms.
"""
import itertools
import detector, inject, scoring

MAX_FALSE_PER_30 = 4
df, sp = inject.load(), inject.splits()["tune"]
start, end = sp["score_window"]
days = (inject.pd.Timestamp(end) - inject.pd.Timestamp(start)).days + 1
clean = detector.scored(df, start, end)
runs = [(inj, detector.scored(inject.apply(df, inj), start, end)) for inj in sp["injections"]]
grid = []
for zd, zw in itertools.product([4, 5, 6, 7, 8], [3, 4, 5, 6, 7, 8]):
    base = detector.flag(clean, zd, zw)
    found = {c: 0 for c in inject.CAUSES}
    for inj, sc in runs:
        found[inj["cause"]] += scoring.judge(detector.flag(sc, zd, zw), inj, base)[1] is not None
    false30 = 30 * base.day.nunique() / days
    grid.append((sum(found.values()), -false30, zd, zw, found))
    print(f"z_day {zd} z_week {zw}: recall {sum(found.values())}/{len(runs)} {found}  false alarm days per 30: {false30:.1f}")
ok = [g for g in grid if -g[1] <= MAX_FALSE_PER_30]
best = max(ok)
print(f"\npick: Z_DAY = {best[2]}, Z_WEEK = {best[3]} (recall {best[0]}/{len(runs)}, {-best[1]:.1f} false alarm days per 30)")
