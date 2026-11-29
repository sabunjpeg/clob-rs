"""Dispatch each completed repeat trial to the corresponding independent protocol verifier."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def revision(path):
    return subprocess.check_output(["git","-C",path.parent,"rev-parse","HEAD"],text=True).strip()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("raw","inputs","out","b_script","b_checker","c_python","c_script","c_checker"):
        p.add_argument(name,type=Path)
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=False)
    plan=json.loads((a.raw/"plan.json").read_bytes())
    if plan["panel"]!="repeat" or len(plan["trials"])!=8:raise ValueError("repeat plan expected")
    report={"source":revision(Path(__file__).resolve()),"b_script_sha256":digest(a.b_script),"b_source":revision(a.b_script),
            "b_checker_sha256":digest(a.b_checker),"c_script_sha256":digest(a.c_script),"c_source":revision(a.c_script),
            "c_checker_sha256":digest(a.c_checker),"requested":8,"verified":[],"censored":[],"audit_failures":[],"status":"started"}
    try:
        for t in plan["trials"]:
            key=t["key"];raw=a.raw/key;inputs=a.inputs/t["input"]
            run=json.loads((raw/"run.json").read_bytes())
            if run["status"]!="complete":
                report["censored"].append({"key":key,"status":run["status"],"reason":run.get("error")})
                continue
            if t["arm"]=="B":cmd=[sys.executable,"-B",a.b_script,raw,inputs,a.b_checker]
            else:cmd=[a.c_python,"-B",a.c_script,raw/"certificates",inputs,a.c_checker]
            proc=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            if proc.returncode:
                (a.out/(key+".stderr")).write_bytes(proc.stderr)
                report["audit_failures"].append({"key":key,"exit":proc.returncode})
                continue
            json.loads(proc.stdout)
            (a.out/(key+".json")).write_bytes(proc.stdout)
            report["verified"].append(key)
        if report["audit_failures"]:
            report["status"]="failed"
            raise ValueError(report["audit_failures"])
        report["status"]="complete"
    finally:
        (a.out/"manifest.json").write_text(json.dumps(report,indent=2)+"\n")
if __name__=="__main__":
    main()
