"""분할 manifest: 사건 ID 목록 + SHA-256 을 동결하고, 바뀌면 실행을 거부한다.

세 가지를 확인한다.
1. 파일 자체가 손으로 고쳐졌는가 (manifest_sha256)
2. 분할별 사건 ID 목록 해시 (splits.<name>.sha256)
3. 지금 원본으로 다시 만든 분할이 동결 당시와 같은가 (사건 ID + 사건 내용 해시)
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

SPLITS = ("train", "dev", "test")


class ManifestError(RuntimeError):
    """manifest 가 바뀌었거나 다시 만든 분할이 동결본과 다르다."""


def _sha(obj) -> str:
    blob = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _event_fingerprint(ev) -> list:
    return [ev.event_id, sorted(d.rcept_no for d in ev.disclosures),
            sorted(f"{a.url}|{a.stock_code}" for a in ev.articles)]


def build_manifest(ds, rules: dict, splits: tuple[str, ...] = SPLITS) -> dict:
    body = {"version": 1, "rules": rules, "splits": {}}
    for name in splits:
        evs = sorted(ds.split(name), key=lambda e: e.event_id)
        ids = [e.event_id for e in evs]
        body["splits"][name] = {
            "n_events": len(ids),
            "n_articles": sum(len(e.articles) for e in evs),
            "sha256": _sha(ids),
            "content_sha256": _sha([_event_fingerprint(e) for e in evs]),
            "events": ids,
        }
    body["manifest_sha256"] = _sha({k: v for k, v in body.items() if k != "manifest_sha256"})
    return body


def write_frozen(manifest: dict, path: Path) -> Path:
    path = Path(path)
    text = json.dumps(manifest, ensure_ascii=False, indent=1) + "\n"
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if old.get("manifest_sha256") != manifest["manifest_sha256"]:
            raise ManifestError(
                f"{path} 는 이미 동결돼 있고 지금 분할과 다르다. 분할을 바꾸려면 사용자 결정 후 파일을 직접 지워라.")
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def read_verified(path: Path, splits: tuple[str, ...] = SPLITS) -> dict:
    path = Path(path)
    if not path.exists():
        raise ManifestError(f"동결된 manifest 가 없다: {path}")
    m = json.loads(path.read_text(encoding="utf-8"))
    if m.get("manifest_sha256") != _sha({k: v for k, v in m.items() if k != "manifest_sha256"}):
        raise ManifestError(f"{path} 가 동결 후 수정됐다 (manifest_sha256 불일치)")
    if set(m["splits"]) != set(splits):
        raise ManifestError(f"{path} 의 분할 {sorted(m['splits'])} 이 기대한 {sorted(splits)} 와 다르다")
    for name in splits:
        s = m["splits"][name]
        if s["sha256"] != _sha(s["events"]):
            raise ManifestError(f"{path} 의 {name} 사건 목록이 해시와 다르다")
    return m


def check_against(m: dict, fresh: dict, path: Path, splits: tuple[str, ...] = SPLITS) -> None:
    if m["rules"] != fresh["rules"]:
        raise ManifestError(f"사건·분할 규칙이 동결 당시와 다르다: {path}")
    for name in splits:
        a, b = m["splits"][name], fresh["splits"][name]
        if a["sha256"] != b["sha256"]:
            raise ManifestError(f"다시 만든 {name} 분할의 사건 ID 가 동결본과 다르다: {path}")
        if a["content_sha256"] != b["content_sha256"]:
            raise ManifestError(f"다시 만든 {name} 분할의 사건 내용(공시·기사)이 동결본과 다르다: {path}")
