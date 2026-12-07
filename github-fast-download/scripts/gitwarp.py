#!/usr/bin/env python3
"""Generate GitWarp URLs and download supported public GitHub resources."""

from __future__ import annotations

import argparse
import os
import posixpath
import re
import shutil
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

PROXY = "https://proxy.gitwarp.com"
GITHUB_HOSTS = frozenset({"github.com", "www.github.com"})
RAW_HOSTS = frozenset({"raw.githubusercontent.com", "raw.github.com"})
RETRYABLE_NETWORK_ERRORS = (TimeoutError, ConnectionError, socket.timeout, socket.gaierror)
RETRYABLE_HTTP_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})
PROXY_FALLBACK_STATUSES = frozenset({403, 404, 500, 502, 503, 504})


class InputError(ValueError):
    pass


def parse_input(value: str) -> tuple[str, str]:
    text = value.strip()
    if not text or re.search(r"\s", text):
        raise InputError("URL must be a single non-empty string")

    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", text):
        text = "https://" + text

    parts = urllib.parse.urlsplit(text)
    if parts.scheme.lower() not in {"http", "https"}:
        raise InputError("Only http/https GitHub URLs are supported")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise InputError("URL must not contain credentials, a query string, or a fragment")

    host = (parts.hostname or "").lower()
    path = urllib.parse.unquote(urllib.parse.urlsplit(text).path)

    if host in GITHUB_HOSTS:
        segments = [part for part in path.split("/") if part]
        canonical = urllib.parse.urlunsplit(("https", "github.com", path, "", ""))
        return "github", canonical

    if host in RAW_HOSTS:
        canonical = urllib.parse.urlunsplit(
            ("https", "raw.githubusercontent.com", path, "", "")
        )
        return "raw", canonical

    if host == "gist.githubusercontent.com" and len([part for part in path.split("/") if part]) >= 2:
        canonical = urllib.parse.urlunsplit(
            ("https", "gist.githubusercontent.com", path, "", "")
        )
        return "raw", canonical

    raise InputError(f"Unsupported host: {host or '(none)'}")


def proxied_url(original: str, style: str) -> str:
    if style == "prefix":
        return PROXY + "/" + original
    if style == "host":
        if original.startswith(PROXY + "/"):
            return original
        parts = urllib.parse.urlsplit(original)
        path = "/" + parts.netloc + parts.path
        return urllib.parse.urlunsplit(
            ("https", PROXY.split("://", 1)[1], path, parts.query, parts.fragment)
        )
    raise InputError(f"Unknown proxy style: {style}")


def display_name(url: str) -> str:
    name = posixpath.basename(urllib.parse.urlsplit(url).path.rstrip("/"))
    if name == "main" and "/archive/refs/heads/" in url:
        return "main.zip"
    if name and "." in name:
        return name
    if "/releases/download/" in url:
        return "download"
    return "download"


def resolve_output(original: str, requested: str | None, overwrite: bool) -> Path:
    if requested:
        target = Path(requested).expanduser()
    else:
        target = Path.cwd() / display_name(original)
    if target.is_dir():
        target = target / display_name(original)
    if target.exists() and not overwrite:
        raise InputError(f"Output already exists: {target} (use --overwrite to replace it)")
    return target


def request(method: str, url: str, timeout: float):
    req = urllib.request.Request(
        url,
        method=method,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; codex-gitwarp/1.0)",
            "Accept": "*/*",
            "Accept-Encoding": "identity",
        },
    )
    return urllib.request.urlopen(req, timeout=timeout)


def fetch_to_file(url: str, partial: Path, timeout: float) -> int:
    with request("GET", url, timeout) as response:
        status = getattr(response, "status", 200)
        if status >= 400:
            return status
        with partial.open("wb") as handle:
            shutil.copyfileobj(response, handle, length=1024 * 1024)
    return 200


def download(urls: list[str], target: Path, timeout: float, attempts: int) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    last_error: Exception | None = None

    for url_index, url in enumerate(urls):
        status = 0
        for attempt in range(1, attempts + 1):
            reason = ""
            try:
                status = fetch_to_file(url, partial, timeout)
                if status == 200:
                    os.replace(partial, target)
                    return
                reason = f"HTTP {status}"
                retryable = status in RETRYABLE_HTTP_STATUSES
                last_error = None
            except (urllib.error.URLError, OSError) as error:
                last_error = error
                if isinstance(error, urllib.error.HTTPError):
                    reason = f"HTTP {error.code}"
                    retryable = error.code in RETRYABLE_HTTP_STATUSES
                elif isinstance(error, RETRYABLE_NETWORK_ERRORS):
                    reason = type(error).__name__
                    retryable = True
                else:
                    reason = str(error)
                    retryable = False

            partial.unlink(missing_ok=True)
            if not retryable or attempt == attempts:
                break
            time.sleep(min(2 ** (attempt - 1), 5))

        if url_index + 1 < len(urls) and (
            status in PROXY_FALLBACK_STATUSES
            or (last_error is not None and not isinstance(last_error, urllib.error.HTTPError))
        ):
            continue
        break

    raise RuntimeError(f"GitWarp download failed ({reason}): {last_error or url}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Convert supported GitHub URLs to GitWarp URLs, optionally downloading them."
    )
    parser.add_argument("url", help="public GitHub archive, blob, raw, or release URL")
    parser.add_argument(
        "--style",
        choices=("prefix", "host"),
        default="prefix",
        help="prefix: proxy.gitwarp.com/https://github.com/...; host: proxy.gitwarp.com/github.com/... (default: prefix)",
    )
    parser.add_argument("-o", "--output", help="download destination (default: current directory)")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing destination")
    parser.add_argument(
        "--download", action="store_true", help="download through GitWarp instead of only printing the URL"
    )
    parser.add_argument("--timeout", type=float, default=30.0, help="per-request timeout in seconds")
    parser.add_argument("--attempts", type=int, default=2, help="attempts for transient network errors")
    args = parser.parse_args(argv)

    if args.timeout <= 0 or args.attempts < 1:
        parser.error("--timeout must be positive and --attempts must be at least 1")

    try:
        _, original = parse_input(args.url)
        styles = [args.style, "host" if args.style == "prefix" else "prefix"]
        accelerated = proxied_url(original, styles[0])
        if not args.download:
            print(accelerated)
            return 0

        target = resolve_output(original, args.output, args.overwrite)
        styles = [style for style in styles if proxied_url(original, style) != accelerated] or styles
        download(
            [proxied_url(original, style) for style in styles],
            target,
            args.timeout,
            args.attempts,
        )
        print(f"Downloaded: {target}")
        return 0
    except InputError as error:
        print(f"Input error: {error}", file=sys.stderr)
        return 2
    except (urllib.error.URLError, OSError, RuntimeError) as error:
        print(f"Download error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
