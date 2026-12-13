"""Read one conversation or a list, one ZIP shard at a time, without extracting files."""
import json
import re
import zipfile

from common import sha256
from redact import contains_secret


def identifier(value, fallback):
    if value in ("", None):
        return fallback
    if not isinstance(value, (str, int)):
        raise ValueError("会话或消息 ID 格式错误")
    value = str(value)
    if len(value) > 128 or '#' in value or any(ord(c) < 32 for c in value) or contains_secret(value):
        return "hash-" + sha256(value)
    return value


def _items(data, field):
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        raise ValueError("需要会话对象或会话列表")
    for conv in data:
        if not isinstance(conv, dict) or field not in conv:
            raise ValueError(f"缺少 {field}，请检查 --source 和导出文件")
        yield conv


def conversations(path, field):
    if path.suffix.lower() != ".zip":
        with path.open(encoding="utf-8-sig") as stream:
            yield from _items(json.load(stream), field)
        return
    with zipfile.ZipFile(path) as zf:
        chunks = sorted((item for item in zf.infolist()
                         if re.fullmatch(r"conversations(?:[-_]\d+)?\.json",
                                         item.filename.rsplit("/", 1)[-1], re.I)),
                        key=lambda item: item.filename)
        if not chunks:
            raise ValueError("ZIP 内未找到 conversations.json 或数字分片")
        for item in chunks:
            if item.flag_bits & 1:
                raise ValueError("请先在本地解密导出文件")
            with zf.open(item) as stream:
                yield from _items(json.load(stream), field)
