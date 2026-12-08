"""Lists every pinned model file for .github/workflows/models-mirror.yml, which puts a copy of each
in this project's "models" release. The app falls back to that copy when Hugging Face does not
have a file any more (ai/models.py, ModelSpec.sources). Each line: name in the release, Hugging
Face address, SHA-256, size. The workflow checks the SHA-256 before it uploads anything."""

from __future__ import annotations

from imagesorter.ai import models


def main() -> None:
    seen = set()
    for spec in models.all_specs().values():
        for f in spec.files:
            name = models.mirror_name(f)
            if name in seen:
                continue
            seen.add(name)
            print(f"{name}\t{spec.url(f)}\t{f.sha256}\t{f.size}")


if __name__ == "__main__":
    main()
