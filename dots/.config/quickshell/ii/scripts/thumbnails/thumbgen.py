#!/usr/bin/env python3

# From https://github.com/difference-engine/thumbnail-generator-ubuntu (MIT License)
# Since the script is small and the maintainers seem inactive to accept my PR (#11) I decided to just copy it over.
# When it gets merged and the python package gets updated we can just use it

import os
import sys
from functools import cache, partial
from multiprocessing import Pool
from pathlib import Path
from typing import List

import click
import gi
from loguru import logger
from tqdm import tqdm

gi.require_version("GnomeDesktop", "4.0")
from gi.repository import Gio, GnomeDesktop  # isort:skip

thumbnail_size_map = {
    "normal": GnomeDesktop.DesktopThumbnailSize.NORMAL,
    "large": GnomeDesktop.DesktopThumbnailSize.LARGE,
    "x-large": GnomeDesktop.DesktopThumbnailSize.XLARGE,
    "xx-large": GnomeDesktop.DesktopThumbnailSize.XXLARGE,
}

logger.remove()
logger.add(sys.stdout, level="INFO")


@cache
def thumbnail_factory(size: str):
    # Spawned workers do not inherit a factory created in the parent.
    return GnomeDesktop.DesktopThumbnailFactory.new(thumbnail_size_map[size])


def make_thumbnail(fpath: Path, *, size: str) -> bool:
    factory = thumbnail_factory(size)
    mtime = os.path.getmtime(fpath)
    # Use Gio to determine the URI and mime type
    f = Gio.file_new_for_path(str(fpath))
    uri = f.get_uri()
    info = f.query_info("standard::content-type", Gio.FileQueryInfoFlags.NONE, None)
    mime_type = info.get_content_type()

    if factory.lookup(uri, mtime) is not None:
        logger.debug("FRESH       {}".format(uri))
        return False

    if not factory.can_thumbnail(uri, mime_type, mtime):
        logger.debug("UNSUPPORTED {}".format(uri))
        return False

    thumbnail = factory.generate_thumbnail(uri, mime_type)
    if thumbnail is None:
        logger.debug("ERROR       {}".format(uri))
        return False

    logger.debug("OK          {}".format(uri))
    factory.save_thumbnail(thumbnail, uri, mtime)
    return True


def thumbnail_folder(*, dir_path: Path, size: str, workers: int, only_images: bool,
                     recursive: bool, machine_progress: bool = False) -> None:
    all_files = get_all_files(dir_path=dir_path, recursive=recursive)
    if only_images:
        all_files = get_all_images(all_files=all_files)
    total = len(all_files)
    # Propagate worker errors so Wallpapers.qml can run the ImageMagick fallback.
    with Pool(processes=workers) as pool:
        results = pool.imap(partial(make_thumbnail, size=size), all_files)
        if machine_progress:
            for completed, generated in enumerate(results, 1):
                path = str(all_files[completed - 1])
                # The shell reads one notification per line.
                changed = f" FILE {path}" if generated and "\n" not in path and "\r" not in path else ""
                print(f"PROGRESS {completed}/{total}{changed}", flush=True)
        else:
            for _ in tqdm(results, total=total):
                pass


def get_all_images(*, all_files: List[Path]) -> List[Path]:
    img_suffixes = [".jpg", ".jpeg", ".png", ".gif"]
    all_images = [fpath for fpath in all_files if fpath.suffix in img_suffixes]
    print("Found {} images".format(len(all_images)))
    return all_images


def get_all_files(*, dir_path: Path, recursive: bool) -> List[Path]:
    if not (dir_path.exists() and dir_path.is_dir()):
        raise ValueError("{} doesn't exist or isn't a valid directory!".format(dir_path.resolve()))
    if recursive:
        all_files = dir_path.rglob("*")
    else:
        all_files = dir_path.glob("*")
    all_files = [fpath for fpath in all_files if fpath.is_file()]
    print(f"Found {len(all_files)} files in {str(dir_path.resolve())!r}")
    return all_files

@click.command()
@click.option(
    "-d", "--img_dirs", required=True, help='Image directory, or a space-separated list of directories'
)
@click.option(
    "-s", "--size", default="normal", type=click.Choice(["normal", "large", "x-large", "xx-large"]), help="Thumbnail size: normal, large, x-large, xx-large"
)
@click.option("-w", "--workers", default=1, type=click.IntRange(min=1), help="Number of thumbnail workers")
@click.option(
    "-i", "--only_images", is_flag=True, default=False, help="Whether to only look for images to be thumbnailed"
)
@click.option("-r", "--recursive", is_flag=True, default=False, help="Whether to recursively look for files")
@click.option("--machine_progress", is_flag=True, default=False, help="Print machine-readable progress lines instead of a progress bar")
def main(img_dirs: str, size: str, workers: int, only_images: bool,
         recursive: bool, machine_progress: bool) -> None:
    if not img_dirs:
        raise click.BadParameter("Expected an image directory")
    folder = Path(img_dirs)
    folders = [folder] if folder.is_dir() else map(Path, img_dirs.split())
    for img_dir in folders:
        thumbnail_folder(dir_path=img_dir, size=size, workers=workers, only_images=only_images,
                         recursive=recursive, machine_progress=machine_progress)
    print("Thumbnail Generation Completed!")


if __name__ == "__main__":
    main()
