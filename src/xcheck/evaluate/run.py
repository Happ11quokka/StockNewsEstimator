"""run_eval 본체."""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional

from xcheck import config
from xcheck.dataset import MANIFEST_PATH, load_split
from xcheck.label import LabeledArticle, to_article

from . import log as explog
from . import citations as cite
from .metrics import Pair, classification, extraction, match_claims


class EvalRefused(RuntimeError):
    """평가 실행 거부(실행 전 검사 실패)."""


class FewShotLeak(EvalRefused):
    """few-shot 예시에 학습(train) 분할 밖 사건이 들어 있다."""


class TestSplitLocked(EvalRefused):
    """테스트 분할은 접근 관문(티켓 07) 없이 열 수 없다."""
    __test__ = False  # pytest 가 테스트 클래스로 모으지 않게


class LabelsMissing(EvalRefused):
    """judge 라벨 파일이 없다."""


FEW_SHOT_ID = re.compile(r"EV\d{14}")


def engine_few_shot_events() -> dict[str, list[str]]:
    """few-shot 예시로 쓰인 사건 ID, 출처별.

    - engine: 엔진 프롬프트(주장 추출·서술 판정)에 인용된 사건 ID + xcheck.verify.FEW_SHOT_EVENTS(있으면).
      엔진에 few-shot 을 넣을 때(티켓 11)는 judge 가이드처럼 예시마다 사건 ID 를 적거나 FEW_SHOT_EVENTS 에 올린다.
    - judge_guide: judge 라벨 가이드 예시에 인용된 사건 ID.
    """
    import xcheck.verify as engine
    from xcheck.label import guide_prompt
    from xcheck.verify import extract, narrative

    cited = FEW_SHOT_ID.findall(extract.SYSTEM + "\n" + narrative.SYSTEM)
    cited += list(getattr(engine, "FEW_SHOT_EVENTS", ()))
    return {"engine": sorted(set(cited)), "judge_guide": sorted(set(FEW_SHOT_ID.findall(guide_prompt())))}


def check_few_shot(few_shot: dict[str, list[str]], manifest_path: Path, allowed=("train",)) -> None:
    m = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    ok = set().union(*(m["splits"][s]["events"] for s in allowed))
    bad = {src: sorted(set(ids) - ok) for src, ids in few_shot.items() if set(ids) - ok}
    if bad:
        where = "; ".join(f"{src}: {', '.join(ids)}" for src, ids in bad.items())
        raise FewShotLeak(f"few-shot 예시에 {'/'.join(allowed)} 분할 밖 사건이 있다({where}). "
                          f"few-shot 은 학습(train) 분할에서만 뽑는다(스펙 Q16).")


def train_manifest(split: str, manifest_path: Path) -> Path:
    """few-shot 검사에 쓸 학습(train) 분할 manifest. live 분할은 manifest 가 따로라 학습·dev·테스트 manifest 를 본다."""
    return MANIFEST_PATH if split == "live" else manifest_path


def default_labels_dir() -> Path:
    return config.DATA_DIR / "labels"


def read_labels(labels_dir: Path, split: str, run: int) -> dict[tuple[str, str], LabeledArticle]:
    path = Path(labels_dir) / f"{split}.run{run}.jsonl"
    if not path.exists():
        raise LabelsMissing(f"judge 라벨 파일 없음: {path} (먼저 `xcheck label --split {split} --send`)")
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            la = LabeledArticle.from_json(json.loads(line))
            out[(la.event_id, la.article.id)] = la
    return out


@dataclass
class _Item:
    """평가할 기사 하나: 사건, 기사, 기준일, judge 라벨."""
    event: object
    article: object
    as_of: str
    label: LabeledArticle


def _items(events, labels: dict) -> tuple[list[_Item], int]:
    items, unlabeled = [], 0
    for e in events:
        for n in sorted(e.articles, key=lambda n: (n.published_at, n.url)):
            art = to_article(n)
            la = labels.get((e.event_id, art.id))
            if la is None:
                unlabeled += 1
                continue
            items.append(_Item(e, art, n.published_at[:10], la))
    return items, unlabeled


Guard = Callable[[str, dict], None]


def _few_shot_dict(few_shot_events) -> dict[str, list[str]]:
    if few_shot_events is None:
        return engine_few_shot_events()
    if isinstance(few_shot_events, dict):
        return {k: sorted(set(v)) for k, v in few_shot_events.items()}
    return {"given": sorted(set(few_shot_events))}


def _preflight(split, *, dart_db, news_db, manifest_path, few_shot_events, guard, purpose):
    """실행 전 검사(순서 고정): manifest 검증 → few-shot 학습 분할 검사 → 테스트 분할 관문."""
    events = load_split(split, dart_db=dart_db, news_db=news_db, manifest_path=manifest_path)
    few_shot = _few_shot_dict(few_shot_events)
    check_few_shot(few_shot, train_manifest(split, manifest_path))
    manifest_sha = json.loads(Path(manifest_path).read_text(encoding="utf-8"))["manifest_sha256"]
    ticket = None
    if split == "test":
        if guard is None:
            raise TestSplitLocked("테스트 분할은 접근 관문(최대 2회, 시각·커밋·목적 기록) 없이 평가할 수 없다(티켓 07).")
        ticket = guard(split, {"manifest_sha256": manifest_sha, "commit": explog.git_commit(), "purpose": purpose,
                               "events": len(events)})
    return events, few_shot, manifest_sha, ticket


def _llm_usage(log_path: Optional[Path], start: int, tag: Optional[str] = None) -> dict:
    """LLM 로그에서 start 바이트 이후, 이 실행의 tag 가 붙은 줄만 합친다(같은 로그에 동시에 쓰는 다른 프로세스 —
    예: judge 라벨링 — 의 호출은 뺀다). tag 를 못 붙이는 어댑터(tag 속성 없음)면 start 이후 줄 전부.
    nominal = 캐시 적중도 토큰 단가로 친 비용(재실행해도 같은 값), spent = 이번에 실제로 낸 비용."""
    from xcheck.llm import cost_usd

    tot = {"llm_calls": 0, "cached": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd_nominal": 0.0,
           "cost_usd_spent": 0.0}
    if not log_path or not Path(log_path).exists():
        return tot
    with Path(log_path).open("rb") as f:
        f.seek(start)
        for line in f:
            rec = json.loads(line)
            if tag and rec.get("tag") != tag:
                continue
            tot["llm_calls"] += 1
            tot["cached"] += bool(rec.get("cached"))
            tot["input_tokens"] += rec.get("input_tokens", 0) or 0
            tot["output_tokens"] += rec.get("output_tokens", 0) or 0
            tot["cost_usd_nominal"] += cost_usd(rec.get("model", ""), rec)
            tot["cost_usd_spent"] += rec.get("cost_usd", 0.0) or 0.0
    return tot


def _size(path) -> int:
    return Path(path).stat().st_size if path and Path(path).exists() else 0


def _pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))] if xs else 0.0


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_eval(split: str, *, dart_db: Path, news_db: Path, manifest_path: Path = MANIFEST_PATH,
             labels_dir: Optional[Path] = None, label_run: int = 1, verify: Optional[Callable] = None,
             llm=None, few_shot_events: Optional[Iterable[str] | dict] = None, guard: Optional[Guard] = None,
             purpose: str = "", note: str = "", log_path: Optional[Path] = None,
             out_dir: Optional[Path] = None, thresholds_path: Optional[Path] = None, workers: int = 1) -> dict:
    """분할 하나를 평가하고 보고서를 돌려준다. 실험 로그에 한 줄, out_dir 에 주장별 상세 파일을 쓴다.

    실행 전 검사에서 하나라도 걸리면 verify 를 한 번도 부르지 않고 EvalRefused(ManifestError) 를 낸다.
    - few_shot_events: None 이면 engine_few_shot_events()(엔진 프롬프트 + judge 가이드). 모두 train 이어야 한다.
    - guard(split, info): 테스트 분할 접근 관문(티켓 07, 보통 TestAccess). 테스트 분할은 guard 없이 거부.
      guard 가 예외를 내면 거부. guard 가 돌려준 값에 start() 가 있으면 verify 를 처음 부르기 직전에,
      done(report) 가 있으면 끝까지 갔을 때 부른다(접근 1회 소모 시점 = start).
    - verify(article, as_of, store=, llm=): 기본은 xcheck.verify.verify.
    - thresholds_path: 통과 기준 설정(기본 runs/gate.json). 보고서 gate 에 기준별 통과/실패와 값(xcheck.evaluate.gate).
    - workers: verify 를 동시에 부를 스레드 수(LLM 대기 시간을 겹친다). 결과·상세 파일 순서는 기사 순서 그대로라
      지표는 순차 실행과 같다. 지연(latency_s)은 기사별 verify 벽시계 시간이라 동시 실행이면 길어질 수 있다.
    """
    events, few_shot, manifest_sha, ticket = _preflight(split, dart_db=dart_db, news_db=news_db,
                                                manifest_path=manifest_path, few_shot_events=few_shot_events,
                                                guard=guard, purpose=purpose)
    labels_dir = Path(labels_dir or default_labels_dir())
    labels = read_labels(labels_dir, split, label_run)
    items, unlabeled = _items(events, labels)

    if verify is None:
        from xcheck.verify import verify
    if llm is None:
        from xcheck.llm import LLM
        llm = LLM.from_env()
    from xcheck.verify.disclosures import DartStore
    store = DartStore(Path(dart_db))
    log = getattr(llm, "log_path", None)

    pairs: list[Pair] = []
    cited: list[list[str]] = []
    lookup = cite.FilingLookup(dart_db)
    latencies: list[float] = []
    start = _size(log)
    rows = []
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    # 이 실행의 LLM 호출에 꼬리표를 달아, 같은 로그에 동시에 쓰는 다른 프로세스의 호출과 구분한다
    tag = f"eval:{run_id}" if hasattr(llm, "tag") else None
    prev_tag = getattr(llm, "tag", None)
    if tag:
        llm.tag = tag
    if hasattr(ticket, "start"):
        ticket.start()

    def timed(it):
        t0 = time.monotonic()
        preds = verify(it.article, date.fromisoformat(it.as_of), store=store, llm=llm)
        return preds, time.monotonic() - t0

    try:
        if workers > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=workers) as pool:
                results = list(pool.map(timed, items))  # 기사 순서 그대로
        else:
            results = [timed(it) for it in items]
        for it, (preds, latency) in zip(items, results):
            latencies.append(latency)
            got = match_claims(it.article.id, it.article.full_text, it.label.verdicts, preds)
            checks = [cite.check_pair(p, it.as_of, lookup) for p in got]
            cited += checks
            pairs += got
            rows += [{"event_id": it.event.event_id, "sector": it.event.sector, "as_of": it.as_of,
                      "rule": p.rule, "gold": p.gold.model_dump() if p.gold else None,
                      "pred": p.pred.model_dump() if p.pred else None, "citations": c}
                     for p, c in zip(got, checks)]
    finally:
        if tag:
            llm.tag = prev_tag
    usage = _llm_usage(log, start, tag)

    citations = cite.summarize(cited)
    n = len(items)
    metrics = {
        "macro_f1": None, **classification(pairs), "citations": citations,
        "as_of_violations": citations.pop("as_of_violations"),
        "as_of_violation_claims": citations.pop("as_of_violation_claims"),
        "extraction": extraction(pairs),
        "by_sector": _by_sector(rows),
        "articles": n, "articles_unlabeled": unlabeled, "verify_calls": n,
        "cost": {**usage, "per_article_usd_nominal": usage["cost_usd_nominal"] / n if n else 0.0,
                 "per_article_usd_spent": usage["cost_usd_spent"] / n if n else 0.0},
        "latency_s": {"mean": sum(latencies) / n if n else 0.0, "p50": _pct(latencies, 0.5),
                      "p95": _pct(latencies, 0.95), "total": sum(latencies)},
    }
    from xcheck.llm import models
    label_file = labels_dir / f"{split}.run{label_run}.jsonl"
    cfg = {"models": models(), "label_file": {"run": label_run, "sha256": _sha256(label_file)},
           "manifest_sha256": manifest_sha, "few_shot": few_shot, "purpose": purpose, "note": note}
    log_path = Path(log_path or explog.default_log_path())
    line = explog.append(log_path, run_id=run_id, split=split, config=cfg, metrics=metrics)
    out_dir = Path(out_dir or explog.default_out_dir())
    out_dir.mkdir(parents=True, exist_ok=True)
    detail = out_dir / f"{run_id}.json"
    detail.write_text(json.dumps({**line, "pairs": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    from . import gate
    report = {**line, "detail_path": str(detail), "gate": gate.judge(line, log_path, thresholds_path)}
    if hasattr(ticket, "done"):
        ticket.done(report)
    return report


def _by_sector(rows: list[dict]) -> dict:
    """업종별 macro-F1·주장 수(judge 주장 기준)."""
    from xcheck.verify.schema import Verdict

    by: dict[str, list[Pair]] = {}
    for r in rows:
        if r["gold"] is None:
            continue
        g = Verdict.model_validate(r["gold"])
        p = Verdict.model_validate(r["pred"]) if r["pred"] else None
        by.setdefault(r["sector"], []).append(Pair("", g, p, r["rule"]))
    return {s: {"claims": len(ps), "macro_f1": classification(ps)["macro_f1"]} for s, ps in sorted(by.items())}


# ---------- dry-run: 보내지 않고 규모·비용만 어림 ----------

CHARS_PER_TOKEN = 1.3  # 한국어 위주 텍스트의 보수적 어림(label.estimate 와 같은 값)
EST_LLM_CALLS_PER_ARTICLE = 2  # 주장 추출 1 + 서술 판정 1(서술 주장과 후보 공시가 있을 때만, 많게 잡음)
EST_NARRATIVE_EXTRA_CHARS = 1500  # 서술 판정 입력의 주장 목록 + 후보 공시
EST_OUTPUT_TOKENS_PER_CALL = 600


def estimate(split: str, *, dart_db: Path, news_db: Path, manifest_path: Path = MANIFEST_PATH,
             labels_dir: Optional[Path] = None, label_run: int = 1,
             few_shot_events: Optional[Iterable[str] | dict] = None) -> dict:
    """run_eval 이 부를 verify 횟수와 어림 비용. 아무것도 보내지 않고, 기록도 남기지 않는다.

    manifest 검증은 그대로 하고(어긋나면 ManifestError), few-shot 누수는 거부 대신 few_shot_leak 에 적는다.
    라벨 파일이 있으면 라벨 있는 기사만, 없으면 분할의 모든 기사를 verify 대상으로 센다.
    """
    from xcheck.llm import PRICES, model_for
    from xcheck.verify import extract, narrative

    events = load_split(split, dart_db=dart_db, news_db=news_db, manifest_path=manifest_path)
    try:
        check_few_shot(_few_shot_dict(few_shot_events), train_manifest(split, manifest_path))
        leak = None
    except FewShotLeak as e:
        leak = str(e)
    articles = [(e, n) for e in events for n in e.articles]
    try:
        labels = read_labels(Path(labels_dir or default_labels_dir()), split, label_run)
        items, _ = _items(events, labels)
        texts = [it.article.full_text for it in items]
        labeled = len(items)
    except LabelsMissing:
        texts = [to_article(n).full_text for _, n in articles]
        labeled = None
    in_chars = sum(len(extract.SYSTEM) + len(t) + len(narrative.SYSTEM) + len(t) + EST_NARRATIVE_EXTRA_CHARS
                   for t in texts)
    in_tok = int(in_chars / CHARS_PER_TOKEN)
    calls = len(texts) * EST_LLM_CALLS_PER_ARTICLE
    out_tok = calls * EST_OUTPUT_TOKENS_PER_CALL
    model = model_for("extract")
    p_in, p_out, _ = PRICES.get(model, (0.0, 0.0, 0.0))
    cost = (in_tok * p_in + out_tok * p_out) / 1e6
    return {"split": split, "events": len(events), "articles": len(articles), "labeled_articles": labeled,
            "verify_calls": len(texts), "llm_calls_est": calls, "model": model,
            "input_tokens_est": in_tok, "output_tokens_est": out_tok, "cost_usd_est": round(cost, 4),
            "cost_usd_per_article_est": round(cost / len(texts), 5) if texts else 0.0,
            "few_shot_leak": leak, "sends_nothing": True}
