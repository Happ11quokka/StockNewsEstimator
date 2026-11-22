"""`xcheck audit sample|page|serve|report`. 산출물은 DATA_DIR/audit/ 아래(sample.json, audit.html,
review.json, report.json)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from xcheck import config


def _out(args) -> Path:
    return Path(args.out) if args.out else config.DATA_DIR / "audit"


def _load_json(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def add_parser(sub) -> None:
    p = sub.add_parser("audit", help="judge 라벨 50건 검수(표본 → 검수 페이지 → 정확도)")
    asub = p.add_subparsers(dest="audit_command", required=True)

    def common(q):
        q.add_argument("--out", type=Path, default=None, help="검수 폴더(기본 DATA_DIR/audit)")

    s = asub.add_parser("sample", help="테스트 라벨에서 라벨별 층화 표본을 뽑고 검수 페이지를 쓴다")
    common(s)
    s.add_argument("--split", default="test", choices=["train", "dev", "test"])
    s.add_argument("--run", type=int, default=1, help="라벨 파일 실행 번호(<split>.run<n>.jsonl)")
    s.add_argument("--labels", type=Path, default=None, help="라벨 파일(기본 DATA_DIR/labels/<split>.run<n>.jsonl)")
    s.add_argument("--n", type=int, default=50)
    s.add_argument("--seed", type=int, default=None, help="기본 20240701(고정)")
    s.add_argument("--dart-db", type=Path, default=config.DART_DB, help="공시 필드를 붙일 DART DB")
    s.add_argument("--news-db", type=Path, default=None,
                   help="사건 재구성용 뉴스 DB(기본 DATA_DIR/news.sqlite). 없으면 judge 근거 공시만 붙인다")
    s.add_argument("--manifest", type=Path, default=None)
    s.add_argument("--force", action="store_true", help="이미 있는 표본을 덮어쓴다")
    s.set_defaults(func=cmd_sample)

    pg = asub.add_parser("page", help="표본(+저장된 결정)으로 검수 HTML 한 장을 다시 쓴다(파일로 열기용)")
    common(pg)
    pg.set_defaults(func=cmd_page)

    sv = asub.add_parser("serve", help="로컬 서버로 검수 페이지를 열고 결정마다 review.json 에 자동 저장")
    common(sv)
    sv.add_argument("--port", type=int, default=8765)
    sv.add_argument("--no-open", action="store_true", help="브라우저를 자동으로 열지 않음")
    sv.set_defaults(func=cmd_serve)

    r = asub.add_parser("report", help="검수 결과로 judge 정확도(전체·라벨별)와 오류 메모를 낸다")
    common(r)
    r.add_argument("--review", type=Path, default=None, help="결과 파일(기본 <out>/review.json, 내보낸 파일도 가능)")
    r.set_defaults(func=cmd_report)


def cmd_sample(args) -> int:
    from xcheck.label import LabeledArticle

    from .page import render_page
    from .sample import SEED, build_sample

    out = _out(args)
    if (out / "sample.json").exists() and not args.force:
        print(f"이미 표본이 있습니다: {out / 'sample.json'} (검수 도중 다시 뽑지 않도록 막음, 새로 뽑으려면 --force)",
              file=sys.stderr)
        return 1
    src = args.labels or config.DATA_DIR / "labels" / f"{args.split}.run{args.run}.jsonl"
    if not Path(src).exists():
        print(f"라벨 파일이 없습니다: {src} (먼저 `xcheck label --split {args.split} --send`)", file=sys.stderr)
        return 1
    with open(src, encoding="utf-8") as f:
        labels = [LabeledArticle.from_json(json.loads(line)) for line in f if line.strip()]

    dart_db = args.dart_db if args.dart_db and Path(args.dart_db).exists() else None
    events, mode = None, "근거 공시만" if dart_db else "공시 필드 없음(DART DB 없음)"
    news_db = args.news_db or config.DATA_DIR / "news.sqlite"
    if dart_db and Path(news_db).exists():
        from xcheck.dataset import MANIFEST_PATH, load_split
        events = load_split(args.split, dart_db=dart_db, news_db=news_db,
                            manifest_path=args.manifest or MANIFEST_PATH)
        mode = "judge 가 본 사건 공시 전체(기준일까지)"

    sample = build_sample(labels, n=args.n, seed=SEED if args.seed is None else args.seed,
                          events=events, dart_db=dart_db)
    sample["source"] = str(src)
    out.mkdir(parents=True, exist_ok=True)
    (out / "sample.json").write_text(json.dumps(sample, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "audit.html").write_text(render_page(sample), encoding="utf-8")
    alloc = " · ".join(f"{k} {v}/{sample['population'][k]}" for k, v in sample["allocation"].items())
    print(f"표본 {sample['n']}건 (시드 {sample['seed']}, 라벨별 표본/전체: {alloc})")
    ex = sample["excluded"]
    print(f"모집단 제외(코드가 판단불가로 고정): {ex['forced_unknown']}건 "
          f"({' · '.join(f'{k} {v}' for k, v in ex['by_kind'].items())})")
    print(f"공시 필드: {mode}")
    print(f"검수: uv run xcheck audit serve   (또는 파일로 열기: {out / 'audit.html'})")
    return 0


def _sample_or_fail(out: Path) -> dict | None:
    if not (out / "sample.json").exists():
        print(f"표본이 없습니다: {out / 'sample.json'} (먼저 `xcheck audit sample`)", file=sys.stderr)
        return None
    return _load_json(out / "sample.json")


def cmd_page(args) -> int:
    from .page import render_page
    from .server import read_review

    out = _out(args)
    sample = _sample_or_fail(out)
    if sample is None:
        return 1
    (out / "audit.html").write_text(render_page(sample, read_review(out / "review.json")), encoding="utf-8")
    print(out / "audit.html")
    return 0


def cmd_serve(args) -> int:
    import webbrowser

    from .server import make_server

    out = _out(args)
    sample = _sample_or_fail(out)
    if sample is None:
        return 1
    server = make_server(sample, out / "review.json", port=args.port)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"검수 페이지: {url}  (결정마다 {out / 'review.json'} 에 저장, 끝나면 Ctrl+C)")
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _pct(x) -> str:
    return "—" if x is None else f"{x * 100:.1f}%"


def cmd_report(args) -> int:
    from .page import sample_id
    from .report import report

    out = _out(args)
    sample = _sample_or_fail(out)
    if sample is None:
        return 1
    review_path = args.review or out / "review.json"
    if not Path(review_path).exists():
        print(f"검수 결과가 없습니다: {review_path}", file=sys.stderr)
        return 1
    review = _load_json(review_path)
    if review.get("sample_id") not in (None, sample_id(sample)):
        print("검수 결과가 지금 표본과 다른 표본의 것입니다.", file=sys.stderr)
        return 1
    r = report(sample, review)
    (out / "report.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")

    verdict = {None: "판정 보류", True: "통과", False: "미달"}[r["passed"]]
    print(f"judge 검수 {r['reviewed']}/{r['n']}건 · 정확도 {_pct(r['accuracy'])}"
          f" (모집단 라벨 비중 가중 {_pct(r['accuracy_weighted'])}) · 기준 {r['threshold']:.0%} {verdict}")
    for lb, row in r["by_label"].items():
        print(f"  {lb}: {row['correct']}/{row['n']} ({_pct(row['accuracy'])})")
    if r["error_tags"]:
        print("오류 유형: " + ", ".join(f"{k} {v}" for k, v in sorted(r["error_tags"].items(), key=lambda kv: -kv[1])))
    for e in r["errors"]:
        print(f"  - {e['id']} [{e['field']}] 「{e['span']}」 judge {e['judge']} → {e['reviewer']}"
              + (f" · {e['tag']}" if e["tag"] else "") + (f" · {e['note']}" if e["note"] else ""))
    print(f"다음: {r['next_step']}")
    print(f"저장: {out / 'report.json'}")
    return 0
