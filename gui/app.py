import logging
import sys

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from gui.errors import install_excepthook
from gui.log_panel import install_log_handler
from gui.main_window import APP_TITLE, MainWindow
from gui.preferences import (
    DEFAULT_HASH_BACKEND,
    activate_hash_backend,
    env_hash_backend,
    hash_backend_setting,
    restore_last_setting,
)
from utils.logging_utils import configure_logging


logger = logging.getLogger(__name__)


def self_check() -> int:
    """不打开窗口，检查打包后的程序能否找到来源、模板和外部文件。用法：hxv4_unhash_tools --self-check"""
    from core.hashing import get_path_hash
    from core.pipeline import APP_DIR
    from core.project import list_templates
    from core.tools import check_environment
    from plaintext_providers import get_all_providers

    configure_logging()
    problems = []
    activate_hash_backend(env_hash_backend() or DEFAULT_HASH_BACKEND)
    providers = get_all_providers()
    templates = list_templates()
    logger.info(f"程序目录：{APP_DIR}")
    logger.info(f"来源 {len(providers)} 个，模板 {len(templates)} 个")
    if not providers:
        problems.append("没有找到任何来源模块")
    if not templates:
        problems.append("没有找到项目模板")
    if get_path_hash("bgm/") != "A842A3C482DC5E81":  # 与公开的 HxNames 一致
        problems.append("路径哈希结果不正确")
    for check in check_environment(APP_DIR):
        logger.info(f"{'✓' if check.ok else '✗'} {check.name}：{check.detail}")
    for problem in problems:
        logger.error(problem)
    logger.info("自检通过" if not problems else "自检失败")
    return 1 if problems else 0


def run() -> int:
    configure_logging()
    log_handler = install_log_handler()
    app = QApplication(sys.argv)
    app.setOrganizationName("hxv4_unhash_tools")
    app.setApplicationName(APP_TITLE)
    install_excepthook()

    settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "hxv4_unhash_tools", "gui")
    wanted = env_hash_backend() or hash_backend_setting(settings)
    try:
        backend = activate_hash_backend(wanted)
    except Exception as error:  # 环境变量写错、DLL 无法加载等
        logger.error(f"哈希后端 {wanted} 加载失败，改用 {DEFAULT_HASH_BACKEND}：{error}")
        QMessageBox.warning(
            None, "无法加载哈希后端", f"{wanted} 后端加载失败，已改用 {DEFAULT_HASH_BACKEND} 后端：\n{error}"
        )
        backend = activate_hash_backend(DEFAULT_HASH_BACKEND)

    window = MainWindow(hash_backend_name=backend.name, settings=settings, log_handler=log_handler)
    if restore_last_setting(settings):
        window.restore_last_project()
    window.show()
    return app.exec()
