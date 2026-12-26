# -*- coding: utf-8 -*-
"""可选 OCR 基础能力（rapidocr_onnxruntime 懒加载）。

部分自绘 H5 页面（如快手「投币瓜分百亿金币」的弹窗）文字不进入无障碍树，
需要 OCR 提供「文案 + 屏幕坐标」。本模块只封装引擎加载与结果归一化，
未安装依赖时 ``default_ocr_engine()`` 返回 ``None``，由调用方决定降级策略，
不在此处抛出导入错误。
"""
from __future__ import annotations

import importlib.util
import logging
from dataclasses import dataclass

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class OcrLine:
    """一行 OCR 文本及其包围盒 ``(x1, y1, x2, y2)``。"""

    text: str
    bounds: tuple[int, int, int, int]
    score: float = 1.0

    @property
    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.bounds
        return (x1 + x2) // 2, (y1 + y2) // 2

    @property
    def width(self) -> int:
        return max(0, self.bounds[2] - self.bounds[0])

    @property
    def height(self) -> int:
        return max(0, self.bounds[3] - self.bounds[1])


class RapidOcrEngine:
    """``rapidocr_onnxruntime`` 懒加载封装，``recognize(image) -> list[OcrLine]``。"""

    def __init__(self):
        self._engine = None

    def _load(self):
        if self._engine is None:
            from rapidocr_onnxruntime import RapidOCR
            self._engine = RapidOCR()
        return self._engine

    def recognize(self, image) -> list[OcrLine]:
        import numpy as np
        engine = self._load()
        result = engine(np.asarray(image.convert("RGB")))
        items = result[0] if isinstance(result, tuple) else result
        lines: list[OcrLine] = []
        for item in items or ():
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            box, text = item[0], item[1]
            score = item[2] if len(item) > 2 else 1.0
            try:
                score_f = float(score)
            except (TypeError, ValueError):
                score_f = 1.0
            if not text or not box:
                continue
            xs = [point[0] for point in box]
            ys = [point[1] for point in box]
            bounds = (int(min(xs)), int(min(ys)),
                      int(max(xs)), int(max(ys)))
            if bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
                continue
            lines.append(OcrLine(str(text).strip(), bounds, score_f))
        return lines


_SHARED_ENGINE: RapidOcrEngine | None = None


def default_ocr_engine() -> RapidOcrEngine | None:
    """返回进程内共享的 OCR 引擎；未安装依赖时返回 ``None``。"""
    global _SHARED_ENGINE
    if importlib.util.find_spec("rapidocr_onnxruntime") is None:
        return None
    if _SHARED_ENGINE is None:
        try:
            _SHARED_ENGINE = RapidOcrEngine()
        except Exception as e:  # pragma: no cover - 环境相关
            log.warning("初始化 OCR 引擎失败: %s", e)
            return None
    return _SHARED_ENGINE
