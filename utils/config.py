"""
配置管理模块
-----------
统一加载和访问系统配置，支持：
- YAML 配置文件（config.yaml）
- 环境变量覆盖（${VAR_NAME} 或 ${VAR_NAME:默认值}）
- .env 文件自动加载
- 点号路径访问（如 config.get("llm.api_key")）
"""

import os
import hashlib
import re
import json
import tempfile
from pathlib import Path
import sys
import yaml
from typing import Any, Optional

def get_app_root():
    """应用根目录：源码运行=项目目录；PyInstaller 冻结=exe 所在目录（可写）。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))




# 项目根目录
PROJECT_ROOT = get_app_root()


def _load_dotenv():
    """自动加载项目根目录的 .env 文件（如果存在）"""
    env_file = os.path.join(PROJECT_ROOT, ".env")
    if not os.path.exists(env_file):
        return

    with open(env_file, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            # 跳过注释和空行
            if not line or line.startswith("#"):
                continue
            # 解析 KEY=VALUE
            if "=" in line:
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value


def atomic_text(path, content):
    """Validate before calling. Replace only after flushing a sibling file."""
    dest = Path(path)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=dest.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(temp, dest)
        finally:
            stream.close()
            temp.unlink(missing_ok=True)


class Config:
    """
    配置管理器（单例模式）。

    加载顺序（后面覆盖前面）：
    1. config.yaml 默认值
    2. .env 文件
    3. 系统环境变量

    使用方式：
        from utils.config import config
        api_key = config.get("llm.api_key")
        port = config.get("server.port", 7860)
    """

    _instance = None
    _data: dict = {}

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._load()
        return cls._instance

    def _load(self):
        """加载配置文件"""
        # 1. 先加载 .env
        _load_dotenv()

        # 2. 读取 YAML 配置文件
        config_path = os.path.join(PROJECT_ROOT, "config.yaml")
        if os.path.exists(config_path):
            with open(config_path, "r", encoding="utf-8") as f:
                raw = f.read()

            self._data = self._parse(raw)
        else:
            self._data = {}

    def _parse(self, raw):
        # Parse structure before substitution. Secrets containing YAML punctuation stay scalar.
        refs = {}

        def placeholder(match):
            key = f"__OA_ENV_{len(refs)}__"
            refs[key] = match.group()
            return key

        data = yaml.safe_load(re.sub(r"\$\{[^}]+\}", placeholder, raw)) or {}

        def expand(value):
            if isinstance(value, dict):
                return {k: expand(v) for k, v in value.items()}
            if isinstance(value, list):
                return [expand(v) for v in value]
            if isinstance(value, str):
                return re.sub(r"__OA_ENV_\d+__", lambda m: self._resolve_env_vars(refs.get(m[0], m[0])), value)
            return value

        return expand(data)

    def _resolve_env_vars(self, text: str) -> str:
        """
        替换文本中的环境变量占位符。
        支持格式：${VAR_NAME} 和 ${VAR_NAME:默认值}
        """
        def replacer(match):
            full = match.group(1)
            if ":" in full:
                var_name, default = full.split(":", 1)
            else:
                var_name, default = full, ""

            return os.environ.get(var_name.strip(), default)

        return re.sub(r"\$\{([^}]+)\}", replacer, text)

    def get(self, path: str, default: Any = None) -> Any:
        """
        通过点号路径获取配置值。

        Args:
            path: 配置路径，如 "llm.api_key" 对应 _data["llm"]["api_key"]
            default: 默认值

        Returns:
            配置值
        """
        keys = path.split(".")
        value = self._data
        for key in keys:
            if isinstance(value, dict):
                value = value.get(key)
            else:
                return default
            if value is None:
                return default
        return value

    def set(self, path: str, value: Any):
        """设置配置值（运行时，不持久化）"""
        keys = path.split(".")
        data = self._data
        for key in keys[:-1]:
            if key not in data:
                data[key] = {}
            data = data[key]
        data[keys[-1]] = value

    def update_file(self, updates: dict) -> bool:
        """
        持久化配置更新到 config.yaml，保留注释和格式。

        通过按 YAML 缩进级别精确定位 key，替换冒号后的值，
        保留行内注释。不存在的 key 会在正确缩进位置插入。

        Args:
            updates: 点号路径到值的映射，如 {"llm.provider": "deepseek"}

        Returns:
            True 表示写入成功，False 表示某个 key 定位失败
        """
        config_path = os.path.join(PROJECT_ROOT, "config.yaml")
        with open(config_path, "r", encoding="utf-8") as f:
            lines = f.readlines()

        for path, value in updates.items():
            scalar = str(value)
            if isinstance(value, str) and (
                not re.fullmatch(r"[a-zA-Z0-9_./:-]+", scalar) or yaml.safe_load(scalar) != scalar
            ):
                scalar = json.dumps(value, ensure_ascii=False)
            if not self._replace_in_lines(lines, path.split("."), scalar):
                return False

        content = "".join(lines)
        parsed = self._parse(content)
        for key, expected in updates.items():
            node = parsed
            for part in key.split("."):
                node = node[part]
            if node != expected:
                return False
        atomic_text(config_path, content)
        self._data = parsed
        return True

    def _replace_in_lines(self, lines: list, keys: list, new_value: str) -> bool:
        """
        在 YAML 行数组中定位并替换指定的点号路径。

        按缩进级别逐级导航 section header，在目标缩进级别
        找到匹配 key 后替换其值。如果 key 不存在则在正确位置插入。
        """
        start_line = 0
        indent = 0

        # 逐级导航到目标 key 的父级 section
        for parent_key in keys[:-1]:
            parent_indent = "  " * indent
            found_parent = False
            for i in range(start_line, len(lines)):
                line = lines[i]
                if not line.strip() or line.strip().startswith("#"):
                    continue
                current_indent = len(line) - len(line.lstrip())
                if current_indent == indent * 2:
                    if ":" in line:
                        key_part = line.lstrip().split(":")[0].strip()
                        if key_part == parent_key:
                            start_line = i + 1
                            indent += 1
                            found_parent = True
                            break
            if not found_parent:
                return False

        # 在父级 section 内找到目标 key
        target_key = keys[-1]
        target_indent = "  " * indent
        for i in range(start_line, len(lines)):
            line = lines[i]
            # 跳过空行和纯注释行
            if not line.strip() or line.strip().startswith("#"):
                continue

            current_indent = len(line) - len(line.lstrip())

            # 如果缩进小于目标级别，已经离开了该 section（key 不存在）
            if current_indent < indent * 2:
                # 在离开点之前插入新行
                lines.insert(i, f"{target_indent}{target_key}: {new_value}\n")
                return True

            # 匹配目标缩进级别的 key
            if current_indent == indent * 2 and ":" in line:
                key_part = line.lstrip().split(":")[0].strip()
                if key_part == target_key:
                    # 保留行内注释
                    comment = ""
                    match = re.search(r"\s+#.*$", line)
                    if match and not line[:match.start()].count('"') % 2:
                        comment = "  " + match.group().strip()
                    lines[i] = f"{target_indent}{target_key}: {new_value}{comment}\n"
                    return True

        # 遍历完所有行都没找到，追加到末尾
        lines.append(f"\n{target_indent}{target_key}: {new_value}\n")
        return True

    def all(self) -> dict:
        """返回全部配置数据"""
        return self._data.copy()

    def reload(self):
        """重新加载配置"""
        self._load()


# 全局单例
config = Config()


def deployment_id(values):
    """A deployment is selected by the operator, never by a document or request."""
    labels = [values.get(key, "") for key in ("customer", "project", "environment")]
    if not all(isinstance(value, str) for value in labels):
        raise ValueError("部署标识必须为文本")
    labels = [value.strip() for value in labels]
    if not any(labels):
        return ""
    if not all(labels):
        raise ValueError("请同时设置 OA_CUSTOMER、OA_PROJECT 和 OA_ENVIRONMENT")
    return hashlib.sha256(json.dumps(labels).encode()).hexdigest()


def scoped_data_dir(root, deployment):
    if not deployment:
        return root
    if not re.fullmatch(r"[a-f0-9]{64}", deployment):
        raise ValueError("无效部署标识")
    return os.path.join(root or os.path.join(PROJECT_ROOT, "data"), "deployments", deployment)


# Bind once after dotenv loading. Changing deployments requires a process restart.
DEPLOYMENT = deployment_id({
    key: os.environ.get("OA_" + key.upper(), "") for key in ("customer", "project", "environment")
})


def data_override():
    return scoped_data_dir(os.environ.get("OA_DATA_DIR"), DEPLOYMENT)
