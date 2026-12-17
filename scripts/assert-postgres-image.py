"""Verify the shipped Docker archive contains no old gosu executable.

The full vulnerability scan still runs without exclusions. This check is
additional proof that replacement removed the vulnerable binary from all
distributed filesystem layers, not just from the merged view.
"""
import json
import sys
import tarfile


def main():
    seen_link = False
    with tarfile.open(sys.argv[1], "r:*") as archive:
        manifest = json.load(archive.extractfile("manifest.json"))
        if len(manifest) != 1 or not manifest[0]["Layers"]:
            raise SystemExit("Expected one image with filesystem layers")
        for path in manifest[0]["Layers"]:
            layer_file = archive.extractfile(path)
            with tarfile.open(fileobj=layer_file, mode="r|*") as layer:
                for entry in layer:
                    name = entry.name.removeprefix("./").lstrip("/")
                    if name == "usr/local/bin/gosu":
                        if not entry.issym() or entry.linkname != "/sbin/su-exec":
                            raise SystemExit("Old gosu executable or unexpected link in shipped layer")
                        seen_link = True
    if not seen_link:
        raise SystemExit("Expected su-exec compatibility symlink in image")
    print("PASS: no old gosu executable in distributed layers; replacement symlink verified")


if __name__ == "__main__":
    main()
