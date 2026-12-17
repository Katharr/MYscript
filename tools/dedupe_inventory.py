"""离线预览「管理物品」截图去重，传入 --apply PLAN 才同步清理配置和截图。"""

import argparse
import base64
import hashlib
import itertools
import json
import tempfile
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

import cv2
import numpy as np

from mhxy.core import config as cfg_mod


@dataclass(frozen=True)
class Match:
    correlation: float
    mean_error: float
    tile_error: float
    coverage: float
    scale: float
    smoothed: bool = False

    @property
    def strong(self):
        if self.smoothed:
            return self.correlation >= .975 and self.mean_error <= 5.5 and self.tile_error <= 12
        return self.correlation >= .985 and self.mean_error <= 4.5 and self.tile_error <= 9

    def rank(self):
        return self.strong, -self.mean_error, self.correlation, self.coverage


def compare(first, second, smoothed=False):
    if np.array_equal(first, second):
        return Match(1, 0, 0, 1, 1, smoothed)
    if first.size > second.size:
        first, second = second, first
    ref_height, ref_width = second.shape[:2]
    best = None
    for scale in (1, .85, .9, .95, 1.05, 1.1, 1.18, 1.25):
        image = first if scale == 1 else cv2.resize(first, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
        height, width = image.shape[:2]
        trim_y, trim_x = round(height * .19), round(width * .19)
        patch = image[trim_y:height - trim_y, trim_x:width - trim_x]
        if min(patch.shape[:2]) < 11 or patch.shape[0] > ref_height or patch.shape[1] > ref_width:
            continue
        scores = cv2.matchTemplate(second, patch, cv2.TM_CCOEFF_NORMED)
        if float(scores.max()) < .9:
            continue
        for position in np.argsort(scores, axis=None)[-3:][::-1]:
            top, left = np.unravel_index(position, scores.shape)
            if scores[top, left] < .9:
                break
            offset_x, offset_y = left - trim_x, top - trim_y
            start_x, start_y = max(0, offset_x), max(0, offset_y)
            end_x, end_y = min(ref_width, offset_x + width), min(ref_height, offset_y + height)
            span_x, span_y = end_x - start_x, end_y - start_y
            coverage = span_x * span_y / min(width * height, ref_width * ref_height)
            if min(span_x, span_y) < 17 or coverage < .72:
                continue
            region = image[start_y-offset_y:end_y-offset_y, start_x-offset_x:end_x-offset_x]
            reference = second[start_y:end_y, start_x:end_x]
            error = cv2.absdiff(region, reference).mean(axis=2)
            average = float(error.mean())
            if average > 14:
                continue
            tile_w, tile_h = max(5, span_x // 3), max(5, span_y // 3)
            tiles = cv2.boxFilter(error, -1, (tile_w, tile_h))
            inner = tiles[tile_h//2:span_y-(tile_h-1)//2, tile_w//2:span_x-(tile_w-1)//2]
            match = Match(float(scores[top, left]), average, float(inner.max()), float(coverage), scale, smoothed)
            if best is None or match.rank() > best.rank():
                best = match
        if best and best.scale == 1 and best.mean_error == 0:
            break
    return best


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_inventory(root, config_path):
    config_bytes = config_path.read_bytes()
    config = json.loads(config_bytes)
    items = config["tasks"]["organize_bag"]["items"]
    entries, images, issues = [], {}, []
    for index, item in enumerate(items):
        entry = {key: item.get(key) for key in ("name", "action", "template")}
        entries.append(entry)
        try:
            path = (root / entry["template"]).resolve()
            if not path.is_relative_to(root / "templates"):
                raise ValueError("路径不在本地 templates 目录内")
            initial = path.stat()
            data = path.read_bytes()
            current = path.stat()
            if (initial.st_mtime_ns, initial.st_size) != (current.st_mtime_ns, current.st_size):
                raise ValueError("读取期间文件发生变化")
            image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR) if data else None
            if image is None:
                raise ValueError("图片无法解码")
            entry.update(path=path.relative_to(root).as_posix(), mtime_ns=current.st_mtime_ns, sha256=digest(data))
            images[index] = image
        except (OSError, TypeError, ValueError, cv2.error) as exc:
            issues.append((index, str(exc)))
    return config, config_bytes, entries, images, issues


def pair(first, second, match, reason=None):
    return {"first": first, "second": second, "match": asdict(match), "reason": reason}


def find_duplicates(entries, images):
    matches, neighbors, review = {}, defaultdict(set), []
    smoothed = {index: cv2.GaussianBlur(image, (0, 0), 1.05) for index, image in images.items()}
    for first, second in itertools.combinations(images, 2):
        match = compare(images[first], images[second])
        if match is None or not match.strong:
            alternate = compare(smoothed[first], smoothed[second], smoothed=True)
            if alternate is not None and (match is None or alternate.rank() > match.rank()):
                match = alternate
        if match is None:
            continue
        if match.strong:
            matches[frozenset((first, second))] = match
            neighbors[first].add(second)
            neighbors[second].add(first)
        elif match.correlation >= .93 and match.mean_error <= 11:
            review.append(pair(first, second, match, "图标相似，局部细节需要核对"))
    groups, visited = [], set()
    for first in neighbors:
        if first in visited:
            continue
        component, pending = {first}, [first]
        while pending:
            for adjacent in neighbors[pending.pop()] - component:
                component.add(adjacent)
                pending.append(adjacent)
        visited.update(component)
        newest, *older = sorted(component, key=lambda index: (-entries[index]["mtime_ns"], index))
        reason = None
        if entries[newest]["mtime_ns"] == entries[older[0]]["mtime_ns"]:
            reason = "最新文件修改时间并列"
        elif len({entries[index]["action"] for index in component}) != 1:
            reason = "配置中的整理动作不同"
        elif not all(index in neighbors[newest] for index in older):
            reason = "组内有截图无法与最新图直接确认"
        if reason:
            for left, right in itertools.combinations(sorted(component), 2):
                match = matches.get(frozenset((left, right)))
                if match:
                    review.append(pair(left, right, match, reason))
        else:
            groups.append({"keep": newest, "remove": [
                pair(newest, index, matches[frozenset((newest, index))]) for index in older]})
    return sorted(groups, key=lambda group: group["keep"]), review


def string_values(value):
    if isinstance(value, dict):
        for child in value.values():
            yield from string_values(child)
    elif isinstance(value, list):
        for child in value:
            yield from string_values(child)
    elif isinstance(value, str):
        yield value


def update_items(root, config, entries, groups):
    dropped = {match["second"] for group in groups for match in group["remove"]}
    bag = config["tasks"]["organize_bag"]
    bag["items"] = [item for index, item in enumerate(bag["items"]) if index not in dropped]
    active_names = {item.get("name") for item in bag["items"]} | set(bag.get("templates", {}))
    for name in {entries[index]["name"] for index in dropped} - active_names:
        bag.get("templates_calib", {}).pop(name, None)
        bag.get("calibration_modes", {}).get("templates", {}).pop(name, None)
    candidates = {root / entries[index]["path"] for index in dropped}
    filenames = {path.name.casefold() for path in candidates}
    referenced = {(root / value).resolve() for value in string_values(config)
                  if Path(value).name.casefold() in filenames}
    return sorted(path.relative_to(root).as_posix() for path in candidates - referenced)


def preview_card(index, entries, images, label):
    entry = entries[index]
    encoded = base64.b64encode(cv2.imencode(".png", images[index])[1]).decode("ascii")
    date = datetime.fromtimestamp(entry["mtime_ns"] / 1e9, tz=timezone(timedelta(hours=8)))
    return (f'<figure><img src="data:image/png;base64,{encoded}" alt="物品截图">'
            f'<figcaption><b>{label} · 第 {index + 1} 行 · {escape(str(entry["name"]))}</b><br>'
            f'{date:%Y-%m-%d %H:%M:%S} · {escape(str(entry["action"]))}<br>'
            f'<small>{escape(entry["path"])}</small></figcaption></figure>')


def render_pair(match_pair, entries, images, first_label, second_label):
    match = match_pair["match"]
    first = preview_card(match_pair["first"], entries, images, first_label)
    second = preview_card(match_pair["second"], entries, images, second_label)
    reason = escape(match_pair["reason"] or "对齐后图标细节高度相似")
    smoothing = " · 轻度平滑后比对" if match["smoothed"] else ""
    return (f'<article><b>{reason}</b><div class="cards">{first}{second}</div>'
            f'<small>对齐覆盖 {match["coverage"]:.0%} · 相关度 {match["correlation"]:.3f} · '
            f'像素平均色差 {match["mean_error"]:.2f} · 局部最大平均色差 {match["tile_error"]:.2f}'
            f'{smoothing}</small></article>')


def render_report(plan, review, issues, images):
    entries, groups = plan["entries"], plan["groups"]
    removal_count = sum(len(group["remove"]) for group in groups)
    parts = [f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>管理物品 · 截图去重预览</title>
<style>body{{font:16px system-ui,sans-serif;max-width:1040px;margin:32px auto;padding:0 16px;color:#15232b}}
article{{background:#f3f6f7;padding:12px 16px;border-radius:8px;margin:12px 0}}
.cards{{display:flex;flex-wrap:wrap;gap:16px}}figure{{margin:0;flex:1;min-width:280px}}
img{{display:block;height:92px;width:124px;object-fit:contain;object-position:left;image-rendering:pixelated;margin:8px 0}}
small{{overflow-wrap:anywhere;color:#41505a}}</style>
<h1>管理物品 · 截图去重预览</h1>
<p>检查了 {len(entries)} 条配置。建议合并 {len(groups)} 组，移除 {removal_count} 条旧配置并归档
{len(plan['archive'])} 张截图。有 {len(review)} 对待核对，{len(issues)} 条截图无法读取。</p>
<p>时间采用文件修改时间（UTC+8）。归档时会备份原配置和旧截图，并检查其他配置是否仍引用该截图。</p>
<h2>建议保留最新截图</h2>''']
    for group in groups:
        for match_pair in group["remove"]:
            parts.append(render_pair(match_pair, entries, images, "保留最新", "移除旧配置"))
    parts.append("<h2>待核对</h2>")
    for match_pair in review:
        parts.append(render_pair(match_pair, entries, images, "截图 A", "截图 B"))
    if issues:
        parts.append("<h2>无法读取的截图</h2><ul>")
        parts.extend(f"<li>第 {index + 1} 行 {escape(message)}</li>" for index, message in issues)
        parts.append("</ul>")
    return "\n".join(parts) + "</html>"


def build_plan(root, config_path):
    config, config_bytes, entries, images, issues = load_inventory(root, config_path)
    groups, review = find_duplicates(entries, images)
    archive = update_items(root, config, entries, groups)
    plan = {"version": 1, "config_sha256": digest(config_bytes), "entries": entries,
            "groups": groups, "archive": archive}
    return plan, config, config_bytes, review, issues, images


def new_output_dir(root, prefix):
    output = root / "captures"
    if output.resolve() != output:
        raise ValueError("captures 目录必须位于当前工作区")
    output.mkdir(exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=prefix, dir=output))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def apply_plan(root, plan, config, config_bytes):
    if not plan["groups"]:
        return None
    backup = new_output_dir(root, "inventory-dedupe-backup-")
    by_path = {entry.get("path"): entry for entry in plan["entries"]}
    for relative in plan["archive"]:
        path = root / relative
        if path.resolve() != path or not path.is_relative_to(root / "templates"):
            raise ValueError(f"截图路径已变更，请重新预览：{relative}")
        entry = by_path[relative]
        if path.stat().st_mtime_ns != entry["mtime_ns"] or digest(path.read_bytes()) != entry["sha256"]:
            raise ValueError(f"截图已变更，请重新预览：{relative}")
        (backup / relative).parent.mkdir(parents=True, exist_ok=True)
    (backup / "config.json").write_bytes(config_bytes)
    write_json(backup / "plan.json", plan)
    if cfg_mod.CONFIG_PATH.read_bytes() != config_bytes:
        raise ValueError("配置已变更，请重新预览")
    cfg_mod.save_config(config)
    errors = []
    for relative in plan["archive"]:
        try:
            (root / relative).rename(backup / relative)
        except OSError as exc:
            errors.append(f"{relative}：{exc}")
    if errors:
        raise ValueError(f"物品配置已更新，部分旧截图仍留在原路径。备份：{backup}\n" + "\n".join(errors))
    return backup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", type=Path, metavar="PLAN", help="关闭程序后应用已确认的 plan.json")
    args = parser.parse_args()
    root = cfg_mod.DATA_ROOT.resolve()
    try:
        plan, config, config_bytes, review, issues, images = build_plan(root, cfg_mod.CONFIG_PATH)
        if args.apply:
            if json.loads(args.apply.read_bytes()) != plan:
                raise ValueError("清单与当前配置或截图不一致，请重新预览")
            backup = apply_plan(root, plan, config, config_bytes)
            print(f"已更新配置并归档旧截图。备份：{backup}" if backup else "清单中没有需要合并的物品。")
        else:
            report_dir = new_output_dir(root, "inventory-dedupe-preview-")
            write_json(report_dir / "plan.json", plan)
            (report_dir / "index.html").write_text(render_report(plan, review, issues, images), encoding="utf-8")
            print(f"预览：{report_dir / 'index.html'}")
            print(f"建议合并 {len(plan['groups'])} 组、归档 {len(plan['archive'])} 张，{len(review)} 对待核对。")
    except (OSError, TypeError, ValueError, KeyError) as exc:
        parser.exit(1, f"去重失败：{exc}\n")


if __name__ == "__main__":
    main()
