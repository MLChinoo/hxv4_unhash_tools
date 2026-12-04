"""
明文来源（provider）注册表。

每个 provider 是一个形如 ``collect(self: PlainDict, **params)`` 的函数，向
``self.pathname_plaintexts`` / ``self.filename_plaintexts`` 添加候选明文。
通过 ``@register(...)`` 注册，并附带供界面使用的元数据。
"""
import importlib
import inspect
import pkgutil
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


Provider = Callable[..., Any]

# 参数类型，由参数名和默认值推断，决定界面上使用哪种控件
PARAM_KIND_FILE = "file"          # 以 _filepath 结尾
PARAM_KIND_DIR = "dir"            # 以 _dir 结尾
PARAM_KIND_DIRS = "dirs"          # 以 _dirs 结尾，目录列表
PARAM_KIND_ENCODING = "encoding"  # file_encoding
PARAM_KIND_BOOL = "bool"          # 默认值为 bool
PARAM_KIND_TEXT = "text"          # 其余


@dataclass(frozen=True)
class ProviderParam:
    name: str
    kind: str
    required: bool
    default: Any = None


@dataclass(frozen=True)
class ProviderInfo:
    name: str
    function: Provider
    # 建议在第几轮运行；None 表示每一轮都在最后运行（如 duplicate_lower）
    default_round: int | None
    # 依赖哪些 provider 先运行并完成重命名后，本 provider 的输入文件才会出现
    requires: tuple[str, ...] = ()
    params: tuple[ProviderParam, ...] = field(default=())

    @property
    def description(self) -> str:
        module = inspect.getmodule(self.function)
        return inspect.cleandoc(module.__doc__ or "") if module else ""

    @property
    def summary(self) -> str:
        return self.description.splitlines()[0] if self.description else ""

    def param(self, name: str) -> ProviderParam | None:
        return next((p for p in self.params if p.name == name), None)


_loaded = False
_providers: dict[str, ProviderInfo] = {}


def _param_kind(name: str, default: Any) -> str:
    if name.endswith("_filepath"):
        return PARAM_KIND_FILE
    if name.endswith("_dirs"):
        return PARAM_KIND_DIRS
    if name.endswith("_dir"):
        return PARAM_KIND_DIR
    if name == "file_encoding":
        return PARAM_KIND_ENCODING
    if isinstance(default, bool):
        return PARAM_KIND_BOOL
    return PARAM_KIND_TEXT


def _inspect_params(provider: Provider) -> tuple[ProviderParam, ...]:
    params = list(inspect.signature(provider).parameters.values())[1:]  # 跳过 self
    result = []
    for param in params:
        if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            raise ValueError(f"Provider {provider.__module__} 不支持 *args / **kwargs 参数")
        required = param.default is inspect.Parameter.empty
        default = None if required else param.default
        result.append(ProviderParam(param.name, _param_kind(param.name, default), required, default))
    return tuple(result)


def register(
    function: Provider | None = None,
    *,
    name: str | None = None,
    round: int | None = 1,
    requires: tuple[str, ...] | list[str] = (),
):
    """注册 provider。

    :param name: 对外名称，默认为函数名
    :param round: 建议运行的轮次；None 表示每轮最后运行
    :param requires: 前置 provider 名称
    """

    def decorator(provider: Provider) -> Provider:
        provider_name = name or provider.__name__
        if not provider_name.isidentifier():
            raise ValueError(f"非法 Provider 名称：{provider_name}")
        if provider_name in _providers:
            previous = _providers[provider_name].function
            raise ValueError(
                f"Provider 重复注册：{provider_name}\n"
                f"已有：{previous.__module__}.{previous.__name__}\n"
                f"新增：{provider.__module__}.{provider.__name__}"
            )
        _providers[provider_name] = ProviderInfo(
            name=provider_name,
            function=provider,
            default_round=round,
            requires=tuple(requires),
            params=_inspect_params(provider),
        )
        return provider

    if function is None:
        return decorator
    return decorator(function)


def get_provider(name: str) -> ProviderInfo | None:
    load_all_providers()
    return _providers.get(name)


def get_all_providers() -> dict[str, ProviderInfo]:
    load_all_providers()
    return _providers.copy()


def load_all_providers() -> None:
    """Import every provider module once so its decorator can register it."""
    global _loaded
    if _loaded:
        return
    _loaded = True

    for module_info in pkgutil.iter_modules(__path__):
        module_name = module_info.name
        if module_name.startswith("_"):
            continue
        importlib.import_module(f"{__name__}.{module_name}")
