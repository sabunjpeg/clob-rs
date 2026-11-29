"""Bundle all public observations and deduplicate matched inputs across the planned study."""
import argparse
import json
from pathlib import Path
import shutil

from archive import pack


def study(out, data, repeat, inputs, repeat_inputs, diagnostics, fixture):
    out.mkdir(parents=True, exist_ok=False)
    inventory = []
    def save(group, path, is_input=False):
        dest = out / group / (path.name+".tar.zst")
        record = pack(path, dest, inputs=is_input)
        inventory.append(dict(group=group, **record))
    fixtures = {}
    for panel, root, prepared in (("calibration", data/"calibration", inputs),
                                  ("primary", data/"primary", inputs), ("repeat", repeat, repeat_inputs)):
        (out/panel).mkdir()
        plan_file = root/"plan.json"
        plan = json.loads(plan_file.read_bytes())
        if plan["panel"] != panel:
            raise ValueError(f"Incorrect plan for {panel}")
        shutil.copyfile(plan_file, out/panel/"plan.json")
        for t in plan["trials"]:
            source = prepared/t["input"]
            config = json.loads((source/"config.json").read_bytes())
            raw = json.loads((root/t["key"]/"run.json").read_bytes())
            if raw["input"] != config or t["seed"] != config["seed"] or t["heights"] != config["heights"]:
                raise ValueError("Run and prepared input disagree")
            if t["input"] in fixtures and fixtures[t["input"]] != config:
                raise ValueError("Fixture name collision")
            if t["input"] not in fixtures:
                fixtures[t["input"]] = config
                save("inputs", source, True)
            save(panel, root/t["key"])
    for key in ("leader-B","leader-C","bandwidth-B","bandwidth-C"):
        run = diagnostics/key
        if json.loads((run/"diagnostic.json").read_bytes())["input"] != json.loads((fixture/"config.json").read_bytes()):
            raise ValueError("Diagnostic fixture differs")
        save("diagnostics", run)
    save("inputs", fixture, True)
    (out/"inventory.json").write_text(json.dumps(inventory, indent=2)+"\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("out", "data", "repeat", "inputs", "repeat_inputs", "diagnostics", "fixture"):
        p.add_argument(name, type=Path)
    study(**vars(p.parse_args()))
