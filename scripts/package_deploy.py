# -*- coding: utf-8 -*-
"""构建离线 Docker 部署包。

用法（在仓库根目录执行）：

    python scripts/package_deploy.py              # 构建镜像、导出镜像并打包
    python scripts/package_deploy.py --skip-build # 复用本机已有的版本化镜像
    python scripts/package_deploy.py --no-archive # 只生成 dist/ 下的部署目录

产物：dist/coinpilot-deploy-<版本>/ 以及 dist/coinpilot-deploy-<版本>.tar.gz。
部署包内镜像使用版本号标签（coinpilot-server:<版本> / coinpilot-agent:<版本>），
Compose 固定数据卷名 coinpilot-data / agent-data 以在升级和重建容器时保留数据。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from coinpilot.version import git_version  # noqa: E402

DEPLOY_DIR = ROOT / "deploy"
PACKAGE_TEMPLATE_DIR = DEPLOY_DIR / "package"
PLACEHOLDER = "__COINPILOT_VERSION__"
SERVICES = ("server", "agent")


def run(cmd: list[str], *, env=None, cwd: Path = ROOT) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=str(cwd), env=env, check=True)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def render(src: Path, dst: Path, version: str) -> None:
    text = src.read_text(encoding="utf-8").replace(PLACEHOLDER, version)
    dst.write_text(text, encoding="utf-8", newline="\n")
    if dst.name.endswith(".sh"):
        os.chmod(dst, 0o755)


def copy_text(src: Path, dst: Path) -> None:
    """复制文本文件并统一为 LF（Linux 目标机上的 shell/TOML 处理需要）。"""
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    dst.write_text(text, encoding="utf-8", newline="\n")


def prepare_dir(stage: Path, version: str) -> None:
    if stage.exists():
        shutil.rmtree(stage)
    (stage / "images").mkdir(parents=True)
    (stage / "nginx").mkdir()

    # 包内模板与说明
    for item in sorted(PACKAGE_TEMPLATE_DIR.iterdir()):
        if item.is_file():
            render(item, stage / item.name, version)
    # 复用仓库 deploy 下的叠加文件和代理模板
    for name in ("docker-compose.tls.yml", "docker-compose.usb.yml"):
        render(DEPLOY_DIR / name, stage / name, version)
    copy_text(DEPLOY_DIR / "nginx" / "coinpilot.conf",
              stage / "nginx" / "coinpilot.conf")
    copy_text(DEPLOY_DIR / "agent" / "agent.docker.toml",
              stage / "agent.docker.toml")
    (stage / "VERSION").write_text(version + "\n", encoding="utf-8", newline="\n")


def export_images(stage: Path, version: str) -> None:
    images_dir = stage / "images"
    lines = []
    for service in SERVICES:
        image = f"coinpilot-{service}:{version}"
        tar_path = images_dir / f"coinpilot-{service}-{version}.tar"
        run(["docker", "save", "-o", str(tar_path), image])
        lines.append(f"{sha256_file(tar_path)}  {tar_path.name}")
        print(f"已导出 {image} -> {tar_path}", flush=True)
    (images_dir / "SHA256SUMS").write_text(
        "\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def make_archive(stage: Path, version: str, out_dir: Path) -> Path:
    archive = out_dir / f"coinpilot-deploy-{version}.tar.gz"

    def filter_info(info: tarfile.TarInfo) -> tarfile.TarInfo:
        if info.name.endswith(".sh"):
            info.mode = 0o755
        return info

    print(f"打包 {archive} ...", flush=True)
    with tarfile.open(archive, "w:gz", compresslevel=1) as tar:
        tar.add(stage, arcname=stage.name, filter=filter_info)
    return archive


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="构建 CoinPilot 离线 Docker 部署包")
    parser.add_argument("--out", default=str(ROOT / "dist"),
                        help="输出目录（默认 dist/）")
    parser.add_argument("--skip-build", action="store_true",
                        help="跳过 docker compose build，复用已有镜像")
    parser.add_argument("--no-archive", action="store_true",
                        help="不生成 tar.gz，只保留部署目录")
    args = parser.parse_args(argv)

    version = git_version(ROOT, include_dirty=False)
    if not version:
        print("无法从 git 获取版本号", file=sys.stderr)
        return 2
    dirty = git_version(ROOT, include_dirty=True) != version
    if dirty:
        print("提示：工作区有未提交改动，版本号仍使用提交版本（不含 -dirty）",
              file=sys.stderr)

    # 写入 coinpilot/_build_info.py，保证镜像内版本与标签一致。
    run([sys.executable, str(ROOT / "scripts" / "version.py"), "stamp"])

    env = os.environ.copy()
    env["COINPILOT_VERSION"] = version
    compose = [ "docker", "compose", "-f", str(DEPLOY_DIR / "docker-compose.yml") ]
    if not args.skip_build:
        run([*compose, "build"], env=env)

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stage = out_dir / f"coinpilot-deploy-{version}"
    prepare_dir(stage, version)
    export_images(stage, version)

    if not args.no_archive:
        archive = make_archive(stage, version, out_dir)
        print(f"完成：{stage}\n归档：{archive}")
    else:
        print(f"完成：{stage}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
