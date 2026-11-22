"""`xcheck dataset ...` 하위 명령."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from xcheck import config


def _news_db_default() -> Path:
    return config.DATA_DIR / "news.sqlite"


def add_parser(sub: argparse._SubParsersAction) -> None:
    from . import MANIFEST_PATH

    p = sub.add_parser("dataset", help="사건 데이터셋: 뉴스 적재, 사건 구성·분할, manifest, 감사표")
    dsub = p.add_subparsers(dest="dataset_cmd", required=True)

    ln = dsub.add_parser("load-news", help="뉴스 xlsx → 로컬 SQLite")
    ln.add_argument("--xlsx", type=Path, default=config.NEWS_XLSX)
    ln.add_argument("--news-db", type=Path, default=None)

    for name, help_ in (("build", "사건 구성·분할 + 감사표 (--freeze 로 manifest 동결)"),
                        ("check", "다시 만든 분할이 동결 manifest 와 같은지 확인")):
        sp = dsub.add_parser(name, help=help_)
        sp.add_argument("--dart-db", type=Path, default=config.DART_DB)
        sp.add_argument("--news-db", type=Path, default=None)
        sp.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
        if name == "build":
            sp.add_argument("--freeze", action="store_true", help="분할을 manifest 로 동결")
            sp.add_argument("--audit-out", type=Path, default=None,
                            help="감사표 마크다운 저장 경로 (기본: DATA_DIR/audit.md)")
    lb = dsub.add_parser("live-build", help="실시간 검증 사건(2026 공급계약 + NAVER API HUB 기사) → live 분할. "
                                            "기본 dry-run(검색 요청 수만), --send 로 NAVER 호출")
    lb.add_argument("--send", action="store_true", help="캐시에 없는 검색 요청을 NAVER API HUB 로 보낸다")
    lb.add_argument("--freeze", action="store_true", help="live 분할을 live manifest 로 동결")
    lb.add_argument("--main-db", type=Path, default=None, help="원 DART DB(읽기 전용, 기본 XCHECK_DART_DB)")
    lb.add_argument("--extra-db", type=Path, action="append", default=None,
                    help="OpenDART 수집본(여러 번, 기본 DATA_DIR/dart_gap_2026q2/dart_live.sqlite, DATA_DIR/dart_live.sqlite)")
    lb.add_argument("--live-dart-db", type=Path, default=None, help="합친 DART DB(기본 DATA_DIR/live/dart_2026.sqlite)")
    lb.add_argument("--news-db", type=Path, default=None, help="NAVER 원 응답·기사 DB(기본 DATA_DIR/live/naver_news.sqlite)")
    lb.add_argument("--manifest", type=Path, default=None, help="live manifest(기본 splits/live_manifest.json)")
    lb.add_argument("--main-manifest", type=Path, default=MANIFEST_PATH, help="겹침 검사용 학습·dev·테스트 manifest")
    lb.add_argument("--delay", type=float, default=0.12, help="NAVER 호출 사이 간격(초)")
    lb.set_defaults(func=run_live)
    lp = dsub.add_parser("live-pin", help="선별 목록이 없는 예전 live manifest 에 동결 당시 기사 목록(라벨 파일의 사건·url)을 "
                                          "고정한다. 동결본 해시와 같을 때만 쓴다(ticket 19)")
    lp.add_argument("--from-labels", type=Path, default=None,
                    help="(event_id, url) 을 읽을 라벨 파일(기본 DATA_DIR/labels/live.run1.jsonl)")
    lp.add_argument("--live-dart-db", type=Path, default=None, help="합친 DART DB(기본 DATA_DIR/live/dart_2026.sqlite)")
    lp.add_argument("--news-db", type=Path, default=None, help="NAVER 기사 DB(기본 DATA_DIR/live/naver_news.sqlite)")
    lp.add_argument("--manifest", type=Path, default=None, help="live manifest(기본 splits/live_manifest.json)")
    lp.set_defaults(func=run_live_pin)
    p.set_defaults(func=run)


def run_live(args: argparse.Namespace) -> int:
    import json

    from . import ManifestError
    from .events import group_events
    from .live import (LIVE, build_live, build_live_dart_db, default_paths, fetch_requests, freeze_live_manifest,
                       index_responses, plan_requests, summarize_live, summary_lines, write_live_articles)

    d = default_paths()
    dart_db = args.live_dart_db or d["dart_db"]
    news_db = args.news_db or d["news_db"]
    added = build_live_dart_db(args.main_db or d["main_db"], args.extra_db or d["extra_dbs"], dart_db)
    print(f"합친 DART DB → {dart_db} (소스별 공급계약 공시 {', '.join(f'{Path(k).name} {v}' for k, v in added.items())})")
    events, _ = group_events(dart_db)
    reqs = plan_requests(events)
    st = fetch_requests(reqs, news_db, send=args.send, delay=args.delay)
    print(f"NAVER 검색 요청 {st['planned']}건(기업 {len({r.stock_code for r in reqs})}곳): 캐시 {st['cached']} · "
          f"보낼 {st['to_send']} · 이번에 보냄 {st['sent']}")
    if st["to_send"]:
        print(f"[dry-run] 보내지 않음. 실제 호출은 --send (하루 한도 25,000회 안, 간격 {args.delay}s)")
        return 0
    n = index_responses(events, news_db)
    manifest = Path(args.manifest or d["manifest_path"])
    pinned = json.loads(manifest.read_text(encoding="utf-8"))["splits"][LIVE].get("selection") \
        if manifest.exists() else None
    if pinned is not None:
        print(f"동결된 선별 목록 {len(pinned)}건을 따른다({manifest})")
    ds = build_live(dart_db=dart_db, news_db=news_db, selection=pinned)
    write_live_articles(ds, news_db)
    summary = summarize_live(ds)
    print(f"기업 이름이 나온 검색 결과 {n}건 → news 표, live 기사 → live_articles 표 ({news_db})")
    print("\n".join(summary_lines(summary)))
    out = Path(news_db).parent / "summary.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"요약 → {out}")
    if args.freeze:
        try:
            path = freeze_live_manifest(ds, args.manifest or d["manifest_path"], main_manifest_path=args.main_manifest)
        except ManifestError as e:
            print(f"거부: {e}", file=sys.stderr)
            return 2
        print(f"{LIVE} manifest 동결 → {path}")
    return 0


def run_live_pin(args: argparse.Namespace) -> int:
    import json

    from . import ManifestError
    from .live import default_paths, pin_live_selection

    d = default_paths()
    labels = Path(args.from_labels or config.DATA_DIR / "labels" / "live.run1.jsonl")
    rows = [json.loads(l) for l in labels.read_text(encoding="utf-8").splitlines() if l.strip()]
    selection = sorted({(r["event_id"], r["url"]) for r in rows})
    try:
        path = pin_live_selection(selection, dart_db=args.live_dart_db or d["dart_db"],
                                  news_db=args.news_db or d["news_db"], manifest_path=args.manifest or d["manifest_path"])
    except ManifestError as e:
        print(f"거부: {e}", file=sys.stderr)
        return 2
    print(f"live 선별 목록 {len(selection)}건(사건 {len({e for e, _ in selection})}) 고정 → {path} (커밋할 것)")
    return 0


def run(args: argparse.Namespace) -> int:
    from . import ManifestError, build_dataset, freeze_manifest, load_news, load_split

    news_db = args.news_db or _news_db_default()
    if args.dataset_cmd == "load-news":
        n = load_news(args.xlsx, news_db)
        print(f"뉴스 {n}행 적재 → {news_db}")
        return 0
    if args.dataset_cmd == "build":
        ds = build_dataset(dart_db=args.dart_db, news_db=news_db)
        md = ds.audit().markdown()
        out = args.audit_out or (config.DATA_DIR / "audit.md")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(md)
        print(f"감사표 → {out}")
        if args.freeze:
            try:
                print(f"manifest 동결 → {freeze_manifest(ds, args.manifest)}")
            except ManifestError as e:
                print(f"거부: {e}", file=sys.stderr)
                return 2
        return 0
    if args.dataset_cmd == "check":
        try:
            sizes = {s: len(load_split(s, dart_db=args.dart_db, news_db=news_db,
                                       manifest_path=args.manifest))
                     for s in ("train", "dev", "test")}
        except ManifestError as e:
            print(f"거부: {e}", file=sys.stderr)
            return 2
        print(f"manifest 일치: {sizes}")
        return 0
    return 1
