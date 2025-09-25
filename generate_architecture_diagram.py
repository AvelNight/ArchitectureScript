#!/usr/bin/env python3
import argparse
import os
import sys
from typing import Any, Dict, List, Tuple

import yaml
import requests
import subprocess


def read_yaml(file_path: str) -> Dict[str, Any]:
    with open(file_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def make_id(name: str) -> str:
    return (
        name.strip()
        .lower()
        .replace(" ", "_")
        .replace("/", "_")
        .replace("\\", "_")
        .replace(".", "_")
        .replace(",", "_")
        .replace("-", "_")
    )


def escape_label(text: str) -> str:
    return text.replace("\n", "\\n").replace("\"", "\\\"")


def zone_title(zone_key: str, zone: Dict[str, Any]) -> str:
    title = zone_key
    desc = zone.get("description")
    if desc:
        title = f"{zone_key}\\n{desc}"
    subnets = zone.get("subnets") or []
    if subnets:
        title = f"{title}\\n{', '.join(subnets)}"
    return title


def build_plantuml(model: Dict[str, Any]) -> Tuple[str, Dict[str, str]]:
    lines: List[str] = []
    node_ids: Dict[str, str] = {}

    title = model.get("description") or "Architecture"
    environment = model.get("environment")
    version = model.get("version") or model.get("metadata", {}).get("version")
    header_parts = [p for p in [title, environment, version] if p]

    lines.append("@startuml")
    lines.append("title " + escape_label(" | ".join(header_parts)))
    lines.append("skinparam componentStyle rectangle")
    lines.append("skinparam defaultTextAlignment center")
    lines.append("skinparam shadowing false")
    lines.append("skinparam packageStyle rectangle")
    lines.append("skinparam ArrowColor #888888")
    lines.append("skinparam ArrowThickness 1")
    lines.append("")

    zones: Dict[str, Any] = model.get("network_zones", {}) or {}
    partners: List[Dict[str, Any]] = model.get("partners", []) or []
    internal: List[Dict[str, Any]] = model.get("internal_components", []) or []

    # Zones: order and grouping
    def zone_alias(zkey: str) -> str:
        return make_id('zone_' + zkey)

    known_order: List[str] = []
    for z in ["app_tier", "db_tier", "dmz", "internet"]:
        if z in zones:
            known_order.append(z)
    remaining = [z for z in zones.keys() if z not in known_order]

    # Group app_tier & db_tier together (same level)
    if any(z in zones for z in ["app_tier", "db_tier"]):
        lines.append("together {")
        for z in ["app_tier", "db_tier"]:
            if z in zones:
                zv = zones[z]
                lines.append(f"package \"{escape_label(zone_title(z, zv))}\" as {zone_alias(z)} {{")
                lines.append("}")
        lines.append("}")

    # Then dmz, then internet
    for z in ["dmz", "internet"]:
        if z in zones:
            zv = zones[z]
            lines.append(f"package \"{escape_label(zone_title(z, zv))}\" as {zone_alias(z)} {{")
            lines.append("}")

    # Any remaining zones not explicitly ordered
    for zk in remaining:
        zv = zones[zk]
        lines.append(f"package \"{escape_label(zone_title(zk, zv))}\" as {zone_alias(zk)} {{")
        lines.append("}")

    # Enforce vertical stacking: app/db above dmz above internet using hidden links
    if "app_tier" in zones and "dmz" in zones:
        lines.append(f"{zone_alias('app_tier')} -[hidden]-> {zone_alias('dmz')}")
    if "db_tier" in zones and "dmz" in zones:
        lines.append(f"{zone_alias('db_tier')} -[hidden]-> {zone_alias('dmz')}")
    if "dmz" in zones and "internet" in zones:
        lines.append(f"{zone_alias('dmz')} -[hidden]-> {zone_alias('internet')}")
    lines.append("")

    # Partners (assume internet zone if exists)
    internet_zone_id = make_id("zone_internet") if "internet" in zones else None
    if internet_zone_id:
        lines.append(f"package {internet_zone_id} {{")
    for p in partners:
        name = p.get("name") or "partner"
        nid = make_id("partner_" + name)
        node_ids[f"partners.{name}"] = nid
        label_lines: List[str] = [name]
        if p.get("status"):
            label_lines.append(p["status"]) 
        if p.get("fqdns"):
            label_lines.append("FQDNs: " + ", ".join(p["fqdns"]))
        if p.get("source_ips"):
            label_lines.append("IPs: " + ", ".join(p["source_ips"]))
        if p.get("callback_fqdns"):
            label_lines.append("CB FQDNs: " + ", ".join(p["callback_fqdns"]))
        if p.get("callback_ips"):
            label_lines.append("CB IPs: " + ", ".join(p["callback_ips"]))
        if p.get("callback_urls"):
            label_lines.append("CB URLs: " + ", ".join(p["callback_urls"]))
        label = "\\n".join(label_lines)
        lines.append(f"  component \"{escape_label(label)}\" as {nid}")
    if internet_zone_id:
        lines.append("}")
    lines.append("")

    # Internal components grouped by zone
    zone_to_components: Dict[str, List[Dict[str, Any]]] = {}
    for comp in internal:
        zone = comp.get("zone") or "unknown"
        zone_to_components.setdefault(zone, []).append(comp)

    for zk, comps in zone_to_components.items():
        z_id = make_id("zone_" + zk)
        if z_id not in [make_id("zone_" + k) for k in zones.keys()]:
            # Create a package if missing in network_zones
            lines.append(f"package \"{escape_label(zk)}\" as {z_id} {{")
        else:
            lines.append(f"package {z_id} {{")
        for comp in comps:
            cname = comp.get("name") or "component"
            nid = make_id("comp_" + cname)
            node_ids[f"internal_components.{cname}"] = nid
            label_lines = [cname]
            if comp.get("description"):
                label_lines.append(comp["description"]) 
            if comp.get("ips"):
                label_lines.append("IPs: " + ", ".join(comp["ips"]))
            label = "\\n".join(label_lines)
            lines.append(f"  component \"{escape_label(label)}\" as {nid}")
        lines.append("}")
    lines.append("")

    # Ad-hoc node factory for flows with dict destination/source
    adhoc_counter = 0
    declared_nodes: set[str] = set()
    def ensure_adhoc(node: Dict[str, Any]) -> str:
        nonlocal adhoc_counter
        key = node.get("name") or f"adhoc_{adhoc_counter}"
        nid = make_id("adhoc_" + key)
        if nid in node_ids.values() or nid in declared_nodes:
            return nid
        label_lines = [node.get("name", f"Adhoc {adhoc_counter}")]
        if node.get("ips"):
            label_lines.append("IPs: " + ", ".join(node["ips"]))
        label = "\\n".join(label_lines)
        lines.append(f"component \"{escape_label(label)}\" as {nid}")
        declared_nodes.add(nid)
        adhoc_counter += 1
        return nid

    # Flows
    flows: List[Dict[str, Any]] = model.get("data_flows", []) or []
    for flow in flows:
        src_def = flow.get("source")
        dst_def = flow.get("destination")
        protocol = flow.get("protocol", "")
        port = flow.get("port")
        app_protocol = flow.get("app_protocol")
        status = str(flow.get("status", "")).lower()
        action = str(flow.get("action", "")).lower()
        purpose = flow.get("purpose")

        # Resolve nodes
        def resolve(defn: Any) -> str:
            if defn == "any":
                nid = make_id("any")
                if (nid not in node_ids.values()) and (nid not in declared_nodes):
                    lines.append(f"component \"Any\" as {nid}")
                    declared_nodes.add(nid)
                # track mapping for reuse
                node_ids.setdefault("any", nid)
                return nid
            if isinstance(defn, str):
                return node_ids.get(defn) or node_ids.get(defn.strip()) or make_id(defn)
            if isinstance(defn, dict):
                return ensure_adhoc(defn)
            return make_id(str(defn))

        src_id = resolve(src_def)
        dst_id = resolve(dst_def)

        # Edge style by status/action
        color = "#888888"
        if action == "deny":
            color = "#cc0000"
        elif "нов" in status:
            color = "#1f77b4"
        elif "измен" in status:
            color = "#ff7f0e"
        elif "действ" in status:
            color = "#2ca02c"

        label_parts: List[str] = []
        if protocol and str(protocol).lower() != "any":
            label_parts.append(str(protocol))
        if port is not None:
            label_parts.append(str(port))
        if app_protocol:
            label_parts.append(str(app_protocol))
        if purpose:
            label_parts.append(str(purpose))
        label = " | ".join(label_parts)

        arrow = "-[#000000]->" if action == "deny" else f"-[{color}]->"
        if not label:
            lines.append(f"{src_id} {arrow} {dst_id}")
        else:
            lines.append(f"{src_id} {arrow} {dst_id} : {escape_label(label)}")

    lines.append("@enduml")
    return "\n".join(lines) + "\n", node_ids


def render_image_via_server(plantuml_text: str, server_url: str, fmt: str = "svg", timeout: int = 30) -> bytes:
    # Use POST to /{fmt} with the source as body (UTF-8). Many servers support this.
    fmt = fmt.lower()
    if fmt not in {"png", "svg"}:
        raise ValueError("Unsupported format: " + fmt)
    url = server_url.rstrip("/") + f"/{fmt}"
    accept = "image/svg+xml" if fmt == "svg" else "image/png"
    headers = {"Content-Type": "text/plain; charset=utf-8", "Accept": accept}
    resp = requests.post(url, data=plantuml_text.encode("utf-8"), headers=headers, timeout=timeout)
    resp.raise_for_status()
    content_type = resp.headers.get("Content-Type", "")
    if content_type.startswith("text/html") or resp.text.lstrip().lower().startswith("<html"):
        raise RuntimeError("PlantUML server returned HTML page instead of image. Try another server or use --renderer local/docker.")
    return resp.content


def render_image_via_jar(plantuml_text: str, jar_path: str, fmt: str = "svg", java_cmd: str = "java") -> bytes:
    fmt = fmt.lower()
    if fmt not in {"png", "svg"}:
        raise ValueError("Unsupported format: " + fmt)
    if not os.path.exists(jar_path):
        raise FileNotFoundError(f"PlantUML jar not found: {jar_path}")
    type_flag = f"-t{fmt}"
    # Use -pipe to read stdin and write image bytes to stdout
    proc = subprocess.run(
        [java_cmd, "-jar", jar_path, type_flag, "-pipe"],
        input=plantuml_text.encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="ignore")
        raise RuntimeError(f"PlantUML jar render failed (code {proc.returncode}):\n{err}")
    return proc.stdout


def render_image_via_docker(plantuml_text: str, image: str = "plantuml/plantuml:latest", fmt: str = "svg", docker_cmd: str = "docker") -> bytes:
    fmt = fmt.lower()
    if fmt not in {"png", "svg"}:
        raise ValueError("Unsupported format: " + fmt)
    type_flag = f"-t{fmt}"
    # Use -pipe with stdin/stdout
    proc = subprocess.run(
        [docker_cmd, "run", "-i", image, type_flag, "-pipe"],
        input=plantuml_text.encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="ignore")
        raise RuntimeError(f"PlantUML docker render failed (code {proc.returncode}):\n{err}")
    return proc.stdout


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate PlantUML and image from architecture_config.yaml")
    parser.add_argument("--config", default="architecture_config.yaml", help="Path to YAML config")
    parser.add_argument("--out-puml", default="out/architecture.puml", help="Output .puml path")
    parser.add_argument("--format", choices=["svg", "png"], default="svg", help="Render format (default: svg)")
    parser.add_argument("--out-svg", default="out/architecture.svg", help="Output .svg path (when --format=svg)")
    parser.add_argument("--out-png", default="out/architecture.png", help="Output .png path (when --format=png)")
    parser.add_argument("--no-render", action="store_true", help="Skip rendering image")
    parser.add_argument("--renderer", choices=["server", "local", "docker"], default="server", help="Renderer to use (server, local jar, or docker)")
    parser.add_argument("--plantuml-server", default="https://kroki.io/plantuml", help="PlantUML server base URL (for --renderer=server)")
    parser.add_argument("--plantuml-jar", default="plantuml.jar", help="Path to plantuml.jar (for --renderer=local)")
    parser.add_argument("--java-cmd", default="java", help="Java executable to use (for --renderer=local)")
    parser.add_argument("--docker-image", default="plantuml/plantuml:latest", help="Docker image to use (for --renderer=docker)")
    parser.add_argument("--docker-cmd", default="docker", help="Docker executable (for --renderer=docker)")
    args = parser.parse_args()

    model = read_yaml(args.config)
    puml_text, _ = build_plantuml(model)

    out_dir = os.path.dirname(os.path.abspath(args.out_puml))
    if out_dir and not os.path.exists(out_dir):
        os.makedirs(out_dir, exist_ok=True)

    with open(args.out_puml, "w", encoding="utf-8") as f:
        f.write(puml_text)

    if not args.no_render:
        if args.renderer == "server":
            img_bytes = render_image_via_server(puml_text, args.plantuml_server, fmt=args.format)
        elif args.renderer == "local":
            img_bytes = render_image_via_jar(puml_text, args.plantuml_jar, fmt=args.format, java_cmd=args.java_cmd)
        else:
            img_bytes = render_image_via_docker(puml_text, image=args.docker_image, fmt=args.format, docker_cmd=args.docker_cmd)
        if args.format == "svg":
            out_img_path = args.out_svg
        else:
            out_img_path = args.out_png
        out_dir_img = os.path.dirname(os.path.abspath(out_img_path))
        if out_dir_img and not os.path.exists(out_dir_img):
            os.makedirs(out_dir_img, exist_ok=True)
        with open(out_img_path, "wb") as f:
            f.write(img_bytes)

    print(f"Generated: {args.out_puml}")
    if not args.no_render:
        if args.format == "svg":
            print(f"Rendered: {args.out_svg}")
        else:
            print(f"Rendered: {args.out_png}")
    return 0


if __name__ == "__main__":
    sys.exit(main())


