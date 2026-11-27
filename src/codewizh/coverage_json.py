"""Read the files object of a coverage.py export one member at a time."""

import json
import os
import stat
from pathlib import Path

BLOCK = 64 * 1024
MAX_MEMBER = 32 * 1024 * 1024
MAX_EXPORT = 128 * 1024 * 1024


class ObjectStream:
    def __init__(self, stream):
        self.stream = stream
        self.buffer = ""
        self.decoder = json.JSONDecoder()

    def whitespace(self):
        self.buffer = self.buffer.lstrip(" \r\n\t")
        while not self.buffer:
            chunk = self.stream.read(BLOCK)
            if not chunk:
                break
            self.buffer = chunk.lstrip(" \r\n\t")

    def take(self, char):
        self.whitespace()
        if self.buffer.startswith(char):
            self.buffer = self.buffer[1:]
            return True
        return False

    def value(self):
        self.whitespace()
        while True:
            try:
                value, end = self.decoder.raw_decode(self.buffer)
            except json.JSONDecodeError as exc:
                if len(self.buffer) >= MAX_MEMBER:
                    raise ValueError("A coverage JSON member exceeds 32 MiB") from exc
                # Exponential refill bounds repeated parsing of a large file entry.
                chunk = self.stream.read(
                    min(MAX_MEMBER - len(self.buffer), max(BLOCK, len(self.buffer)))
                )
                if not chunk:
                    raise ValueError("Invalid or incomplete coverage JSON") from exc
                self.buffer += chunk
            else:
                self.buffer = self.buffer[end:]
                return value

    def keys(self):
        if not self.take("{"):
            raise ValueError("Expected an object in coverage JSON")
        if self.take("}"):
            return
        while True:
            key = self.value()
            if not isinstance(key, str) or not self.take(":"):
                raise ValueError("Invalid coverage JSON key")
            yield key
            if self.take("}"):
                return
            if not self.take(","):
                raise ValueError("Invalid coverage JSON delimiter")


def measured_files(path):
    with Path(path).open(encoding="utf-8-sig") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_EXPORT:
            raise ValueError("Expected a regular coverage.py export of at most 128 MiB")
        reader = ObjectStream(stream)
        found = False
        for key in reader.keys():
            if key == "files":
                if found:
                    raise ValueError("Duplicate files object in coverage JSON")
                found = True
                for filename in reader.keys():
                    yield filename, reader.value()
            else:
                reader.value()
        reader.whitespace()
        if reader.buffer or not found:
            raise ValueError("Expected a complete coverage.py JSON export with files")
