# -*- coding: utf-8 -*-
"""draw_architecture.py — 生成技术架构图 / 功能架构图（11/7；零 token）"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "architecture"
OUT.mkdir(parents=True, exist_ok=True)
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Arial Unicode MS"]
plt.rcParams["axes.unicode_minus"] = False

BG = "#15171c"; FG = "#d7dae0"; MUTE = "#8b93a1"; LINE = "#30343d"
BLUE = "#3b82f6"; GREEN = "#22c55e"; ORANGE = "#f59e0b"; PURPLE = "#a78bfa"; RED = "#ef4444"


def box(ax, x, y, w, h, title, sub="", color=BLUE, fs=11):
    p = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.08",
                       linewidth=1.4, edgecolor=color, facecolor="#1c1f26")
    ax.add_patch(p)
    ax.text(x + w / 2, y + h * 0.62, title, ha="center", va="center", color=FG, fontsize=fs, weight="bold")
    if sub:
        ax.text(x + w / 2, y + h * 0.26, sub, ha="center", va="center", color=MUTE, fontsize=fs - 2)


def arrow(ax, xy1, xy2, color=MUTE, style="-|>", lw=1.2, rad=0.0):
    ax.add_patch(FancyArrowPatch(xy1, xy2, arrowstyle=style, mutation_scale=12, color=color,
                                 linewidth=lw, connectionstyle=f"arc3,rad={rad}"))


def tech():
    fig, ax = plt.subplots(figsize=(16, 10), facecolor=BG)
    ax.set_facecolor(BG); ax.axis("off"); ax.set_xlim(0, 16); ax.set_ylim(0, 10)
    ax.text(0.4, 9.55, "技术架构 · scripts（业务能力 → 技术能力）", color=FG, fontsize=17, weight="bold")
    ax.text(0.4, 9.15, "API → Services → Engine → Ontology/Utils；Legacy 不参与运行",
            color=MUTE, fontsize=10)

    box(ax, 0.5, 7.9, 5.0, 0.85, "外部调用方", "Java Handler / Quartz / Cron / Claude / CLI", ORANGE, 11)
    box(ax, 6.0, 7.9, 4.6, 0.85, "api/", "tools.yaml + cli.py：26 个工具，模型只看清单", BLUE, 12)
    arrow(ax, (5.5, 8.32), (6.0, 8.32), ORANGE)

    ax.text(0.5, 7.55, "services/ 业务域（高内聚）", color=FG, fontsize=12, weight="bold")
    svc = [("market", "行情/盘口/指数"), ("lhb", "龙虎榜/席位"), ("mentor", "导师/账本/样本"),
           ("document", "md/cls/发哥/B站"), ("theme", "题材/板块/拓扑"), ("liveline", "信号/聚焦/咨询"),
           ("paperline", "唯一 paper 线"), ("trade", "委托/成交/持仓"), ("review", "复盘/核销/卡片"),
           ("kline", "K线/形状/预测")]
    x = 0.35
    w = 1.44
    for name, sub in svc:
        box(ax, x, 6.3, w, 0.9, name, sub, GREEN, 9)
        x += w + 0.04

    arrow(ax, (8.3, 7.9), (8.0, 7.2), BLUE, lw=1.4)
    ax.text(8.45, 7.55, "调用", color=BLUE, fontsize=9)
    arrow(ax, (8.0, 6.3), (8.0, 5.6), GREEN, lw=1.4)
    ax.text(8.15, 5.95, "调用", color=GREEN, fontsize=9)
    ax.text(0.5, 5.95, "engine/ 可复用框架（怎么跑）", color=FG, fontsize=12, weight="bold")
    eng = [("collect", "job spec/限频/sink/adapter 接口"),
           ("query", "as-of 查询/证据链"), ("decide", "regime→skill 路由/chain"),
           ("review", "核销/记分卡/归因")]
    x = 0.5
    for name, sub in eng:
        box(ax, x, 4.7, 2.35, 0.9, name, sub, ORANGE, 10)
        x += 2.5

    box(ax, 0.5, 3.2, 7.0, 0.95, "ontology/ 语义层 + ledger", "entity / edge / valid_from-valid_to / recorded_at / source_id / 冲突 / decision 账本", PURPLE, 11)
    box(ax, 8.0, 3.2, 7.0, 0.95, "utils/ + config/", "paths / notify / db / http / lock / 限频 / 预算", MUTE, 12)
    arrow(ax, (4.0, 4.7), (4.0, 4.15), PURPLE)
    arrow(ax, (11.5, 4.7), (11.5, 4.15), MUTE)

    box(ax, 0.5, 1.65, 7.0, 0.95, "数据底座（证据层）", "downloads/market · lhb · tzzb · cls · bilibili · md · MySQL", BLUE, 11)
    box(ax, 8.0, 1.65, 7.0, 0.95, "legacy/ + tools/", "旧 chain/test/一次性工具/提醒（不被 import）", RED, 11)
    arrow(ax, (4.0, 3.2), (4.0, 2.6), BLUE, style="<|-|>")
    arrow(ax, (11.5, 3.2), (11.5, 2.6), RED, style="<|-|>")

    ax.text(0.5, 0.9, "依赖规则：api → services → engine → ontology/utils；services 之间只走公开 service；legacy/tools 不被任何层 import。",
            color=MUTE, fontsize=9)
    ax.text(0.5, 0.5, "模型调用：api/tools.yaml（name / input / output / as_of / 权限 / 幂等）→ services.registry → engine.runner → 旧脚本/新 worker。",
            color=MUTE, fontsize=9)
    fig.savefig(OUT / "tech_arch_20261107.png", dpi=170, facecolor=BG, bbox_inches="tight")
    plt.close(fig)


def func():
    fig, ax = plt.subplots(figsize=(16, 9), facecolor=BG)
    ax.set_facecolor(BG); ax.axis("off"); ax.set_xlim(0, 16); ax.set_ylim(0, 9)
    ax.text(0.4, 8.55, "功能架构 · 数据→语义→时间→来源/冲突→模型→agent→工具→验证→反馈→人工复核",
            color=FG, fontsize=15, weight="bold")
    ax.text(0.4, 8.15, "自上而下确定闭环；自下而上搭建能力", color=MUTE, fontsize=10)

    stages = [
        ("数据接入", "Collect", "盘口/日线/新闻"),
        ("语义", "Ontology", "实体/关系/题材"),
        ("时间", "as-of", "available_at"),
        ("来源/冲突", "Lineage", "source_id/冲突"),
        ("模型", "Workers", "LLM/ASR/VLM"),
        ("Agent", "Decide", "路由/chain"),
        ("工具", "API", "tools.yaml"),
        ("验证", "Review", "核销/记分"),
        ("反馈", "Learn", "样本/权重"),
        ("人工复核", "Cards", "卡片/回看"),
    ]
    x = 0.35; w = 1.48; gap = 0.08
    for i, (title, sub, desc) in enumerate(stages):
        color = [BLUE, PURPLE, ORANGE, RED, GREEN, BLUE, ORANGE, GREEN, PURPLE, RED][i]
        box(ax, x, 5.9, w, 1.35, title, sub, color, 9)
        ax.text(x + w / 2, 5.52, desc, ha="center", va="top", color=MUTE, fontsize=7.2)
        if i < len(stages) - 1:
            arrow(ax, (x + w, 6.55), (x + w + gap, 6.55), color)
        x += w + gap

    # feedback loop
    arrow(ax, (14.9, 5.9), (14.9, 3.2), PURPLE, rad=0.0)
    arrow(ax, (14.9, 3.2), (7.4, 3.2), PURPLE)
    arrow(ax, (7.4, 3.2), (7.4, 5.9), PURPLE)
    ax.text(11.0, 3.45, "核销结果回灌：路由权重 / 选人 / 规则降级", color=PURPLE, fontsize=9)
    arrow(ax, (0.9, 5.9), (0.9, 3.2), RED)
    ax.text(1.05, 3.9, "人工复核退回 / 补充材料", color=RED, fontsize=8.5, rotation=90)
    arrow(ax, (0.9, 3.2), (7.2, 3.2), RED)

    box(ax, 0.4, 1.0, 7.4, 1.2, "证据/数据层", "downloads（原始）→ results（运行时）→ ontology/samples（派生）", BLUE, 10)
    box(ax, 8.2, 1.0, 7.3, 1.2, "人工层", "微信推送 / 核对卡 / replay_viewer / 你的成交与自述", RED, 10)
    arrow(ax, (4.1, 2.2), (4.1, 5.9), BLUE, lw=0.8, rad=0.0)
    arrow(ax, (11.8, 2.2), (11.8, 5.9), RED, lw=0.8, rad=0.0)
    ax.text(0.4, 0.55, "闭环缺口（当前）：语义层 DB 未完成、时间/冲突未贯穿全部派生数据、工具清单刚建、验证只到单模型/单步、反馈未回灌路由、人工复核未绑 decision_id。",
            color=MUTE, fontsize=9)
    fig.savefig(OUT / "func_arch_20261107.png", dpi=170, facecolor=BG, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    tech(); func()
    print("→", OUT / "tech_arch_20261107.png")
    print("→", OUT / "func_arch_20261107.png")
