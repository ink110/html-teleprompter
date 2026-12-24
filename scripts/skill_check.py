#!/usr/bin/env python3
"""Check local requirements without starting a server or a tunnel."""
import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parent
TASKS = {"notes": "讲稿提取", "wifi": "局域网提词", "public": "公网隧道", "tailscale": "Tailscale"}

def check(task=None):
    ready, missing = [], {}
    for mode in TASKS:
        if task and mode != task:
            continue
        needs = []
        if sys.version_info < (3, 9):
            needs.append("Python 3.9+")
        if not (ROOT / "export_notes_md.py").is_file():
            needs.append("export_notes_md.py")
        if mode != "notes" and not (ROOT / "teleprompter_sync.py").is_file():
            needs.append("teleprompter_sync.py")
        if mode == "public" and not (shutil.which("cloudflared") or shutil.which("ssh")):
            needs.append("cloudflared 或 ssh")
        if mode == "tailscale" and not shutil.which("tailscale"):
            needs.append("tailscale CLI")
        if needs:
            missing[mode] = needs
        else:
            ready.append(mode)
    return {"ready": ready, "missing": missing,
            "verify": "另验网络与设备连通性。启用公网前需用户同意。"}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", choices=sorted(TASKS))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = check(args.task)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("本机条件已具备", "、".join(TASKS[k] for k in report["ready"]) or "无")
        for key, needs in report["missing"].items():
            print(TASKS[key], "缺少", "、".join(needs))
        print(report["verify"])
    return int(not report["ready"])

if __name__ == "__main__":
    sys.exit(main())
