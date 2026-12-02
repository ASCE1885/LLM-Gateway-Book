"""第 25 讲：单进程配置快照、原子文件替换与恢复（仅标准库）。

一个 ConfigStore 独占一个预先存在目录中的文件；不实现跨进程协调。
apply 是阻塞管理操作；异步调用方应通过 asyncio.to_thread 执行。
磁盘提交完成后发布内存快照，读取者不等待写盘锁。安全策略独立维护。
"""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import threading
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Optional

KNOWN_MODELS = frozenset({"deepseek-chat", "qwen-plus", "qwen-max"})


class ConfigError(ValueError):
    pass


class RecoveryRequired(RuntimeError):
    pass


class PersistenceError(OSError):
    def __init__(self, message, replaced=False):
        super().__init__(message)
        self.replaced = replaced


@dataclass(frozen=True)
class Snapshot:
    version: int
    routes: Mapping[str, str]
    restores_version: Optional[int] = None

    def as_dict(self):
        result = {"version": self.version, "routes": dict(self.routes)}
        if self.restores_version is not None:
            result["restores_version"] = self.restores_version
        return result


@dataclass(frozen=True)
class UpdateResult:
    status: str
    message: str


def validate(raw, known_models=KNOWN_MODELS):
    """返回独立的只读快照；仅验证教学模型目录，不探测真实上游。"""
    if not isinstance(raw, dict):
        raise ConfigError("配置必须是对象")
    if set(raw) - {"version", "routes", "restores_version"}:
        raise ConfigError("配置包含未知字段")
    version = raw.get("version")
    if type(version) is not int or version <= 0:
        raise ConfigError("version 必须是正整数")
    routes = raw.get("routes")
    if not isinstance(routes, dict) or not routes:
        raise ConfigError("routes 必须是非空对象")
    copied = {}
    for alias, target in routes.items():
        if not isinstance(alias, str) or not alias.strip():
            raise ConfigError("路由别名必须是非空字符串")
        if not isinstance(target, str) or target not in known_models:
            raise ConfigError(f"路由 {alias} 指向未知模型 {target}")
        copied[alias] = target
    if "chat-default" not in copied:
        raise ConfigError("缺少必需的路由 chat-default")
    restored = raw.get("restores_version")
    if "restores_version" in raw and (
        type(restored) is not int or not 0 < restored < version
    ):
        raise ConfigError("restores_version 必须是小于新版本的正整数")
    return Snapshot(version, MappingProxyType(copied), restored)


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigError(f"JSON 存在重复字段 {key}")
        result[key] = value
    return result


def _sync_directory(directory):
    """POSIX 本地文件系统示例；不静默忽略目录同步失败。"""
    fd = os.open(str(directory), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path, snapshot):
    """临时文件 → flush/fsync → 同目录 replace → 目录 fsync。

    replace 之前失败：旧文件保留。之后失败：持久性结果不确定，必须核对。
    不声称内存与磁盘构成一个事务，也不声称覆盖所有存储或断电语义。
    """
    temporary = None
    replaced = False
    try:
        fd, temporary = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=path.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(snapshot.as_dict(), stream, ensure_ascii=False, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        replaced = True
        _sync_directory(path.parent)
    except OSError as exc:
        raise PersistenceError(str(exc), replaced=replaced) from exc
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
            except OSError:
                # 遗留临时文件不作为恢复来源；由运维清理，不覆盖原始错误。
                pass


class ConfigStore:
    def __init__(self, path, bootstrap=None, known_models=KNOWN_MODELS):
        self.path = Path(path)
        self.known_models = frozenset(known_models)
        self._write_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._current = None
        self._recovery_required = False
        if not self.path.parent.is_dir():
            raise ConfigError("配置目录必须预先存在")
        # 已有文件优先；损坏时拒绝启动，不用 bootstrap 覆盖证据。
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"),
                                 object_pairs_hook=_unique_pairs)
                self._current = validate(raw, self.known_models)
            except (OSError, ValueError) as exc:
                raise ConfigError(f"无法恢复已提交配置：{exc}") from exc
        elif bootstrap is None:
            raise ConfigError("没有可恢复配置，也没有引导配置")
        else:
            result = self.apply(bootstrap)
            if result.status != "applied":
                raise ConfigError(f"引导失败：{result.message}")

    @property
    def current(self):
        # 只在取得引用时持锁；持久化期间，已有版本仍可被读取。
        with self._state_lock:
            if self._recovery_required or self._current is None:
                raise RecoveryRequired("配置需要恢复核对，暂不接纳新请求")
            return self._current

    def apply(self, raw):
        try:
            candidate = validate(raw, self.known_models)
        except ConfigError as exc:
            return UpdateResult("rejected", f"拒绝：{exc}")
        with self._write_lock:
            with self._state_lock:
                if self._recovery_required:
                    return UpdateResult("recovery_required", "需要恢复核对，禁止继续发布")
                current = self._current
            if current is not None:
                if candidate.version < current.version:
                    return UpdateResult("rejected", "拒绝：版本落后于当前版本")
                if candidate.version == current.version:
                    if candidate == current:
                        return UpdateResult("unchanged", "已是相同版本与内容")
                    return UpdateResult("rejected", "拒绝：同一版本不能对应不同内容")
            try:
                atomic_write(self.path, candidate)
            except PersistenceError as exc:
                if exc.replaced:
                    with self._state_lock:
                        self._recovery_required = True
                    return UpdateResult("recovery_required", "文件已替换但持久化确认失败，需恢复核对")
                return UpdateResult("failed", "持久化失败，保留原配置")
            with self._state_lock:
                self._current = candidate
            return UpdateResult("applied", "已提交并生效")

    def restore_routes(self, historical, new_version):
        """有意回退也发布递增版本；调用者负责历史来源、授权与依赖校验。"""
        return self.apply({"version": new_version,
                           "routes": dict(historical.routes),
                           "restores_version": historical.version})


async def stream_request(name, store, started, finish, log, chunks):
    snapshot = store.current
    model = snapshot.routes["chat-default"]
    log.append(f"{name} 分片 1：v{snapshot.version} → {model}")
    started.set()
    await finish.wait()
    # 合成内容分片，用事件确定顺序，不依赖墙钟延时或真实模型。
    for _ in range(2, chunks + 1):
        await asyncio.sleep(0)
    log.append(f"{name} 分片 {chunks}：v{snapshot.version} → {model}")
    log.append(f"{name} 完成")
    return snapshot.version


async def demo():
    log = []
    with tempfile.TemporaryDirectory(prefix="llmgw-hot-reload-") as directory:
        file = Path(directory) / "committed_config.json"
        store = await asyncio.to_thread(ConfigStore, file,
            {"version": 1, "routes": {"chat-default": "deepseek-chat"}})
        original = store.current
        a_started, a_finish = asyncio.Event(), asyncio.Event()
        b_started, b_finish = asyncio.Event(), asyncio.Event()
        a = asyncio.create_task(stream_request("长请求 A", store, a_started, a_finish, log, 20))
        await a_started.wait()
        result = await asyncio.to_thread(store.apply,
            {"version": 2, "routes": {"chat-default": "qwen-max", "chat-cheap": "qwen-plus"}})
        log.append(f"发布 v2：{result.message}")
        b = asyncio.create_task(stream_request("新请求 B", store, b_started, b_finish, log, 5))
        await b_started.wait()
        result = await asyncio.to_thread(store.apply,
            {"version": 3, "routes": {"chat-default": "qwen-maxx"}})
        log.append(f"发布无效 v3：{result.message}")
        result = await asyncio.to_thread(store.apply, original.as_dict())
        log.append(f"收到迟到 v1：{result.message}")
        a_finish.set()
        await a
        b_finish.set()
        await b
        # 此时没有其他写者；重新创建存储，模拟进程重新加载已提交文件。
        recovered = await asyncio.to_thread(ConfigStore, file, original.as_dict())
        log.append(f"重新加载：v{recovered.current.version}（没有被引导配置 v1 覆盖）")
        result = await asyncio.to_thread(recovered.restore_routes, original, 4)
        log.append(f"有意回退：发布 v4，恢复 v1 路由；{result.message}")
        log.append(f"最终配置：v{recovered.current.version} → {recovered.current.routes['chat-default']}")
    return log


if __name__ == "__main__":
    print("\n".join(asyncio.run(demo())))
