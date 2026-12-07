---
name: github-fast-download
description: Accelerate and download public GitHub archive, raw, blob, tag, and release files when the user asks for faster GitHub resource downloads. GitWarp is the current provider.
---

# GitHub Fast Download

Accelerate public GitHub downloads that benefit from a proxy. GitWarp is the current provider; the helper script handles its documented URL forms and performs streaming downloads.

## Workflow

1. Identify the supported URL:
   - Branch or tag archive: `https://github.com/owner/repo/archive/refs/heads/main.zip`, `https://github.com/owner/repo/archive/refs/tags/v1.0.zip`, and equivalent archive URLs.
   - GitHub blob page: `https://github.com/owner/repo/blob/main/install.sh`; use the GitWarp-supported project-file form. The two-segment example `https://github.com/user/blob/main/install.sh` is passed through unchanged because it omits the repository name.
   - Raw content: `https://raw.githubusercontent.com/owner/repo/refs/heads/main/install.sh`.
   - Release asset: `https://github.com/owner/repo/releases/download/1.0/mian.zip`.
2. When only an accelerated URL is needed, run the script without `--download` and return its output.
3. When a file should be saved, run it with `--download -o <path>`, then report the saved path. Prefer `curl.exe` or `aria2c` for a large archive or release asset: GitWarp redirects such URLs to a CDN, and the browser-style stream can take substantially longer than a dedicated downloader. Start one download, watch its progress, and report a persistent stall instead of launching repeated parallel attempts.
4. If the user asks for a specific node or a non-default URL style, pass `--style host` for `https://proxy.gitwarp.com/github.com/...`; the default `--style prefix` produces `https://proxy.gitwarp.com/https://github.com/...`. During `--download`, the script tries the other style once if the first returns a transient server error or a connection error. Keep these provider details out of the high-level skill name so another accelerator can replace GitWarp later.

```powershell
python "$env:USERPROFILE\.codex\skills\github-fast-download\scripts\gitwarp.py" "https://github.com/owner/repo/archive/refs/heads/main.zip"
python "$env:USERPROFILE\.codex\skills\github-fast-download\scripts\gitwarp.py" "https://github.com/owner/repo/releases/download/1.0/mian.zip" --download -o .\mian.zip
```

## Constraints

- The current provider only accelerates publicly accessible GitHub resources; do not use it for private repositories or credentials.
- Do not send authentication headers, cookies, query strings, or fragments to the proxy. Reject such URLs instead of silently stripping them.
- GitWarp may reject HEAD requests; the script uses a streaming GET and retries only transient network errors or server-side failures. Do not loop indefinitely on a 404 or a permanent error.
- Respect the target site's usage limits and avoid repeated bulk downloads. A small number of retries is enough; a persistent failure should be reported with the observed status.

For large assets, generate the accelerated URL with the script, then download it once with a tool such as `curl.exe -L --fail --retry 2 --retry-delay 1 -o <path> <accelerated-url>` or `aria2c -x 16 <accelerated-url>`. A small file such as a raw script can use `--download` directly.

Reference: https://www.gitwarp.com/docs.html (documentation last updated 2025-07-08).
