import json
import os
import subprocess
import sys

SDK = r"E:\WorkBuddyGobal\WorkBuddyAI\resources\app.asar.unpacked\resources\plugins\workbuddy-builtin\skills\tencent-local-office-edit"
PY = r"C:\Users\Lenovo\.workbuddy-ai\binaries\python\versions\3.13.12\python.exe"
OUT = r"C:\Users\Lenovo\WorkBuddy AI\2026-10-14-12-53-20\aurora-landing\docs"

DOCS = [
    ("agent配置数据模型.docx", r"C:\Users\Lenovo\Desktop\Verbot\doc\电子规划\p0"),
    ("API接口文档.docx", r"C:\Users\Lenovo\Desktop\Verbot\doc\电子规划\p0"),
    ("技术选型表.docx", r"C:\Users\Lenovo\Desktop\Verbot\doc\电子规划\p0"),
    ("通信协议设计.docx", r"C:\Users\Lenovo\Desktop\Verbot\doc\电子规划\p0"),
    ("系统架构设计.docx", r"C:\Users\Lenovo\Desktop\Verbot\doc\电子规划\p0"),
    ("需求文档.docx", r"C:\Users\Lenovo\Desktop\Verbot\doc\电子规划\p0"),
    ("项目先导文档.docx", r"C:\Users\Lenovo\Desktop\Verbot\doc"),
]

os.makedirs(OUT, exist_ok=True)
report = []
for name, base in DOCS:
    fp = os.path.join(base, name)
    fpu = fp.replace("\\", "/")
    print("opening", name, flush=True)
    subprocess.run([PY, os.path.join(SDK, "edsdk.py"), "call", "open_file",
                    "--json", json.dumps({"file_path": fpu, "wait": True, "open_with_existing": True})],
                   capture_output=True, encoding="utf-8", timeout=300, cwd=SDK)
    print("reading", name, flush=True)
    args = [PY, os.path.join(SDK, "edsdk.py"), "call",
            "doc_resolve_document_structure",
            "--json", json.dumps({"file_path": fpu,
                                  "mode": "full",
                                  "text_preview_length": 400,
                                  "limit": 0}, ensure_ascii=False)]
    try:
        raw = subprocess.run(args, capture_output=True, encoding="utf-8",
                             timeout=180, cwd=SDK).stdout
    except Exception as e:
        raw = ""
        print("  fail:", e)
    out = os.path.join(OUT, name + ".json")
    with open(out, "w", encoding="utf-8") as f:
        f.write(raw)
    n = c = 0
    try:
        d = json.loads(raw)
        nodes = d.get("nodes") or d.get("items") or []
        n = len(nodes)
        c = sum(len(x.get("text_preview") or "") for x in nodes)
    except Exception as e:
        print("  parse fail:", e)
    report.append("%s nodes=%d chars=%d" % (name, n, c))

with open(os.path.join(OUT, "_report.txt"), "w", encoding="utf-8") as f:
    f.write("\n".join(report))
print("\n".join(report))
