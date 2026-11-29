"""Audit duplicate payload provenance, then summarize paired seed contrasts."""
import argparse
import gzip
import hashlib
import itertools
import json
from pathlib import Path
from statistics import median


def compact(value):
    return json.dumps(value,sort_keys=True,separators=(",",":")).encode()


def check(test, label):
    if not test:
        raise ValueError(label)


def summary(values):
    return {"median":median(values),"min":min(values),"max":max(values)}


def read(directory):
    manifest = json.loads((directory/"manifest.json").read_bytes())
    check(manifest["status"]=="complete" and manifest["source_status"]=="", "incomplete or dirty run")
    records = {}
    for line in (directory/"observations.jsonl").read_bytes().splitlines():
        row = json.loads(line)
        key = row["seed"],row["size"]
        check(key not in records,"duplicate seed and size")
        refs = []
        for fork in row["nodes"]:
            archive = (directory/f"{key[0]}-{key[1]}-{fork['fork']}.json.gz").read_bytes()
            check(hashlib.sha256(archive).hexdigest()==fork["archive_sha256"],"corrupt payload archive")
            bundle = json.loads(gzip.decompress(archive))
            check(len(bundle["siblings"])==len(fork["rows"])==2,"missing sibling")
            for envelope,cell in zip(bundle["siblings"],fork["rows"],strict=True):
                payload = envelope["executionPayload"]
                check(payload["blockHash"]==cell["payload_hash"] and
                      hashlib.sha256(compact(payload["transactions"])).hexdigest()==row["measured_signed_sha256"],
                      "signed workload differs")
                bal_bytes = bytes.fromhex(payload.get("blockAccessList","0x")[2:])
                check(len(bal_bytes)==cell["bal"]["bytes"],"BAL byte count")
                refs.append(tuple(payload["transactions"]))
            check(fork["rows"][0]["payload_hash"]!=fork["rows"][1]["payload_hash"],"duplicate header")
        check(all(r==refs[0] for r in refs),"unequal signed input")
        records[key] = row
    check(set(records)==set(itertools.product((41,43,47,53,59,61),(32,128))),"incomplete matrix")
    return manifest,records


def values(row,cache):
    forks = {f["fork"]:next(r for r in f["rows"] if r["cache"]==cache) for f in row["nodes"]}
    a,o = forks["amsterdam"],forks["osaka"]
    on,off = (next(v for v in row["core"][arm] if v["cache"]==cache) for arm in ("on","off"))
    default,serial,osaka = a["receivers"]["default"],a["receivers"]["serial"],o["receivers"]["serial"]
    check(serial["verified"]==default["verified"],"same-fork receiving discrepancy")
    check(on["gas_sum"]==off["gas_sum"] and on["receipts_sha256"]==off["receipts_sha256"],"core discrepancy")
    out = {"bal_bytes":a["bal"]["bytes"],"bal_accounts":a["bal"]["accounts"],
        "bal_storage_writesets":a["bal"]["storage_changesets"],"bal_storage_reads":a["bal"]["storage_reads"],
        "payload_growth_bytes":a["payload_json_bytes"]-o["payload_json_bytes"],
        "core_total_ratio":on["elapsed_ns"]/off["elapsed_ns"],"core_execution_ratio":on["execution_ns"]/off["execution_ns"],
        "core_cpu_ratio":on["cpu_ns"]/off["cpu_ns"],"core_canonical_ms":on["canonical_ns"]/1e6,
        "core_rlp_hash_ms":on["rlp_hash_ns"]/1e6,"core_bal_bytes":on["bal_bytes"],
        "core_off_ms":off["elapsed_ns"]/1e6,"core_on_ms":on["elapsed_ns"]/1e6,
        "builder_fork_ratio":a["builder"]["wall_ns"]/o["builder"]["wall_ns"],
        "receiver_switch_ratio":default["validation"]["wall_ns"]/serial["validation"]["wall_ns"],
        "total_switch_ratio":default["builder_plus_receiver_ns"]/serial["builder_plus_receiver_ns"],
        "total_default_fork_ratio":default["builder_plus_receiver_ns"]/osaka["builder_plus_receiver_ns"],
        "total_serial_fork_ratio":serial["builder_plus_receiver_ns"]/osaka["builder_plus_receiver_ns"]}
    for name, fork, recv in (("osaka",o,osaka),("ams_default",a,default),("ams_serial",a,serial)):
        out.update({name+"_builder_ms":fork["builder"]["wall_ns"]/1e6,
            name+"_builder_cpu_ms":fork["builder"]["node_cpu_ns"]/1e6,
            name+"_builder_peak_mib":fork["builder"]["after_kib"]["VmHWM"]/1024,
            name+"_receiver_ms":recv["validation"]["wall_ns"]/1e6,
            name+"_receiver_cpu_ms":recv["validation"]["node_cpu_ns"]/1e6,
            name+"_receiver_peak_mib":recv["validation"]["after_kib"]["VmHWM"]/1024,
            name+"_execution_ms":recv["validation"]["reth_metric_deltas"]["reth_sync_execution_execution_histogram_sum"]*1e3,
            name+"_postvalidation_ms":recv["validation"]["reth_metric_deltas"]
                ["reth_sync_block_validation_post_execution_validation_duration_sum"]*1e3,
            name+"_sum_ms":recv["builder_plus_receiver_ns"]/1e6,
            name+"_sum_cpu_ms":recv["builder_plus_receiver_cpu_ns"]/1e6,
            name+"_gas_used":recv["verified"]["gas_used"]})
    return out


def plot(rows,path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(2,2,figsize=(10,6.4),layout="constrained")
    series = [("core_total_ratio","Amsterdam generation on / off","Paired duration ratio"),
            ("receiver_switch_ratio","Amsterdam default / serial receiver","Paired duration ratio"),
            ("total_default_fork_ratio","Amsterdam default / Osaka serial","Paired builder + receiver ratio"),
            ("bal_bytes","Amsterdam BAL on the wire","Binary RLP size (KiB)")]
    groups = [(size,cache) for size in (32,128) for cache in ("first","repeat")]
    for ax,(field,title,label) in zip(axes.flat,series,strict=True):
        for idx,(run,color,marker) in enumerate((("original","#006a65","o"),("independent","#9a4900","s"))):
            for x,(size,cache) in enumerate(groups):
                v=rows[run][f"{size}/{cache}"][field]
                factor=1024 if field=="bal_bytes" else 1
                offset=(-.10,.10)[idx]
                ax.plot([x+offset]*2,[v["min"]/factor,v["max"]/factor],color=color,alpha=.55,
                        linewidth=2,solid_capstyle="round")
                ax.plot(x+offset,v["median"]/factor,marker,color=color,markersize=6,label=run if x==0 else None)
        if field!="bal_bytes":
            ax.axhline(1,color="#515151",linewidth=1,linestyle="--")
        ax.set_xticks(range(4),[f"{s}\n{c}" for s,c in groups])
        ax.set_title(title,loc="left",fontsize=12,fontweight="bold")
        ax.set_ylabel(label,fontsize=9)
        ax.spines[["top","right"]].set_visible(False)
        ax.grid(axis="y",alpha=.16)
        ax.margins(x=.12)
    axes[0,0].legend(frameon=False,fontsize=8)
    fig.suptitle("Reth 2.11.0 on four-book exchange workloads",fontsize=15,fontweight="bold")
    fig.savefig(path,dpi=180)
    plt.close(fig)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("original",type=Path)
    parser.add_argument("independent",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    data={}
    originals=None
    for run,directory in (("original",args.original),("independent",args.independent)):
        manifest,records=read(directory)
        if originals is None:
            originals,ref_manifest=records,manifest
        else:
            check(manifest["matrix"]!=ref_manifest["matrix"] and manifest["order"]!=ref_manifest["order"],"same order")
            check(manifest["commit"]==ref_manifest["commit"] and manifest["binary_sha256"]==ref_manifest["binary_sha256"],
                  "implementation mismatch across runs")
            for key,row in records.items():
                ref=originals[key]
                for field in ("setup_signed_sha256","measured_signed_sha256","trace_sha256","native_counts",
                              "native_state_sha256","native_receipts_sha256"):
                    check(row[field]==ref[field],"replication semantic mismatch")
                for fork in row["nodes"]:
                    other=next(f for f in ref["nodes"] if f["fork"]==fork["fork"])
                    check(fork["archive_sha256"]==other["archive_sha256"],"payloads differ across runs")
        data[run]={}
        for size,cache in itertools.product((32,128),("first","repeat")):
            samples=[values(r,cache) for (seed,n),r in sorted(records.items()) if n==size]
            data[run][f"{size}/{cache}"]={k:summary([s[k] for s in samples]) for k in samples[0]}
    args.output.mkdir(exist_ok=True,parents=True)
    (args.output/"summary.json").write_text(json.dumps(data,indent=2,sort_keys=True)+"\n")
    plot(data,args.output/"bal-comparison.png")


if __name__=="__main__":
    main()
