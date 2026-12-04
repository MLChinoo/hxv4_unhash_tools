"""在后台线程中运行流水线，并把进度转成 Qt 信号。

界面只通过这里启动预览和执行：
- start_preview(project, round_no)：收集 → 哈希 → 计划，不写任何文件；
- start_apply(result)：保存 HxNames 并按预览得到的计划重命名。

同一时间只运行一个任务。取消是协作式的：在步骤之间、计划和执行的循环中检查。
如果以后需要强制中止（例如某个 provider 长时间不返回），可以把这里换成多进程实现，接口不变。
"""
from __future__ import annotations

import logging
import threading
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal

from core.pipeline import Cancelled, ExecuteResult, Observer, RoundResult, StepResult, apply_round, run_round
from core.history import HistoryEntry, append_history
from core.project import Project, Step
from core.scan import scan_stats


logger = logging.getLogger(__name__)


STAGE_LABELS = {
    "collect": "收集明文",
    "hash": "计算哈希",
    "plan": "生成重命名计划",
    "execute": "重命名",
}


class _SignalObserver(Observer):
    def __init__(self, runner: PipelineRunner):
        self._runner = runner

    def stage_started(self, stage: str) -> None:
        self._runner.stageChanged.emit(stage)

    def step_started(self, index: int, total: int, step: Step) -> None:
        self._runner.stepStarted.emit(index, total, step.provider)

    def step_finished(self, index: int, total: int, step: Step, result: StepResult) -> None:
        self._runner.stepFinished.emit(index, total, result)

    def progress(self, stage: str, done: int, total: int) -> None:
        self._runner.progress.emit(stage, done, total)


class _Job(QThread):
    def __init__(self, target, parent=None):
        super().__init__(parent)
        self._target = target

    def run(self) -> None:
        self._target()


class PipelineRunner(QObject):
    # 任务类型："preview" 或 "apply"
    started = Signal(str)
    stageChanged = Signal(str)
    stepStarted = Signal(int, int, str)
    stepFinished = Signal(int, int, object)       # StepResult
    progress = Signal(str, int, int)
    previewFinished = Signal(object)              # RoundResult
    applyFinished = Signal(object, object)        # RoundResult, ExecuteResult
    cancelled = Signal(str)
    failed = Signal(str, str)                     # 任务类型, 错误信息
    # 任务结束（无论成功、失败或取消）
    stopped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._job: _Job | None = None
        self._cancel = threading.Event()
        self._kind = ""
        # 由界面线程维护：从 start 到 stopped 信号被处理为止都算「运行中」，
        # 避免线程刚结束、结果信号还没送达时界面状态不一致
        self._running = False
        self.stopped.connect(self._on_stopped)

    @property
    def is_running(self) -> bool:
        return self._running

    def _on_stopped(self, _kind: str) -> None:
        self._running = False

    def cancel(self) -> None:
        self._cancel.set()

    def wait(self, msecs: int = -1) -> bool:
        if self._job is None:
            return True
        finished = self._job.wait() if msecs < 0 else self._job.wait(msecs)
        if finished:
            self._running = False
        return finished

    def start_preview(self, project: Project, round_no: int) -> None:
        # 在线程中使用快照，界面可以继续编辑项目而不互相干扰
        snapshot = Project.from_json(project.to_json(), path=project.path)

        def work():
            result = run_round(snapshot, round_no, dry_run=True, observer=self._observer, is_cancelled=self._cancel.is_set)
            self.previewFinished.emit(result)

        self._start("preview", work)

    def start_apply(self, result: RoundResult, history_path: Path | None = None) -> None:
        """执行预览结果；给出 history_path 时，完成后重新统计进度并记入运行历史。"""

        def work():
            executed: ExecuteResult = apply_round(result, observer=self._observer, is_cancelled=self._cancel.is_set)
            if history_path is not None:
                try:
                    stats = scan_stats(result.plan.rename_dir)
                    append_history(history_path, HistoryEntry.now(
                        round_no=result.round_no,
                        added_hashes=result.added.total,
                        renamed_files=executed.renamed_files,
                        renamed_dirs=executed.renamed_dirs,
                        errors=len(executed.errors),
                        cancelled=executed.cancelled,
                        stats=stats,
                    ))
                    logger.info(f"还原进度：{stats.overall_ratio:.2%}（文件 {stats.restored_files}/{stats.total_files}）")
                except OSError as error:
                    logger.warning(f"运行历史保存失败：{error}")
            self.applyFinished.emit(result, executed)

        self._start("apply", work)

    def _start(self, kind: str, work) -> None:
        if self.is_running:
            raise RuntimeError("已有任务在运行")
        self._cancel.clear()
        self._kind = kind
        self._observer = _SignalObserver(self)

        def guarded():
            try:
                work()
            except Cancelled:
                self.cancelled.emit(kind)
            except Exception as error:
                self.failed.emit(kind, f"{type(error).__name__}: {error}\n\n{traceback.format_exc()}")
            finally:
                self.stopped.emit(kind)

        self._job = _Job(guarded, self)
        self._running = True
        self._job.start()
        self.started.emit(kind)
