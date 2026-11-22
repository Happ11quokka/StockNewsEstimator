"""`xcheck eval` 하위 명령. 기본은 dry-run(verify 호출 수·어림 비용만, 아무것도 보내지 않음).

실제 평가는 --send 가 있을 때만 한다(기사 원문이 주장 추출 LLM 으로 나간다). --dry-run 은 --send 보다 우선한다.
테스트 분할(--split test)은 접근 관문(TestAccess: 최대 2회, runs/test_access.jsonl 에 기록)을 거치고 --purpose 가 필요하다.
dry-run 은 접근 횟수를 쓰지 않는다. 실제 실행 뒤에는 통과 기준(runs/gate.json) 판정을 기준별로 출력한다.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


SPLITS = ["dev", "train", "test", "live"]  # live = 실시간 검증(티켓 13), 테스트 관문 없음


def add_parser(sub) -> None:
    p = sub.add_parser("eval", help="분할 평가 run_eval(기본 dry-run, --send 로 실제 실행)")
    p.add_argument("--split", choices=SPLITS, required=True)
    p.add_argument("--send", action="store_true",
                   help="실제로 verify 를 돌린다(기사 원문이 API 로 나간다). 없으면 dry-run")
    p.add_argument("--dry-run", action="store_true", help="verify 호출 수·어림 비용만 본다(--send 보다 우선)")
    p.add_argument("--label-run", type=int, default=1, help="비교할 judge 라벨 실행 번호(<split>.run<n>.jsonl)")
    p.add_argument("--note", default="", help="실험 로그에 남길 메모(무엇을 바꿨나)")
    p.add_argument("--purpose", default="", help="실행 목적(테스트 분할은 필수, 예: '중간 점검', '최종')")
    p.add_argument("--dart-db", type=Path, default=None, help="기본: 분할별(split_paths, live 는 합친 2026 DB)")
    p.add_argument("--news-db", type=Path, default=None, help="기본: 분할별(DATA_DIR/news.sqlite, live 는 NAVER DB)")
    p.add_argument("--manifest", type=Path, default=None, help="기본: 분할별(splits/manifest.json, live_manifest.json)")
    p.add_argument("--labels", type=Path, default=None, help="judge 라벨 폴더(기본 DATA_DIR/labels)")
    p.add_argument("--log", type=Path, default=None, help="실험 로그(기본 runs/experiments.jsonl)")
    p.add_argument("--out", type=Path, default=None, help="주장별 상세 파일 폴더(기본 runs/eval)")
    p.add_argument("--access-log", type=Path, default=None, help="테스트 접근 기록(기본 runs/test_access.jsonl)")
    p.add_argument("--thresholds", type=Path, default=None, help="통과 기준 설정(기본 runs/gate.json)")
    p.add_argument("--workers", type=int, default=1, help="verify 동시 실행 수(지표는 같고 시간만 줄어든다)")
    p.add_argument("--metamorphic-cases", type=Path, default=None,
                   help="같은 실행에서 돌릴 변형 사례(기본 DATA_DIR/metamorphic/<split>.jsonl, 있으면). "
                        "테스트 분할은 judge 비교 기사와 같은 접근 1회 안에서 돈다")
    p.add_argument("--no-metamorphic", action="store_true", help="변형 사례를 돌리지 않는다(통과 기준 v2 는 실패)")
    p.set_defaults(func=run)

    g = sub.add_parser("gate", help="통과 기준(D11) 숫자·조정 기록·테스트 접근 횟수 보기, 기준 숫자 1회 조정")
    g.add_argument("--set", action="append", default=[], metavar="이름=값",
                   help="조정할 기준(max_dev_drop_pp, min_macro_f1, min_citation_precision). 기준선 뒤 딱 1회")
    g.add_argument("--reason", default="", help="조정·재정의 이유(필수)")
    g.add_argument("--redefine", default=None, metavar="v2",
                   help="통과 기준을 독립 지표 판(v2)으로 다시 정한다(첫 테스트 접근 전 1회, 1회 조정과 별개). "
                        "--set 은 제안 기본값(--proposal)을 덮는다")
    g.add_argument("--proposal", action="store_true",
                   help="v2 제안 기본값과 가장 최근 dev 실행의 v2 판정을 보여 준다(아무것도 쓰지 않음)")
    g.add_argument("--thresholds", type=Path, default=None, help="통과 기준 설정(기본 runs/gate.json)")
    g.add_argument("--log", type=Path, default=None, help="실험 로그(기본 runs/experiments.jsonl)")
    g.add_argument("--access-log", type=Path, default=None, help="테스트 접근 기록(기본 runs/test_access.jsonl)")
    g.set_defaults(func=run_gate)


def run(args: argparse.Namespace) -> int:
    from xcheck.dataset import split_paths

    from . import TestAccess, estimate, run_eval

    access = TestAccess(args.access_log)

    d = split_paths(args.split)
    cases, cases_path = _metamorphic_cases(args)
    kw = dict(dart_db=args.dart_db or d["dart_db"], news_db=args.news_db or d["news_db"],
              manifest_path=args.manifest or d["manifest_path"], labels_dir=args.labels, label_run=args.label_run)
    if args.dry_run or not args.send:
        est = estimate(args.split, **kw)
        labeled = "라벨 파일 없음 → 전체 기사 기준" if est["labeled_articles"] is None else \
            f"라벨 있는 기사 {est['labeled_articles']}"
        print(f"[dry-run] {args.split}: 사건 {est['events']} · 기사 {est['articles']} ({labeled}) · "
              f"verify {est['verify_calls']}회(LLM 약 {est['llm_calls_est']}회, {est['model']}) · "
              f"어림 비용 ${est['cost_usd_est']} (기사당 ${est['cost_usd_per_article_est']}) — 보내지 않음, 실제 실행은 --send")
        if cases is not None:
            from xcheck.metamorphic import estimate as mm_estimate
            mm = mm_estimate(cases)
            print(f"[dry-run] 같은 실행의 변형 사례 {mm['cases']}건({cases_path}) · verify {mm['verify_calls']}회 · "
                  f"어림 비용 ${mm['cost_usd_est']}(캐시 적중 빼지 않은 상한)")
        else:
            print(f"[dry-run] 변형 사례 없음({cases_path}) — 통과 기준 v2 의 변형 기준은 값 없음(실패)")
        if est["few_shot_leak"]:
            print(f"[경고] 실제 실행은 거부됨: {est['few_shot_leak']}")
        if args.split == "test":
            print(f"[테스트 접근] {access.used()}/{access.limit}회 사용 — dry-run 은 횟수를 쓰지 않음")
        print(json.dumps(est, ensure_ascii=False))
        return 0
    report = run_eval(args.split, note=args.note, purpose=args.purpose, log_path=args.log, out_dir=args.out,
                      guard=access if args.split == "test" else None, thresholds_path=args.thresholds,
                      workers=args.workers, metamorphic_cases=cases, **kw)
    m = report["metrics"]
    print(json.dumps(report, ensure_ascii=False, indent=1))
    print("\n".join(report_lines(report)))
    if args.split == "test":
        print(f"[테스트 접근] {access.used()}/{access.limit}회 사용, 기록: {access.path} (커밋할 것)")
    return 0


def _metamorphic_cases(args) -> tuple[list[dict] | None, Path | None]:
    if args.no_metamorphic:
        return None, None
    from xcheck.metamorphic import default_cases_path, load_cases

    path = Path(args.metamorphic_cases or default_cases_path(args.split))
    return (load_cases(path) if path.exists() else None), path


def _ci(x: dict) -> str:
    v, ci = x.get("value"), x.get("ci95")
    if v is None:
        return "-"
    s = f"{v:.3f}" if isinstance(v, float) else str(v)
    return s + (f" [95% CI {ci[0]:.3f}–{ci[1]:.3f}]" if ci else "")


def report_lines(report: dict) -> list[str]:
    """층별 머리 지표(정답 출처·독립 여부와 함께)."""
    m = report["metrics"]
    h, lay = m["headline"], m["layers"]
    g, c, j, mm = lay["gold_numeric"], lay["citations"], lay["judge_reference"], lay["metamorphic"]
    out = [f"[{report['split']}] 기사 {m['articles']} · 기사당 ${m['cost']['per_article_usd_nominal']:.4f}"
           f"(이번 지출 ${m['cost']['cost_usd_spent']:.4f}) · 지연 평균 {m['latency_s']['mean']:.1f}s",
           "독립 정답 층",
           f"  숫자 정답 macro-F1(정답 판단불가 제외, 주장 {g['decided']['claims']}) {_ci(h['gold_macro_f1'])}",
           f"  숫자 정답 macro-F1(판단불가 포함, 주장 {g['all']['claims']}) {_ci(h['gold_macro_f1_with_unknown'])}",
           f"  숫자 정답 추출 재현율 {_ci(h['gold_extraction_recall'])}"]
    if "metamorphic_pass_rate" in h:
        spent = (mm.get("cost") or {}).get("cost_usd_spent")
        out.append(f"  변형 통과율(사례 {mm['cases']}) {_ci(h['metamorphic_pass_rate'])}"
                   + (f" · 변형 지출 ${spent:.4f}" if spent is not None else ""))
        for t, s in mm["by_type"].items():
            out.append(f"    {t:<20} {s['passed']}/{s['n']} {_ci({'value': s['pass_rate'], 'ci95': s['ci95']})}")
    else:
        out.append(f"  변형 통과율 - ({mm.get('skipped', '사례 없음')})")
    out += [f"  인용 유효성(기계 검사, 근거 {c['total']}) {_ci(h['citation_validity'])} · as-of 위반 {c['as_of_violations']}",
            f"참고(같은 계열 참고치, 독립 아님 · judge 라벨 가이드 {j['label_guide']}, 지금 {j['current_guide']})",
            f"  judge 대비 macro-F1(주장 {j['claims']}) {_ci(h['judge_macro_f1_reference'])}"]
    from .gate import format_lines
    return out + format_lines(report["gate"])


def run_gate(args: argparse.Namespace) -> int:
    from . import TestAccess, gate

    changes = {}
    for item in args.set:
        name, sep, value = item.partition("=")
        if not sep:
            raise SystemExit(f"--set 은 이름=값 형식: {item}")
        changes[name.strip()] = float(value)
    where = args.thresholds or gate.default_thresholds_path()
    if args.proposal:
        cfg, judged = gate.proposal(args.log)
        print("통과 기준 v2 제안 기본값(아직 적용 안 함 — 확정은 `xcheck gate --redefine v2 --reason ...`):")
        for k, v in cfg["thresholds"].items():
            print(f"  {k} = {v}")
        if judged is None:
            print("층 지표가 있는 dev 실행이 없어 판정 예시 없음")
        else:
            print(f"가장 최근 dev 실행 {judged['dev_run_id']} 을 제안값으로 판정:")
            print("\n".join(gate.format_lines(judged)))
        return 0
    if args.redefine:
        cfg = gate.redefine(args.redefine, changes, args.reason, thresholds_path=args.thresholds, log_path=args.log,
                            access_log=args.access_log)
        print(f"통과 기준 재정의 완료(v2, 1회, 이후 재정의 불가 · 1회 조정은 남음): {where} 를 커밋할 것")
    elif changes:
        cfg = gate.adjust(changes, args.reason, thresholds_path=args.thresholds, log_path=args.log,
                          access_log=args.access_log)
        print(f"기준 숫자 조정 완료(1회, 이후 조정 불가): {where} 를 커밋할 것")
    else:
        cfg = gate.load(args.thresholds)
    print(f"통과 기준({'v2 독립 지표' if cfg['version'] == 2 else 'D11'}):")
    for k, v in cfg["thresholds"].items():
        print(f"  {k} = {v}")
    for r in cfg.get("redefinitions", []):
        print(f"재정의 {r['ts']} (기준선 {r['baseline_run_id']}): v{r['before']['version']} → v{r['after']['version']}"
              f" — 이유: {r['reason']}")
    if not cfg.get("redefinitions"):
        print("재정의 기록 없음(새 지표 dev 기준선 뒤, 테스트 접근 전 1회 가능 · 제안은 --proposal)")
    for a in cfg.get("adjustments", []):
        print(f"조정 {a['ts']} (기준선 {a['baseline_run_id']}): {a['before']} → {a['after']} — 이유: {a['reason']}")
    if not cfg.get("adjustments"):
        print("조정 기록 없음(기준선 dev 측정 뒤, 테스트 접근 전 1회 가능)")
    access = TestAccess(args.access_log)
    print(f"테스트 접근 {access.used()}/{access.limit}회 사용")
    return 0
