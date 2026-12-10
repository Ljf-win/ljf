#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""初始化并核验每个案例的 result.json，保留原 output_contract 字段。

启动：python3 case_contract.py init --case /input/case.json --out-dir /app/output
交付：python3 case_contract.py finalize --case /input/case.json --out-dir /app/output
只读核验：python3 case_contract.py validate --case /input/case.json --out-dir /app/output

init 可先建立诚实的 partial 交付；finalize 只补缺失字段/计算真实文件哈希，不覆盖
模型已写的科学结论。退出码：0=result.json 合法且诚实（可为注明限制的 partial）；
1=case_id、必需字段或交付状态矛盾；2=输入/JSON 错误。complete=false 不阻碍 partial 保存。
"""
import argparse
import copy
import datetime
import hashlib
import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
from svgdiagram import sha256_file

CONTRACT_META = {"title", "description", "type", "required", "required_fields",
                 "required_artifacts", "properties", "items", "$schema", "additionalProperties"}
STATUS_VALUES = {"success", "partial", "failed"}


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, value):
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(temp, path)


def find_case_id(case):
    for key in ("case_id", "id"):
        if case.get(key) is not None:
            return case[key]
    for parent in ("case", "input"):
        if isinstance(case.get(parent), dict):
            for key in ("case_id", "id"):
                if case[parent].get(key) is not None:
                    return case[parent][key]
    return None


def spec_default(spec):
    if isinstance(spec, dict):
        if "default" in spec:
            return copy.deepcopy(spec["default"])
        if isinstance(spec.get("properties"), dict):
            return {key: spec_default(value) for key, value in spec["properties"].items()}
        if spec.get("type") == "object":
            return {}
        if spec.get("type") == "array":
            return []
    return None


def contract_details(case):
    contract = case.get("output_contract")
    if not isinstance(contract, dict):
        return {}, [], []
    fields = {}
    for key in contract.get("required_fields", []) or []:
        if isinstance(key, str):
            fields[key] = None
    for key in contract.get("required", []) or []:
        if isinstance(key, str):
            fields[key] = None
    if isinstance(contract.get("fields"), dict):
        for key, spec in contract["fields"].items():
            fields[key] = spec_default(spec)
    if isinstance(contract.get("fields"), list):
        for key in contract["fields"]:
            if isinstance(key, str):
                fields[key] = None
    if isinstance(contract.get("properties"), dict):
        for key, spec in contract["properties"].items():
            fields[key] = spec_default(spec)
    for key, spec in contract.items():
        if key not in CONTRACT_META and key != "fields":
            fields.setdefault(key, spec_default(spec))
    required = set(fields)
    required.update(x for x in contract.get("required_fields", []) or [] if isinstance(x, str))
    required.update(x for x in contract.get("required", []) or [] if isinstance(x, str))
    artifacts = []
    raw_artifacts = contract.get("required_artifacts", []) or []
    if isinstance(raw_artifacts, dict):
        raw_artifacts = list(raw_artifacts)
    for item in raw_artifacts:
        if isinstance(item, str):
            artifacts.append(item)
        elif isinstance(item, dict):
            value = item.get("path") or item.get("name") or item.get("file")
            if value:
                artifacts.append(value)
    return fields, sorted(required), artifacts


def merge_missing(target, defaults):
    for key, value in defaults.items():
        if key not in target:
            target[key] = copy.deepcopy(value)
        elif isinstance(target[key], dict) and isinstance(value, dict):
            merge_missing(target[key], value)
    return target


def initial_result(case):
    contract = case.get("output_contract") if isinstance(case.get("output_contract"), dict) else {}
    result = {
        "case_id": find_case_id(case),
        "status": "partial",
        "task_summary": None,
        "diagram_kind": None,
        "artifacts": [],
        "sources": [],
        "verification": {"state": "in_progress"},
        "uncertainty": [],
        "change_record": [],
        "limits": "案例尚未完成；此 partial 文件由 case_contract.py 提前保存。",
        "reproduce": None,
    }
    fields, _, _ = contract_details(case)
    merge_missing(result, fields)
    result["verification"]["output_contract_sha256"] = hashlib.sha256(
        json.dumps(contract, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    return result


def artifact_path(out_dir, path):
    if not isinstance(path, str) or not path:
        return None
    full = path if os.path.isabs(path) else os.path.join(out_dir, path)
    full = os.path.abspath(full)
    root = os.path.abspath(out_dir)
    if os.path.commonpath([root, full]) != root:
        return None
    return full


def audit(case, result, out_dir):
    errors, warnings = [], []
    expected_id = find_case_id(case)
    if expected_id is None:
        errors.append("case.json 未找到 case_id/id")
    if result.get("case_id") != expected_id:
        errors.append("result.case_id 与 case.json 不一致")
    fields, required, required_artifacts = contract_details(case)
    for key in sorted(required):
        if key not in result:
            errors.append("result.json 缺 output_contract 字段：" + key)
    status = result.get("status")
    if status not in STATUS_VALUES:
        errors.append("status 必须为 success/partial/failed")
    artifacts = result.get("artifacts")
    if not isinstance(artifacts, list):
        errors.append("artifacts 必须为数组")
        artifacts = []
    present = set()
    for index, item in enumerate(artifacts):
        if not isinstance(item, dict) or not item.get("path"):
            errors.append("artifacts[%d] 缺 path" % index)
            continue
        path = item["path"]
        full = artifact_path(out_dir, path)
        if full is None:
            errors.append("artifact 越出输出目录或路径非法：" + str(path))
            continue
        if not os.path.isfile(full):
            errors.append("artifact 不存在：" + path)
            continue
        present.add(os.path.relpath(full, out_dir))
        size = os.path.getsize(full)
        digest = sha256_file(full)
        if item.get("bytes") not in (None, size):
            errors.append("artifact bytes 与实际不符：" + path)
        if item.get("sha256") not in (None, digest):
            errors.append("artifact sha256 与实际不符：" + path)
        item["bytes"], item["sha256"] = size, digest
    for wanted in required_artifacts:
        full = artifact_path(out_dir, wanted)
        rel = os.path.relpath(full, out_dir) if full else wanted
        if not full or not os.path.isfile(full):
            errors.append("output_contract 必需文件缺失：" + wanted)
        else:
            present.add(rel)
    check_path = os.path.join(out_dir, "check_report.json")
    if os.path.exists(check_path):
        try:
            check = read_json(check_path)
            if check.get("verdict") == "FAIL":
                errors.append("机械图面审计存在 FAIL，success 必须改为 partial 或先修复")
        except Exception as ex:
            errors.append("check_report.json 无法解析：%s" % ex)
    if status == "success" and errors:
        result["status"] = "partial"
        old = result.get("limits")
        note = "完整交付未通过合同核验：" + "；".join(errors)
        result["limits"] = (str(old) + "\n" + note) if old else note
        status = "partial"
    if result.get("status") in ("partial", "failed") and not result.get("limits"):
        warnings.append("partial/failed 必须在 limits 写明限制或失败原因")
    return errors, warnings, sorted(present)


def apply_contract_defaults(case, result):
    fields, _, _ = contract_details(case)
    merge_missing(result, fields)
    result.setdefault("case_id", find_case_id(case))
    result.setdefault("status", "partial")
    result.setdefault("artifacts", [])
    result.setdefault("sources", [])
    result.setdefault("uncertainty", [])
    result.setdefault("change_record", [])
    result.setdefault("verification", {})
    return result


def refresh_from_disk(case, result, out_dir):
    """将磁盘真实产物补入 artifacts；不删除模型已登记的其他文件。"""
    wanted = {"diagram.svg": "editable_layered_source",
              "diagram.png": "raster_preview", "diagram.pdf": "vector_preview",
              "plan.json": "structured_IR", "check_report.json": "mechanical_audit",
              "render_report.json": "render_audit", "data_encoding.json": "chart_data_mapping",
              "source_figure.png": "source_reference", "source_figure.svg": "source_reference"}
    artifacts = result.setdefault("artifacts", [])
    by_path = {x.get("path"): x for x in artifacts if isinstance(x, dict) and x.get("path")}
    for name, role in wanted.items():
        full = os.path.join(out_dir, name)
        if not os.path.isfile(full):
            continue
        if name not in by_path:
            item = {"path": name, "role": role}
            artifacts.append(item)
            by_path[name] = item
        by_path[name]["bytes"] = os.path.getsize(full)
        by_path[name]["sha256"] = sha256_file(full)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("init", "finalize", "validate"))
    parser.add_argument("--case", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()
    try:
        case = read_json(args.case)
        if not isinstance(case, dict):
            raise ValueError("case.json 顶层必须是对象")
        os.makedirs(args.out_dir, exist_ok=True)
        result_path = os.path.join(args.out_dir, "result.json")
        if args.command == "init":
            if os.path.exists(result_path):
                result = apply_contract_defaults(case, read_json(result_path))
            else:
                result = initial_result(case)
            result = refresh_from_disk(case, result, args.out_dir)
            write_json(result_path, result)
            report = {"initialized": True, "result": result_path,
                      "case_id": result.get("case_id"), "status": result.get("status")}
            print(json.dumps(report, ensure_ascii=False))
            return 0 if result.get("case_id") is not None else 1
        if not os.path.exists(result_path):
            result = initial_result(case)
        else:
            result = read_json(result_path)
        if not isinstance(result, dict):
            raise ValueError("result.json 顶层必须是对象")
        result = apply_contract_defaults(case, result)
        if args.command == "finalize":
            result = refresh_from_disk(case, result, args.out_dir)
        errors, warnings, present = audit(case, result, args.out_dir)
        if isinstance(result.get("verification"), dict):
            result["verification"]["contract_audit"] = {
                "errors": errors, "warnings": warnings,
                "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "complete": not errors and result.get("status") == "success"}
        if args.command == "finalize":
            write_json(result_path, result)
        report = {"valid": not errors, "complete": not errors and result.get("status") == "success",
                  "status": result.get("status"), "errors": errors, "warnings": warnings,
                  "artifacts_present": present}
        write_json(os.path.join(args.out_dir, "contract_report.json"), report)
        print(json.dumps(report, ensure_ascii=False))
        return 1 if errors else 0
    except Exception as ex:
        print(json.dumps({"valid": False, "error": "%s: %s" % (type(ex).__name__, ex)},
                         ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
