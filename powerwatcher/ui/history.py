"""History page: browse any day in the last month, one day at a time."""
from __future__ import annotations

import csv
from datetime import datetime, timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import analytics
from ..storage import Day
from . import theme
from .context import AppContext
from .widgets import AppRankList, AreaChart, Card, StackedBar, StatCard

WEEKDAYS = "一二三四五六日"
WINDOW_DAYS = 30


class DayRow(QWidget):
    """One row in the day list: date on the left, cost and usage on the right."""

    def __init__(self, day: Day, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # Clicks must reach the list item, not this widget's children.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(8)

        dt = datetime.strptime(day.day, "%Y-%m-%d")
        left = QVBoxLayout()
        left.setSpacing(0)
        date_label = QLabel(f"{dt.month}月{dt.day}日")
        date_label.setStyleSheet(f"color: {theme.TEXT}; font-size: 13px;")
        week = QLabel(f"周{WEEKDAYS[dt.weekday()]}")
        week.setStyleSheet(f"color: {theme.TEXT_FAINT}; font-size: 10px;")
        left.addWidget(date_label)
        left.addWidget(week)

        right = QVBoxLayout()
        right.setSpacing(0)
        has_data = day.kwh > 0 or day.on_s > 0
        cost = QLabel(f"{day.cost:.2f} 元" if has_data else "无记录")
        cost.setAlignment(Qt.AlignmentFlag.AlignRight)
        cost.setStyleSheet(
            f"color: {theme.ACCENT if has_data else theme.TEXT_FAINT}; font-size: 13px; font-weight: 600;"
        )
        usage = QLabel(f"{day.kwh:.2f} kWh" if has_data else "—")
        usage.setAlignment(Qt.AlignmentFlag.AlignRight)
        usage.setStyleSheet(f"color: {theme.TEXT_FAINT}; font-size: 10px;")
        right.addWidget(cost)
        right.addWidget(usage)

        layout.addLayout(left)
        layout.addStretch(1)
        layout.addLayout(right)


class HistoryPage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._days: list[Day] = []
        self._selected: str | None = None
        self._signature: tuple[str, ...] = ()
        self._build()
        self.reload_days()

    # ------------------------------------------------------------------ ui
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 20, 26, 20)
        root.setSpacing(14)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("记录")
        title.setObjectName("PageTitle")
        self.sub = QLabel("每天单独存档，点左边任意一天看明细")
        self.sub.setObjectName("PageSub")
        titles.addWidget(title)
        titles.addWidget(self.sub)
        head.addLayout(titles)
        head.addStretch(1)
        root.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(12)

        # ---- day list
        list_card = Card()
        list_card.setFixedWidth(268)
        list_layout = QVBoxLayout(list_card)
        list_layout.setContentsMargins(10, 12, 10, 10)
        list_layout.setSpacing(6)
        self.list_title = QLabel("最近 30 天")
        self.list_title.setObjectName("CardTitle")
        self.list_title.setContentsMargins(6, 0, 0, 0)
        list_layout.addWidget(self.list_title)
        self.day_list = QListWidget()
        self.day_list.setFrameShape(QFrame.Shape.NoFrame)
        self.day_list.setVerticalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        self.day_list.currentRowChanged.connect(self._on_row_changed)
        list_layout.addWidget(self.day_list, 1)
        body.addWidget(list_card)

        # ---- detail
        detail = Card()
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(18, 14, 18, 14)
        detail_layout.setSpacing(12)

        top = QHBoxLayout()
        self.day_title = QLabel("—")
        self.day_title.setStyleSheet(f"color: {theme.TEXT}; font-size: 17px; font-weight: 600;")
        self.day_chip = QLabel("")
        self.day_chip.setObjectName("Chip")
        self.export_btn = QPushButton("导出这天 CSV")
        self.export_btn.setObjectName("Ghost")
        self.export_btn.clicked.connect(self._export_day)
        top.addWidget(self.day_title)
        top.addWidget(self.day_chip)
        top.addStretch(1)
        top.addWidget(self.export_btn)
        detail_layout.addLayout(top)

        stats = QHBoxLayout()
        stats.setSpacing(10)
        self.card_cost = StatCard("这天电费", "元", theme.ACCENT)
        self.card_kwh = StatCard("这天用电", "kWh")
        self.card_on = StatCard("开机时长", "小时")
        self.card_active = StatCard("活跃时长", "小时", theme.GREEN)
        for card in (self.card_cost, self.card_kwh, self.card_on, self.card_active):
            card.setMinimumHeight(96)
            stats.addWidget(card, 1)
        detail_layout.addLayout(stats)

        chart_card = Card()
        chart_card.setStyleSheet(f"QFrame#Card {{ background: {theme.CARD_ALT}; }}")
        chart_layout = QVBoxLayout(chart_card)
        chart_layout.setContentsMargins(12, 10, 12, 6)
        chart_layout.setSpacing(2)
        chart_head = QHBoxLayout()
        chart_label = QLabel("功率曲线")
        chart_label.setObjectName("CardTitle")
        self.chart_hint = QLabel("")
        self.chart_hint.setObjectName("CardHint")
        chart_head.addWidget(chart_label)
        chart_head.addStretch(1)
        chart_head.addWidget(self.chart_hint)
        chart_layout.addLayout(chart_head)
        self.chart = AreaChart()
        self.chart.setMinimumHeight(150)
        chart_layout.addWidget(self.chart, 1)
        detail_layout.addWidget(chart_card, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(10)

        split_card = Card()
        split_card.setStyleSheet(f"QFrame#Card {{ background: {theme.CARD_ALT}; }}")
        split_layout = QVBoxLayout(split_card)
        split_layout.setContentsMargins(12, 10, 12, 10)
        split_layout.setSpacing(2)
        split_title = QLabel("峰谷构成")
        split_title.setObjectName("CardTitle")
        split_layout.addWidget(split_title)
        self.split_bar = StackedBar()
        split_layout.addWidget(self.split_bar)
        self.split_hint = QLabel("")
        self.split_hint.setObjectName("CardHint")
        self.split_hint.setWordWrap(True)
        split_layout.addWidget(self.split_hint)
        bottom.addWidget(split_card, 1)

        app_card = Card()
        app_card.setStyleSheet(f"QFrame#Card {{ background: {theme.CARD_ALT}; }}")
        app_layout = QVBoxLayout(app_card)
        app_layout.setContentsMargins(12, 10, 12, 10)
        app_layout.setSpacing(2)
        app_title = QLabel("软件花费")
        app_title.setObjectName("CardTitle")
        app_layout.addWidget(app_title)
        self.app_rank = AppRankList()
        app_layout.addWidget(self.app_rank)
        bottom.addWidget(app_card, 1)

        detail_layout.addLayout(bottom)
        body.addWidget(detail, 1)
        root.addLayout(body, 1)

    # --------------------------------------------------------------- data
    def _window(self) -> tuple[str, str]:
        today = datetime.now()
        start = (today - timedelta(days=WINDOW_DAYS - 1)).strftime("%Y-%m-%d")
        return start, today.strftime("%Y-%m-%d")

    def reload_days(self) -> None:
        start, end = self._window()
        rows = self.ctx.store.days(start, end)
        rows = [d for d in rows if d.on_s > 0 or d.kwh > 0]
        rows.sort(key=lambda d: d.day, reverse=True)
        self._days = rows

        signature = tuple(d.day for d in rows)
        if signature != self._signature:
            self._signature = signature
            keep = self._selected
            self.day_list.blockSignals(True)
            self.day_list.clear()
            for day in rows:
                item = QListWidgetItem()
                widget = DayRow(day)
                item.setSizeHint(widget.sizeHint().expandedTo(widget.minimumSizeHint()))
                self.day_list.addItem(item)
                self.day_list.setItemWidget(item, widget)
            self.day_list.blockSignals(False)
            index = 0
            if keep:
                for i, day in enumerate(rows):
                    if day.day == keep:
                        index = i
                        break
            if rows:
                self.day_list.setCurrentRow(index)

        self.list_title.setText(
            f"最近 {WINDOW_DAYS} 天 · {len(rows)} 天有记录" if rows else "最近 30 天"
        )
        if not rows:
            self._show_empty("还没有记录")

    def _on_row_changed(self, row: int) -> None:
        if row < 0 or row >= len(self._days):
            return
        self._selected = self._days[row].day
        self._refresh_detail(self._days[row])

    def _show_empty(self, text: str) -> None:
        self.day_title.setText("—")
        self.day_chip.setText(text)
        for card, unit in (
            (self.card_cost, "元"),
            (self.card_kwh, "kWh"),
            (self.card_on, "小时"),
            (self.card_active, "小时"),
        ):
            card.set_value("—", unit, "")
        self.chart.set_data([None] * 24, [f"{h}点" for h in range(24)])
        self.split_bar.set_data([])
        self.app_rank.set_data([])
        self.split_hint.setText("")
        self.chart_hint.setText("")

    def _refresh_detail(self, day: Day) -> None:
        dt = datetime.strptime(day.day, "%Y-%m-%d")
        self.day_title.setText(f"{dt.year}年{dt.month}月{dt.day}日 周{WEEKDAYS[dt.weekday()]}")

        if day.kwh <= 0 and day.on_s <= 0:
            self._show_empty("无记录")
            return

        self.day_chip.setText("已存档")
        self.card_cost.set_value(f"{day.cost:.2f}", "元")
        self.card_kwh.set_value(
            f"{day.kwh:.2f}",
            "kWh",
            f"含睡眠待机 {day.standby_kwh:.3f} kWh" if day.standby_kwh > 0.0005 else "",
        )
        self.card_on.set_value(f"{day.on_s / 3600:.1f}", "小时")
        self.card_active.set_value(
            f"{day.active_s / 3600:.1f}",
            "小时",
            analytics.hours_text(day.active_s),
        )

        values = analytics.hourly_watts(self.ctx.store, day.day)
        self.chart.set_data(values, [f"{h}点" for h in range(24)], "W", theme.ACCENT)
        self.chart_hint.setText("24 小时 · 平均功率")

        start = int(dt.timestamp())
        split = analytics.period_split(self.ctx.store, self.ctx.engine, start, start + 86400)
        palette = {"峰": theme.ACCENT, "谷": theme.GREEN, "平": theme.BLUE, "平价": theme.BLUE}
        items = [
            (name, data["kwh"], palette.get(name, theme.PURPLE))
            for name, data in sorted(split.items(), key=lambda kv: -kv[1]["kwh"])
        ]
        self.split_bar.set_data(items)
        total = sum(v for _, v, _ in items)
        if total > 0:
            parts = " · ".join(
                f"{name} {kwh / total * 100:.0f}%" for name, kwh, _ in items
            )
            self.split_hint.setText(parts)
        else:
            self.split_hint.setText("这天没有记录")

        ranking = analytics.app_ranking(self.ctx.store, self.ctx.engine, day.day, top=4)
        total_kwh = sum(k for _, k, _ in ranking)
        self.app_rank.set_data(
            [
                (
                    label,
                    f"{cost:.2f} 元",
                    kwh / total_kwh if total_kwh > 0 else 0.0,
                    theme.SERIES[idx % len(theme.SERIES)],
                )
                for idx, (label, kwh, cost) in enumerate(ranking)
            ]
        )

    def refresh(self) -> None:
        """Called by the main window while this page is visible."""
        self.reload_days()
        if self._selected:
            for day in self._days:
                if day.day == self._selected:
                    self._refresh_detail(day)
                    break

    # ------------------------------------------------------------- export
    def _export_day(self) -> None:
        if not self._selected:
            return
        default = f"电费明细_{self._selected}.csv"
        path, _ = QFileDialog.getSaveFileName(self, "导出这天的明细", default, "CSV (*.csv)")
        if not path:
            return
        dt = datetime.strptime(self._selected, "%Y-%m-%d")
        rows = self.ctx.store.day_minutes(self._selected)
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(["时间", "墙插功率W", "用电kWh", "CPU%", "显卡W", "前台软件"])
            for row in rows:
                writer.writerow(
                    [
                        datetime.fromtimestamp(row.ts).strftime("%H:%M"),
                        round(row.wall_w, 1),
                        round(row.kwh, 4),
                        round(row.cpu_pct, 1),
                        round(row.gpu_w, 1),
                        row.app or "",
                    ]
                )
        self.day_chip.setText(f"已导出 → {dt.month}月{dt.day}日明细")
