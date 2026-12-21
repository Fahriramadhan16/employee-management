"""Cache privat per sesi, dibatasi pada satu revisi dan tanggal WIB."""

from collections import OrderedDict

from analytics import (
    build_agenda,
    build_insights,
    compute_kpis,
    enrich,
    find_quality_issues,
    hiring_series,
    monthly_trend,
    workforce,
)


class Snapshot:
    def __init__(self, store, today):
        self.revision, self.master, self.raw = store.snapshot()
        self.key = (str(store.path), self.revision, today)
        self.today = today
        self.df = enrich(self.raw[self.raw.deleted_at.isna()].copy(), today)
        self.trash = self.raw[self.raw.deleted_at.notna()].copy()
        self.cache = OrderedDict()

    def get(self, key, compute):
        index = (self.key, key)
        if index not in self.cache:
            self.cache[index] = compute()
            if len(self.cache) > 20:
                self.cache.popitem(last=False)
        self.cache.move_to_end(index)
        return self.cache[index]

    def view(self, scope):
        return self.df[self.df.department.isin(scope)] if scope else self.df

    def overview(self, scope):
        scope = tuple(sorted(scope))

        def compute():
            frame = self.view(scope)
            issues = find_quality_issues(frame, self.today, departments=self.master)
            agenda = build_agenda(frame, self.today, 30)
            return dict(
                kpis=compute_kpis(frame, self.today),
                insights=build_insights(frame, self.today, issues, agenda),
                issues=issues,
                agenda=agenda,
                trend=monthly_trend(frame, self.today),
                movement=workforce(frame, self.today),
            )

        return self.get(("dashboard", scope), compute)

    def series(self, scope, freq):
        scope = tuple(sorted(scope))
        return self.get(("series", scope, freq), lambda: hiring_series(self.view(scope), self.today, freq))
