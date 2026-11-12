"""감사표: 데이터 구멍을 먼저 보이게 한다."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

MIN_EVENTS_PER_HALF = 270


@dataclass
class Audit:
    totals: dict
    events_by_year_sector: dict[tuple[int, str], int]
    per_event: dict[str, dict[str, int]]
    companies_without_news: list[str]
    links: dict[str, int]
    sector_mix: dict[str, dict[str, int]]
    largest: list[tuple[str, str, int, int, str, str]]

    def markdown(self) -> str:
        t = self.totals
        out = ["# 사건 데이터셋 감사표", ""]
        out += ["## 요약", "",
                f"- 전체 사건 {t['events']} (공시 {t['disclosures']}건)",
                f"- 기간 내(최초 공시 {t['period'][0]}~{t['period'][1]}) 사건 {t['in_period']}, "
                f"그중 뉴스가 붙은 사건 {t['with_news']}",
                f"- 학습 절반(train+dev) {t['train_half']} / 테스트 {t['test']} "
                f"(기준 반쪽 {MIN_EVENTS_PER_HALF}건)", ""]
        short = [n for n, v in (("학습 절반", t["train_half"]), ("테스트", t["test"]))
                 if v < MIN_EVENTS_PER_HALF]
        if short:
            out += [f"> **{', '.join(short)}이(가) {MIN_EVENTS_PER_HALF}건 미만.** 대응안: "
                    "(a) 연결 조건 완화(창 +3일 확대, 키워드 확대) "
                    "(b) OpenDART 로 2021~2022 공시 보강 — 사용자 결정 필요", ""]

        out += ["## 분할별 사건·공시·기사 수", "",
                "| 분할 | 사건 | 공시 | 기사 | 사건당 공시 | 사건당 기사 |", "|---|---:|---:|---:|---:|---:|"]
        for name, v in self.per_event.items():
            n = v["events"] or 1
            out.append(f"| {name} | {v['events']} | {v['disclosures']} | {v['articles']} | "
                       f"{v['disclosures'] / n:.2f} | {v['articles'] / n:.2f} |")

        years = sorted({y for y, _ in self.events_by_year_sector})
        sectors = sorted({s for _, s in self.events_by_year_sector})
        out += ["", "## 연도·업종별 사건 수 (뉴스가 붙은 사건, 최초 공시 연도)", "",
                "| 업종 | " + " | ".join(map(str, years)) + " | 계 |",
                "|---|" + "---:|" * (len(years) + 1)]
        for s in sectors:
            row = [self.events_by_year_sector.get((y, s), 0) for y in years]
            out.append(f"| {s} | " + " | ".join(map(str, row)) + f" | {sum(row)} |")

        tot = {k: sum(v.values()) or 1 for k, v in self.sector_mix.items()}
        all_sectors = sorted({s for v in self.sector_mix.values() for s in v},
                             key=lambda s: -sum(v.get(s, 0) for v in self.sector_mix.values()))
        out += ["", "## 학습/테스트 업종 구성 비교", "",
                "| 업종 | train+dev | 비중 | test | 비중 | 차이(%p) |", "|---|---:|---:|---:|---:|---:|"]
        for s in all_sectors:
            a, b = self.sector_mix["train+dev"].get(s, 0), self.sector_mix["test"].get(s, 0)
            pa, pb = 100 * a / tot["train+dev"], 100 * b / tot["test"]
            out.append(f"| {s} | {a} | {pa:.1f}% | {b} | {pb:.1f}% | {pb - pa:+.1f} |")

        out += ["", "## 묶기 규칙별 연결 건수", "", "| 규칙 | 건수 |", "|---|---:|"]
        out += [f"| {k} | {v} |" for k, v in self.links.items()]
        out += ["", "`out_of_db_start` = 원공시가 DB 밖이라 DB 안 최초 공시(정정·해지)에서 시작한 사건 수."]

        out += ["", "## 뉴스 0건 기업 (기간 내 공급계약 공시는 있으나 연결된 기사 없음)", ""]
        out += [f"- {n}" for n in self.companies_without_news] or ["- 없음"]

        out += ["", "## 공시가 가장 많은 사건", "",
                "| 사건 | 기업 | 공시 | 기사 | 기간 | 분할 |", "|---|---|---:|---:|---|---|"]
        for eid, name, nd, na, span, split in self.largest:
            out.append(f"| {eid} | {name} | {nd} | {na} | {span} | {split} |")
        return "\n".join(out) + "\n"


def build_audit(events, links, period) -> Audit:
    in_period = [e for e in events if period[0] <= e.start_date <= period[1]]
    in_split = [e for e in events if e.split]
    halves = {"train": ["train"], "dev": ["dev"], "train+dev": ["train", "dev"], "test": ["test"]}
    per_event = {}
    for name, members in halves.items():
        evs = [e for e in in_split if e.split in members]
        per_event[name] = {"events": len(evs),
                           "disclosures": sum(len(e.disclosures) for e in evs),
                           "articles": sum(len(e.articles) for e in evs)}
    by_ys = Counter((e.year, e.sector) for e in in_split)
    news_by_corp: Counter = Counter()
    names = {}
    for e in in_period:
        names[e.corp_code] = e.corp_name
        news_by_corp[e.corp_code] += len(e.articles)
    no_news = sorted(names[c] for c, n in news_by_corp.items() if n == 0)
    mix = {"train+dev": dict(Counter(e.sector for e in in_split if e.split in ("train", "dev"))),
           "test": dict(Counter(e.sector for e in in_split if e.split == "test"))}
    largest = [(e.event_id, e.corp_name, len(e.disclosures), len(e.articles),
                f"{e.start_date}~{e.disclosures[-1].rcept_dt}", e.split or "-")
               for e in sorted(events, key=lambda e: (-len(e.disclosures), e.event_id))[:5]]
    totals = {"events": len(events), "disclosures": sum(len(e.disclosures) for e in events),
              "period": period, "in_period": len(in_period), "with_news": len(in_split),
              "train_half": per_event["train+dev"]["events"], "test": per_event["test"]["events"]}
    return Audit(totals, dict(by_ys), per_event, no_news, dict(links), mix, largest)
