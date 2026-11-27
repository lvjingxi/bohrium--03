#!/usr/bin/env python3
"""Synthetic end-to-end smoke test.

This is an interface test, not a formal case and not a translation benchmark.
It creates a tiny made-up source, a made-up case.json, and a deterministic
made-up target so the plumbing (contract parsing, chunking, checks, result
assembly) can be exercised without any external material.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common

SOURCE = """A Synthetic Study of Attention Gates

Abstract
We study a synthetic attention gate with 12 units and a threshold of 0.5 (Smith et al., 2020) [3]. The gate does not increase error by more than 2% under the tested conditions.

2 Method
We measured 48 samples at 25 °C using Eq. (1). The result suggests that the gate may reduce error, but this was not tested on clinical data.
"""

TARGET = {
    "A Synthetic Study of Attention Gates": "合成注意力门研究",
    "Abstract": "摘要",
    "We study a synthetic attention gate with 12 units and a threshold of 0.5 (Smith et al., 2020) [3]. The gate does not increase error by more than 2% under the tested conditions.":
        "我们研究了一个具有 12 个单元、阈值为 0.5 的合成注意力门（Smith et al., 2020）[3]。在测试条件下，该门不会使误差增加超过 2%。",
    "2 Method": "2 方法",
    "We measured 48 samples at 25 °C using Eq. (1). The result suggests that the gate may reduce error, but this was not tested on clinical data.":
        "我们在 25 °C 下使用 Eq. (1) 测量了 48 个样本。结果提示该门可能降低误差，但尚未在临床数据上测试。",
}


def run(cmd, cwd=None):
    print("+ " + " ".join(str(c) for c in cmd))
    proc = subprocess.run([str(c) for c in cmd], cwd=cwd, text=True, capture_output=True)
    if proc.stdout.strip():
        print(proc.stdout.rstrip())
    if proc.stderr.strip():
        print(proc.stderr.rstrip(), file=sys.stderr)
    return proc


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work/selftest")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    work = Path(args.work).resolve()
    out = Path(args.out).resolve() if args.out else work / "out"
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    common.write_text(work / "source.txt", SOURCE)
    case = {
        "case_id": "selftest-001",
        "task": "Translate the synthetic paper into Chinese with a locked glossary and page-anchored evidence. This is a synthetic interface test.",
        "materials": ["source.txt"],
        "output_contract": {
            "case_id": "string",
            "status": "string",
            "translation": "array",
            "glossary": "array",
            "evidence": "array",
            "uncertainty": "array",
            "verification": "object",
            "bilingual_markdown": {"type": "file", "path": "bilingual.md", "description": "bilingual markdown"},
        },
    }
    common.write_json(work / "case.json", case)
    common.write_text(work / "task.md", case["task"])
    common.write_text(
        work / "glossary.csv",
        "source,target,aliases,category,locked,notes\n"
        "attention gate,注意力门,,term,true,core object\n"
        "error,误差,,metric,true,error rate\n"
        "sample,样本,,term,true,measured unit\n",
    )

    py = sys.executable
    if run([py, HERE / "inspect_case.py", "--case", work / "case.json", "--task", work / "task.md", "--work", work]).returncode != 0:
        raise SystemExit("inspect_case failed")
    if run([py, HERE / "extract.py", "--input", work / "source.txt", "--work", work, "--source-id", "S1"]).returncode != 0:
        raise SystemExit("extract failed")
    if run([py, HERE / "prepare.py", "--paragraphs", work / "paragraphs.jsonl", "--glossary", work / "glossary.csv", "--work", work, "--brief", work / "case_brief.json"]).returncode != 0:
        raise SystemExit("prepare failed")

    paragraphs = common.read_jsonl(work / "paragraphs.jsonl")
    trans_dir = work / "translations"
    trans_dir.mkdir(exist_ok=True)
    rows = []
    for p in paragraphs:
        src = p.get("text", "").strip()
        target = TARGET.get(src)
        if target is None:
            target = "示例译文：" + src
        rows.append({
            "pid": p["pid"],
            "target": target,
            "notes": "synthetic deterministic target",
            "terms": [t for t in ("注意力门", "误差", "样本") if t in target],
            "uncertainty": [],
        })
    common.write_jsonl(trans_dir / "chunk-001.jsonl", rows)
    chunk = {"chunk_id": "chunk-001", "pids": [p["pid"] for p in paragraphs], "paragraphs": paragraphs}
    common.write_json(work / "chunks" / "chunk-001.json", chunk)

    if run([py, HERE / "check_chunk.py", "--chunk", work / "chunks" / "chunk-001.json",
            "--translation", trans_dir / "chunk-001.jsonl", "--paragraphs", work / "paragraphs.jsonl",
            "--glossary", work / "glossary.csv", "--out", work / "chunk-001.check.json"]).returncode not in (0, 2):
        raise SystemExit("check_chunk crashed")
    verify = run([py, HERE / "verify.py", "--paragraphs", work / "paragraphs.jsonl", "--translations", trans_dir,
                  "--glossary", work / "glossary.csv", "--work", work, "--out", work / "verification.json"])
    if verify.returncode not in (0, 2):
        raise SystemExit("verify crashed")
    if run([py, HERE / "finalize.py", "--case", work / "case.json", "--brief", work / "case_brief.json",
            "--paragraphs", work / "paragraphs.jsonl", "--translations", trans_dir,
            "--glossary", work / "glossary.csv", "--verification", work / "verification.json",
            "--out", out]).returncode not in (0, 2):
        raise SystemExit("finalize crashed")

    result = common.read_json(out / "result.json")
    required = ["case_id", "status", "translation", "glossary", "evidence", "uncertainty", "verification"]
    missing = [k for k in required if k not in result]
    print("\nRESULT CHECK")
    print(f"  case_id: {result.get('case_id')}")
    print(f"  status:  {result.get('status')}")
    print(f"  contract fields: {required}")
    print(f"  missing: {missing}")
    print(f"  result: {out / 'result.json'}")
    print("\nSYNTHETIC SELFTEST — NOT A FORMAL CASE, NOT A BENCHMARK, NOT A CLAIM OF TRANSLATION QUALITY.")
    if missing or result.get("case_id") != "selftest-001":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
