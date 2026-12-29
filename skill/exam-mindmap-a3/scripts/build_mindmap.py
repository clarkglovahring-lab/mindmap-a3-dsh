# -*- coding: utf-8 -*-
"""
A3 横版三层背诵思维导图 · 通用生成引擎（exam-mindmap-a3）
=========================================================
特点：
- 中央深蓝根框 + 左右均衡发散 + 一题一色 + 同色三次贝塞尔曲线连线
- 严格三层：L1 题号主题（实色白字）→ L2 核心大点（浅彩底深字）→ L3 紧跟的具体含义（白底小长条）
- 真上下标渲染（H_L、v_{SG}、m^2 等自动缩小并偏移基线，不露出 _ 或 ^）
- 专业术语保护 + 词边界 DP 断行（不带多余横杠、不出单字孤行、不乱拆专业词）
- 自动按题量拆页与字号缩放，左右分栏高度均衡，自带全套几何/字形/洁净度审计

依赖：pip install pymupdf
运行：
    python scripts/build_mindmap.py --data my_data.json --out-dir ./output

也可作为模块导入，调用 build_from_dict(data_dict, out_dir, font_path=None, bold_font_path=None)。
"""
import argparse
import functools
import json
import math
import re
import sys
from pathlib import Path

try:
    import fitz
except ImportError:
    raise SystemExit('缺少依赖 PyMuPDF，请先执行：pip install pymupdf')

# ---------------- 页面常量（A3 横版 420 x 297 mm） ----------------
PT = 72.0 / 25.4
PW_MM, PH_MM = 420.0, 297.0
PW_PT, PH_PT = PW_MM * PT, PH_MM * PT

ROOT_W = 32.0
CX = PW_MM / 2.0
Y_TOP = 28.0
Y_BOT = 285.5
MAX_SIDE_H = Y_BOT - Y_TOP

PALETTE = [
    '#2563EB', '#EA580C', '#16A34A', '#9333EA', '#DC2626', '#0D9488',
    '#D97706', '#4F46E5', '#DB2777', '#0891B2', '#65A30D', '#7C3AED',
    '#B45309', '#0284C7', '#15803D', '#C026D3', '#475569', '#BE123C',
]

TOKEN_RE = re.compile(r'（[^（）]*）|[A-Za-z0-9_.+=/%°²³-]+|\s+|.', flags=re.S)
SUB_SUP_RE = re.compile(r'_{([^}]+)}|_([A-Za-z0-9]+)|\^\{([^}]+)\}|\^([0-9.]+)')
SUB_SCALE = 0.74
SUP_SCALE = 0.70

OPEN_END = '（【《“‘'
CLOSE_START = '），。；、：？！）》”’]'
DASH_CHARS = '—–-/~_^'

# ---------------- 字体自动探测与配置（跨 Windows / Linux / macOS） ----------------
FONTS_REG_CANDIDATES = [
    r'C:\Windows\Fonts\msyh.ttc',
    r'C:\Windows\Fonts\simhei.ttf',
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf',
    '/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
    '/System/Library/Fonts/PingFang.ttc',
]
FONTS_BOLD_CANDIDATES = [
    r'C:\Windows\Fonts\msyhbd.ttc',
    r'C:\Windows\Fonts\simhei.ttf',
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',
    '/usr/share/fonts/opentype/noto/NotoSansCJKsc-Bold.otf',
    '/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc',
    '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
    '/System/Library/Fonts/PingFang.ttc',
]

FONT_PATH_REG = None
FONT_PATH_BOLD = None
F_REG = None
F_BOLD = None


def configure_fonts(reg_path=None, bold_path=None):
    global FONT_PATH_REG, FONT_PATH_BOLD, F_REG, F_BOLD
    candidates_r = ([reg_path] if reg_path else []) + FONTS_REG_CANDIDATES
    candidates_b = ([bold_path] if bold_path else []) + FONTS_BOLD_CANDIDATES + candidates_r
    reg = next((p for p in candidates_r if p and Path(p).is_file()), None)
    bold = next((p for p in candidates_b if p and Path(p).is_file()), None)
    if not reg:
        raise SystemExit(
            '未自动找到可用中文字体！请安装微软雅黑或 Noto Sans CJK，或用 --font 指定中文字体文件路径（.ttf/.ttc/.otf）。'
        )
    if not bold:
        bold = reg
    FONT_PATH_REG, FONT_PATH_BOLD = reg, bold
    F_REG = fitz.Font(fontfile=reg)
    F_BOLD = fitz.Font(fontfile=bold)
    # 字体改变后清空依赖测宽的缓存
    if 'text_w_mm' in globals():
        text_w_mm.cache_clear()
    if 'wrap_text' in globals():
        wrap_text.cache_clear()
    print(f'使用常规字体: {reg}')
    print(f'使用粗体字体: {bold}')


# ---------------- 上下标解析与真宽度测量 ----------------
@functools.lru_cache(maxsize=None)
def parse_sub_sup(text):
    """把 H_L、v_{SG}、m^2、^{0.25} 解析为 [(片段, 'n'/'sub'/'sup'), ...]。"""
    segs = []
    pos = 0
    for m in SUB_SUP_RE.finditer(text):
        if m.start() > pos:
            segs.append((text[pos:m.start()], 'n'))
        if m.group(1) is not None:
            segs.append((m.group(1), 'sub'))
        elif m.group(2) is not None:
            segs.append((m.group(2), 'sub'))
        elif m.group(3) is not None:
            segs.append((m.group(3), 'sup'))
        else:
            segs.append((m.group(4), 'sup'))
        pos = m.end()
    if pos < len(text):
        segs.append((text[pos:], 'n'))
    return segs


# ---------------- 学科术语库（支持通过 JSON 的 meta.terms 动态扩充） ----------------
BASE_TERMS_RAW = r'''
核心概念 基本原理 基本特征 主要特点 影响因素 作用机理 形成机理 实施步骤 基本步骤 操作流程
应用条件 适用条件 注意事项 常见类型 基本分类 典型代表 评价指标 计算方法 适用范围 内在逻辑
现实基础 理论依据 实践路径 保障措施 目标导向 基本原则 发展历程 主要表现 根本原因 直接原因
本质属性 基本规律 一般规律 主要矛盾 核心要素 关键环节 总体思路 基本要求 重点任务 重大原则
具体含义 主要内容 重要特征 显著优势 重要作用 实践要求 科学内涵 价值意义 地位作用 判断标准
'''
TERMS_RAW = BASE_TERMS_RAW
TERMS_SET = set()
TERMS = []
TERMS_BY_FIRST = {}


def rebuild_terms(extra_terms=None):
    global TERMS_RAW, TERMS_SET, TERMS, TERMS_BY_FIRST
    extra_str = ' '.join(t.strip() for t in (extra_terms or []) if t and t.strip())
    TERMS_RAW = BASE_TERMS_RAW + ('\n' + extra_str if extra_str else '')
    TERMS_SET = {w for w in TERMS_RAW.split() if w and len(w) >= 2}
    TERMS = sorted({w for w in TERMS_RAW.split() if w}, key=lambda x: (-len(x), x))
    TERMS_BY_FIRST = {}
    for w in TERMS:
        TERMS_BY_FIRST.setdefault(w[0], []).append(w)
    # 词表变化后清空断行与词区间缓存
    if 'find_term_spans' in globals():
        find_term_spans.cache_clear()
    if 'wrap_text' in globals():
        wrap_text.cache_clear()


# ================= 核心排版与绘图引擎（下方为保真核心函数） =================
def pt(v_mm):
    return v_mm * PT



def mm(v_pt):
    return v_pt / PT



def rgb(h):
    return (int(h[1:3], 16) / 255.0, int(h[3:5], 16) / 255.0, int(h[5:7], 16) / 255.0)



def hex_mix(h1, h2, t):
    a = [int(h1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(h2[i:i + 2], 16) for i in (1, 3, 5)]
    c = [round(a[i] * (1 - t) + b[i] * t) for i in range(3)]
    return '#%02X%02X%02X' % tuple(c)



@functools.lru_cache(maxsize=None)
def text_w_mm(s, font_size_mm, bold=False):
    if not s:
        return 0.0
    f = F_BOLD if bold else F_REG
    total_pt = 0.0
    for seg, mode in parse_sub_sup(s):
        if not seg:
            continue
        fs = font_size_mm * (SUB_SCALE if mode == 'sub' else SUP_SCALE if mode == 'sup' else 1.0)
        total_pt += f.text_length(seg, fontsize=pt(fs))
    return mm(total_pt)



def wrap_simple(text, max_w_mm, font_size_mm, bold=False):
    raw_tokens = TOKEN_RE.findall(text)
    tokens = []
    for tok in raw_tokens:
        if text_w_mm(tok, font_size_mm, bold) > max_w_mm and len(tok) > 1 and not tok.isspace():
            # 超长单 token 按字符拆开，保证绝不超宽
            tokens.extend(list(tok))
        else:
            tokens.append(tok)
    lines = []
    cur = ''
    for tok in tokens:
        cand = cur + tok
        if cur and text_w_mm(cand, font_size_mm, bold) > max_w_mm:
            if tok.strip() and tok in '，。；、：）】》”’！？':
                lines.append(cur.rstrip())
                cur = tok
            else:
                lines.append(cur.rstrip())
                cur = tok.lstrip() if tok.isspace() else tok
        else:
            cur = cand
    if cur.strip() or not lines:
        lines.append(cur.rstrip())
    return lines



def tokenize_for_wrap(text, max_w_mm, font_size_mm, bold):
    """先保护术语、括号组、下标整体、连接词 XX—YY 为完整 token；超宽长块拆为安全子块。"""
    n_text = len(text)
    raw = []
    i = 0
    while i < n_text:
        # 1. 括号词组整体
        if text[i] == '（':
            close = text.find('）', i + 1)
            if close != -1:
                cand = text[i:close + 1]
                if text_w_mm(cand, font_size_mm, bold) <= max_w_mm:
                    raw.append(cand)
                    i = close + 1
                    continue
        # 2. 含连接号 — 的连续复合词/并列组合链整体（如 输入—输出、定性—定量分析，绝不拆在 — 处）
        m_dash = re.match(r'[\u4e00-\u9fffA-Za-z0-9]{1,6}(?:—[\u4e00-\u9fffA-Za-z0-9]{1,6})+', text[i:])
        if m_dash:
            cand = m_dash.group(0)
            if text_w_mm(cand, font_size_mm, bold) <= max_w_mm:
                raw.append(cand)
                i += len(cand)
                continue
        # 3. 专业术语最长匹配（且自身可放入单行）
        matched_term = None
        if text[i] in TERMS_BY_FIRST:
            for w in TERMS_BY_FIRST[text[i]]:
                if text.startswith(w, i):
                    if text_w_mm(w, font_size_mm, bold) <= max_w_mm:
                        matched_term = w
                        break
        if matched_term:
            raw.append(matched_term)
            i += len(matched_term)
            continue
        # 4. 下标/上标整体 token（如 v_SG、Q_{稀}、v_m²）
        m_sup_tok = re.match(r'[A-Za-z0-9.)\]]\^(?:\{[^}]+\}|[0-9.]+)', text[i:])
        if m_sup_tok:
            raw.append(m_sup_tok.group(0))
            i += m_sup_tok.end()
            continue
        m_sub = re.match(r'(?:[A-Za-z0-9.+=/%°²³^-]+|[\u0370-\u03ff])?_(?:\{[^}]+\}|[A-Za-z0-9]+)(?:[²³]|\^\{[^}]+\}|\^[0-9.]+)?', text[i:])
        if m_sub:
            raw.append(m_sub.group(0))
            i += m_sub.end()
            continue
        # 5. 连续英文数字/符号串、希腊字母串、空白、单字
        m_tok = re.match(r'[A-Za-z0-9.+=/%°²³^-]+|[\u0370-\u03ff]+|\s+|.', text[i:], flags=re.S)
        raw.append(m_tok.group(0))
        i += m_tok.end()

    # 对仍超过单行宽度的非下标 token 做安全拆分（下标 token 不拆散）
    tokens = []
    for tok in raw:
        if tok and not tok.isspace() and '_' not in tok and '^' not in tok:
            if text_w_mm(tok, font_size_mm, bold) > max_w_mm:
                tokens.extend(list(tok))
                continue
        tokens.append(tok)
    while tokens and tokens[0].isspace():
        tokens.pop(0)
    while tokens and tokens[-1].isspace():
        tokens.pop()
    return tokens



@functools.lru_cache(maxsize=None)
def find_term_spans(text, min_len):
    """返回 (词长下限) 对应所有 >=min_len 词的区间列表，供切点判据缓存复用。"""
    spans3 = []
    spans2 = []
    # 为加速，使用正则一次扫描所有长度>=2的候选：直接遍历子串切片查 TERMS_SET
    L = len(text)
    max_wlen = 10
    for i in range(L):
        upper = min(L, i + max_wlen)
        for e in range(i + min_len, upper + 1):
            sub = text[i:e]
            if sub in TERMS_SET:
                if len(sub) >= 3:
                    spans3.append((i, e))
                else:
                    spans2.append((i, e))
    return tuple(spans3), tuple(spans2)



@functools.lru_cache(maxsize=None)
def wrap_text(text, max_w_mm, font_size_mm, bold=False):
    if '\n' in text:
        out = []
        for part in text.split('\n'):
            out.extend(wrap_text(part, max_w_mm, font_size_mm, bold))
        return list(out)

    tokens = tokenize_for_wrap(text, max_w_mm, font_size_mm, bold)
    n = len(tokens)
    if n == 0:
        return ['']

    # 每个 token 结束位置在原文中的绝对偏移
    ends = []
    acc = 0
    for tok in tokens:
        acc += len(tok)
        ends.append(acc)
    L_text = len(text)

    # 预计算每个 token 边界处的“切词惩罚”
    spans3, spans2 = find_term_spans(text, 2)
    cut_pen = [0.0] * (n + 1)
    for j in range(1, n):
        if tokens[j].isspace() or tokens[j - 1].isspace():
            continue
        prev_end = tokens[j - 1].strip()
        next_st = tokens[j].strip()
        # 禁止把 括号（…） 与其中心语单字（如 持气（液）率 中的 ）|率）拆开
        if prev_end and prev_end[-1] in '）】' and next_st and next_st[0] in '率度比性量数':
            cut_pen[j] = 100.0
            continue
        if prev_end and prev_end[-1] in '，。；、：':
            continue
        p = ends[j - 1]
        if p <= 0 or p >= L_text:
            continue
        # 1. 是否切开 >=3 字长词
        bad3 = False
        for s, e in spans3:
            if s < p < e:
                left_sub = text[s:p]
                right_sub = text[p:e]
                # 若左右恰好是两个完整子词（如 蒸汽辅助 | 重力驱油），视为合理子词交界
                if len(left_sub) >= 2 and len(right_sub) >= 2 and left_sub in TERMS_SET and right_sub in TERMS_SET:
                    continue
                bad3 = True
                break
        if bad3:
            cut_pen[j] = 100.0
            continue
        # 2. 是否切开普通 2 字词
        for s, e in spans2:
            if s < p < e:
                cut_pen[j] = 35.0
                break

    next_first = [''] * (n + 1)
    for j in range(n - 1, -1, -1):
        if tokens[j].isspace():
            next_first[j] = next_first[j + 1]
        else:
            next_first[j] = tokens[j][0]

    texts = {}
    widths = {}
    for i in range(n):
        cur = ''
        for j in range(i + 1, n + 1):
            cur += tokens[j - 1]
            st = cur.strip()
            texts[(i, j)] = st
            widths[(i, j)] = text_w_mm(st, font_size_mm, bold) if st else 0.0

    max_tok_w = max(widths[(i, i + 1)] for i in range(n) if texts[(i, i + 1)])
    eff_w = max(max_w_mm, max_tok_w)

    LINE_BASE = 18.0
    cost_table = [[None] * (n + 1) for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n + 1):
            l = texts[(i, j)]
            if not l:
                continue
            w = widths[(i, j)]
            if w > eff_w + 0.02:
                continue
            cost = LINE_BASE
            r = w / eff_w
            if l[0] in CLOSE_START:
                cost += 90.0
            if l[0] in '与及和或并而':
                cost += 25.0
            if l[0] in DASH_CHARS:
                cost += 2000.0
            if l[-1] in OPEN_END:
                cost += 90.0
            if l[-1] in DASH_CHARS:
                cost += 2000.0
            if l[-1] in '，、；：':
                cost -= 8.0

            vis = [c for c in l if not c.isspace() and c not in '，。、；：）】》']
            if j < n:
                cost += cut_pen[j]
                if len(vis) <= 1:
                    # 序号（①/②）或单字孤零零占一行，重罚
                    cost += 350.0
                if re.fullmatch(r'\d+-\d+', l):
                    cost += 110.0
                if r < 0.50:
                    cost += (0.50 - r) * 140.0
                cost += (1.0 - min(r, 1.0)) * 6.0
            else:
                if len(vis) == 1 and not vis[0].isascii():
                    cost += 350.0
                elif len(vis) <= 2 and r < 0.25:
                    cost += 80.0
                if r < 0.40:
                    cost += (0.40 - r) * 150.0
                cost -= r * 4.0
            cost_table[i][j] = cost

    INF = float('inf')
    f = [INF] * (n + 1)
    prev = [-1] * (n + 1)
    f[0] = 0.0
    for j in range(1, n + 1):
        best = INF
        bi = -1
        for i in range(j - 1, -1, -1):
            c = cost_table[i][j]
            if c is None or f[i] == INF:
                continue
            val = f[i] + c
            if val < best:
                best = val
                bi = i
        f[j] = best
        prev[j] = bi

    if f[n] == INF:
        return wrap_simple(text, max_w_mm, font_size_mm, bold)

    cuts = []
    cur = n
    while cur > 0:
        cuts.append(cur)
        cur = prev[cur]
        if cur == -1:
            return wrap_simple(text, max_w_mm, font_size_mm, bold)
    cuts.reverse()
    lines = []
    for a, b in zip([0] + cuts[:-1], cuts):
        st = ''.join(tokens[a:b]).strip()
        assert text_w_mm(st, font_size_mm, bold) <= eff_w + 0.05, f'超宽: {st}'
        lines.append(st)
    return lines



class Metrics:
    def __init__(self, s=1.0, tw3_factor=88.0):
        self.s = s
        self.F1, self.LH1, self.PADX1, self.PADY1 = 4.2 * s, 5.5 * s, 2.6 * s, 1.5 * s
        self.F2, self.LH2, self.PADX2, self.PADY2 = 3.45 * s, 4.6 * s, 2.2 * s, 1.2 * s
        self.F3, self.LH3, self.PADX3, self.PADY3 = 3.2 * s, 4.3 * s, 2.2 * s, 1.1 * s
        self.TW1, self.TW2, self.TW3 = 30.0 * s, 28.0 * s, tw3_factor * s
        self.GAP_ROOT = 7.0 * s
        self.GAP_COL = 5.5 * s
        self.GAP_Q = 4.8 * s
        self.GAP_D1 = 2.4 * s
        self.GAP_D2 = 1.8 * s



class Node:
    def __init__(self, depth, text, lines, w, h, color, m, children=None):
        self.depth = depth
        self.text = text
        self.lines = lines
        self.w = w
        self.h = h
        self.color = color
        self.m = m
        self.children = children or []
        self.block_h = h
        self.x = 0.0
        self.y = 0.0
        self.y_center = 0.0



def build_tree(q_item, q_idx, m):
    topic, points = q_item
    color = PALETTE[q_idx % len(PALETTE)]
    l1_lines = wrap_text(topic, m.TW1, m.F1, bold=True)
    l1_w = max(text_w_mm(l, m.F1, True) for l in l1_lines) + 2 * m.PADX1
    l1_w = max(l1_w, 20.0 * m.s)
    l1_h = len(l1_lines) * m.LH1 + 2 * m.PADY1 - (m.LH1 - m.F1) * 0.8

    children = []
    for p_label, leaves in points:
        l2_lines = wrap_text(p_label, m.TW2, m.F2, bold=True)
        l2_w = max(text_w_mm(l, m.F2, True) for l in l2_lines) + 2 * m.PADX2
        l2_w = max(l2_w, 14.0 * m.s)
        l2_h = len(l2_lines) * m.LH2 + 2 * m.PADY2 - (m.LH2 - m.F2) * 0.8

        l3_nodes = []
        for lf in leaves:
            l3_lines = wrap_text(lf, m.TW3, m.F3, bold=False)
            l3_w = max(text_w_mm(l, m.F3, False) for l in l3_lines) + 2 * m.PADX3
            l3_w = max(l3_w, 12.0 * m.s)
            l3_h = len(l3_lines) * m.LH3 + 2 * m.PADY3 - (m.LH3 - m.F3) * 0.8
            l3_nodes.append(Node(3, lf, l3_lines, l3_w, l3_h, color, m, []))

        children.append(Node(2, p_label, l2_lines, l2_w, l2_h, color, m, l3_nodes))

    return Node(1, topic, l1_lines, l1_w, l1_h, color, m, children)



def compute_block(node):
    if not node.children:
        node.block_h = node.h
        return node.block_h
    gap = node.m.GAP_D1 if node.depth == 1 else node.m.GAP_D2
    ch_sum = sum(compute_block(c) for c in node.children) + gap * (len(node.children) - 1)
    node.block_h = max(node.h, ch_sum)
    return node.block_h



def place_side(roots, side, root_edge_x):
    if not roots:
        return (210.0, 0.0, 210.0, 0.0), 0.0
    m = roots[0].m
    for r in roots:
        compute_block(r)
    max_w = {1: 0.0, 2: 0.0}

    def collect(n):
        if n.depth in max_w:
            max_w[n.depth] = max(max_w[n.depth], n.w)
        for c in n.children:
            collect(c)

    for r in roots:
        collect(r)

    if side == 'R':
        col_x = {
            1: root_edge_x + m.GAP_ROOT,
            2: root_edge_x + m.GAP_ROOT + max_w[1] + m.GAP_COL,
            3: root_edge_x + m.GAP_ROOT + max_w[1] + m.GAP_COL + max_w[2] + m.GAP_COL,
        }
    else:
        col_x = {
            1: root_edge_x - m.GAP_ROOT,
            2: root_edge_x - m.GAP_ROOT - max_w[1] - m.GAP_COL,
            3: root_edge_x - m.GAP_ROOT - max_w[1] - m.GAP_COL - max_w[2] - m.GAP_COL,
        }

    def assign_y(n, top):
        n.block_h = max(n.block_h, n.h)
        if not n.children:
            n.y = top
            n.y_center = top + n.h / 2
            return top + n.block_h
        gap = m.GAP_D1 if n.depth == 1 else m.GAP_D2
        children_h = sum(c.block_h for c in n.children) + gap * (len(n.children) - 1)
        cy = top + (n.block_h - children_h) / 2
        for c in n.children:
            assign_y(c, cy)
            cy += c.block_h + gap
        fc, lc = n.children[0], n.children[-1]
        yc = (fc.y_center + lc.y_center) / 2.0
        yc = max(top + n.h / 2, min(top + n.block_h - n.h / 2, yc))
        n.y = yc - n.h / 2
        n.y_center = yc
        return top + n.block_h

    total_h = sum(r.block_h for r in roots) + m.GAP_Q * max(0, len(roots) - 1)
    avail_mid = (Y_TOP + Y_BOT) / 2.0
    cur_top = avail_mid - total_h / 2.0
    for r in roots:
        assign_y(r, cur_top)
        cur_top += r.block_h + m.GAP_Q

    all_nodes = []

    def assign(n):
        n.x = col_x[n.depth] if side == 'R' else col_x[n.depth] - n.w
        all_nodes.append(n)
        for c in n.children:
            assign(c)

    for r in roots:
        assign(r)

    min_x = min(n.x for n in all_nodes)
    max_x = max(n.x + n.w for n in all_nodes)
    min_y = min(n.y for n in all_nodes)
    max_y = max(n.y + n.h for n in all_nodes)
    return (min_x, min_y, max_x, max_y), total_h



def best_partition(q_items, start_q_idx, m):
    n = len(q_items)
    if n == 1:
        roots = [build_tree(q_items[0], start_q_idx, m)]
        br, _ = place_side(roots, 'R', CX + ROOT_W / 2)
        fits = (br[3] - br[1] <= MAX_SIDE_H) and br[2] <= 412.0
        return fits, 0.0, ([], roots, 0.0, br[3] - br[1])

    best_fit = None
    best_any = None
    for k in range(1, n):
        roots = [build_tree(q_items[i], start_q_idx + i, m) for i in range(n)]
        l_roots, r_roots = roots[:k], roots[k:]
        bl, _ = place_side(l_roots, 'L', CX - ROOT_W / 2)
        br, _ = place_side(r_roots, 'R', CX + ROOT_W / 2)
        hl = bl[3] - bl[1]
        hr = br[3] - br[1]
        over_l = max(0.0, 8.0 - bl[0])
        over_r = max(0.0, br[2] - 412.0)
        fits = (hl <= MAX_SIDE_H - 2) and (hr <= MAX_SIDE_H - 2) and over_l < 0.05 and over_r < 0.05
        cnt_pen = 5.0 * abs(len(l_roots) - len(r_roots))
        score = max(hl, hr) + 0.8 * abs(hl - hr) + cnt_pen + 600.0 * (over_l + over_r)
        item = (fits, score, (l_roots, r_roots, hl, hr))
        if fits and (best_fit is None or score < best_fit[1]):
            best_fit = item
        if best_any is None or score < best_any[1]:
            best_any = item
    return best_fit if best_fit is not None else best_any



def largest_fit_scale(q_items, start_q_idx, s_lo=0.90, s_hi=1.20, tw3_factor=88.0):
    # fits(s) 关于 s 单调递减：先粗步长 0.04 定位区间，再二分细化
    coarse = None
    s = s_hi
    while s >= s_lo - 1e-6:
        m = Metrics(round(s, 4), tw3_factor)
        f, _, info = best_partition(q_items, start_q_idx, m)
        if f:
            coarse = (s, m, info)
            break
        s -= 0.04
    if coarse is None:
        return None
    lo = coarse[0]
    hi = min(s_hi, coarse[0] + 0.04)
    best = coarse
    for _ in range(6):
        mid = round((lo + hi) / 2.0, 4)
        m = Metrics(mid, tw3_factor)
        f, _, info = best_partition(q_items, start_q_idx, m)
        if f:
            lo = mid
            best = (mid, m, info)
        else:
            hi = mid
    return best



def spread_sparse_side(roots, side, root_edge_x):
    """稀疏分支侧通过二分间距倍数在纵向自然舒展，使版面饱满且严格不越界。"""
    if not roots:
        return
    m = roots[0].m

    def layout_with_mult(g_mult, q_gap_extra):
        # 返回 (min_y, max_y) 不改动 nodes，纯试算高度与相对 y
        def sub_h(n):
            if not n.children:
                return n.h
            gap = (m.GAP_D1 if n.depth == 1 else m.GAP_D2) * g_mult
            return max(n.h, sum(sub_h(c) for c in n.children) + gap * (len(n.children) - 1))
        bh = [sub_h(r) for r in roots]
        q_gap = m.GAP_Q + q_gap_extra
        total = sum(bh) + q_gap * max(0, len(roots) - 1)
        return total, bh, q_gap

    target_h = 0.70 * MAX_SIDE_H
    base_total, _, _ = layout_with_mult(1.0, 0.0)
    if base_total >= target_h:
        return
    # 先放大题间间距（若只有 1 题则保持 0，改为放大子项间距）
    lo_g, hi_g = 1.0, 4.5
    target_for_sub = target_h
    best_mult = 1.0
    for _ in range(14):
        mid_g = (lo_g + hi_g) / 2.0
        tot, _, _ = layout_with_mult(mid_g, 0.0)
        if tot < target_for_sub:
            best_mult = mid_g
            lo_g = mid_g
        else:
            hi_g = mid_g
    tot, _, _ = layout_with_mult(best_mult, 0.0)
    if tot <= base_total + 0.01:
        return
    q_gap_extra = min(10.0 * m.s, max(0.0, (target_h - tot) / max(1, len(roots) - 1)))
    total_h = min(tot + q_gap_extra * max(0, len(roots) - 1), MAX_SIDE_H - 10.0)
    if total_h > MAX_SIDE_H - 4.0:
        return

    # 列 x
    max_w = {1: 0.0, 2: 0.0}
    def collect(n):
        if n.depth in max_w:
            max_w[n.depth] = max(max_w[n.depth], n.w)
        for c in n.children:
            collect(c)
    for r in roots:
        collect(r)
    if side == 'R':
        col_x = {
            1: root_edge_x + m.GAP_ROOT,
            2: root_edge_x + m.GAP_ROOT + max_w[1] + m.GAP_COL,
            3: root_edge_x + m.GAP_ROOT + max_w[1] + m.GAP_COL + max_w[2] + m.GAP_COL,
        }
    else:
        col_x = {
            1: root_edge_x - m.GAP_ROOT,
            2: root_edge_x - m.GAP_ROOT - max_w[1] - m.GAP_COL,
            3: root_edge_x - m.GAP_ROOT - max_w[1] - m.GAP_COL - max_w[2] - m.GAP_COL,
        }

    def assign(n, top):
        if not n.children:
            n.y = top
            n.y_center = top + n.h / 2
            n.block_h = n.h
            return n.h
        gap = (m.GAP_D1 if n.depth == 1 else m.GAP_D2) * best_mult
        ch_h = sum(c._tmp_bh for c in n.children) + gap * (len(n.children) - 1)
        ch_top = top + (max(n.h, ch_h) - ch_h) / 2.0
        for c in n.children:
            assign(c, ch_top)
            ch_top += c._tmp_bh + gap
        yc = (n.children[0].y_center + n.children[-1].y_center) / 2.0
        yc = max(top + n.h / 2, min(top + max(n.h, ch_h) - n.h / 2, yc))
        n.y = yc - n.h / 2
        n.y_center = yc
        n.block_h = max(n.h, ch_h)
        return n.block_h

    def calc_tmp(n):
        if not n.children:
            n._tmp_bh = n.h
            return n._tmp_bh
        gap = (m.GAP_D1 if n.depth == 1 else m.GAP_D2) * best_mult
        n._tmp_bh = max(n.h, sum(calc_tmp(c) for c in n.children) + gap * (len(n.children) - 1))
        return n._tmp_bh

    for r in roots:
        calc_tmp(r)
    real_total = sum(r._tmp_bh for r in roots) + (m.GAP_Q + q_gap_extra) * max(0, len(roots) - 1)
    if real_total > MAX_SIDE_H - 6.0:
        return
    top_cur = (Y_TOP + Y_BOT) / 2.0 - real_total / 2.0
    q_gap_eff = m.GAP_Q + q_gap_extra
    for r in roots:
        assign(r, top_cur)
        top_cur += r.block_h + q_gap_eff

    def fix_x(n):
        n.x = col_x[n.depth] if side == 'R' else col_x[n.depth] - n.w
        for c in n.children:
            fix_x(c)
    for r in roots:
        fix_x(r)



def draw_rrect(page, x, y, w, h, r_mm, fill_hex=None, stroke_hex=None, stroke_w_mm=0.3, stroke_opacity=1.0, fill_opacity=1.0):
    rect = fitz.Rect(pt(x), pt(y), pt(x + w), pt(y + h))
    rad_ratio = 0.0
    if r_mm > 0 and min(w, h) > 0:
        rad_ratio = min(0.48, max(0.0, r_mm / min(w, h)))
    if rad_ratio < 0.01:
        page.draw_rect(
            rect,
            color=rgb(stroke_hex) if stroke_hex else None,
            fill=rgb(fill_hex) if fill_hex else None,
            width=pt(stroke_w_mm) if stroke_hex else 0,
            stroke_opacity=stroke_opacity,
            fill_opacity=fill_opacity,
            overlay=True,
        )
    else:
        page.draw_rect(
            rect,
            color=rgb(stroke_hex) if stroke_hex else None,
            fill=rgb(fill_hex) if fill_hex else None,
            width=pt(stroke_w_mm) if stroke_hex else 0,
            radius=rad_ratio,
            stroke_opacity=stroke_opacity,
            fill_opacity=fill_opacity,
            overlay=True,
        )



def draw_line(page, x1, y1, x2, y2, stroke_hex, stroke_w_mm=0.3, opacity=1.0):
    page.draw_line(
        fitz.Point(pt(x1), pt(y1)), fitz.Point(pt(x2), pt(y2)),
        color=rgb(stroke_hex), width=pt(stroke_w_mm), stroke_opacity=opacity, overlay=True,
    )



def draw_bezier(page, x1, y1, c1x, c1y, c2x, c2y, x2, y2, col_hex, w_mm, opacity=0.85):
    page.draw_bezier(
        fitz.Point(pt(x1), pt(y1)), fitz.Point(pt(c1x), pt(c1y)),
        fitz.Point(pt(c2x), pt(c2y)), fitz.Point(pt(x2), pt(y2)),
        color=rgb(col_hex), width=pt(w_mm), stroke_opacity=opacity, lineCap=1, overlay=True,
    )



def draw_text_left(page, x, baseline_y, text, font_size_mm, color_hex, bold=False):
    fontname = 'MSYHB' if bold else 'MSYH'
    f = F_BOLD if bold else F_REG
    cur_x_pt = pt(x)
    col = rgb(color_hex)
    for seg, mode in parse_sub_sup(text):
        if not seg:
            continue
        if mode == 'sub':
            fs = font_size_mm * SUB_SCALE
            by = baseline_y + font_size_mm * 0.20
        elif mode == 'sup':
            fs = font_size_mm * SUP_SCALE
            by = baseline_y - font_size_mm * 0.32
        else:
            fs = font_size_mm
            by = baseline_y
        page.insert_text(
            fitz.Point(cur_x_pt, pt(by)), seg,
            fontname=fontname, fontsize=pt(fs), color=col, overlay=True,
        )
        cur_x_pt += f.text_length(seg, fontsize=pt(fs))



def draw_text_center(page, cx, baseline_y, text, font_size_mm, color_hex, bold=False):
    tw_mm = text_w_mm(text, font_size_mm, bold)
    draw_text_left(page, cx - tw_mm / 2.0, baseline_y, text, font_size_mm, color_hex, bold)



def draw_text_right(page, rx, baseline_y, text, font_size_mm, color_hex, bold=False):
    tw_mm = text_w_mm(text, font_size_mm, bold)
    draw_text_left(page, rx - tw_mm, baseline_y, text, font_size_mm, color_hex, bold)



def render_node_box(page, n, side):
    m = n.m
    x, y, w, h = n.x, n.y, n.w, n.h
    col = n.color
    if n.depth == 1:
        draw_rrect(page, x, y, w, h, 2.2 * m.s, fill_hex=col)
        ty = y + m.PADY1 + m.F1 * 0.86
        for ln in n.lines:
            draw_text_left(page, x + m.PADX1, ty, ln, m.F1, '#FFFFFF', bold=True)
            ty += m.LH1
    elif n.depth == 2:
        fill = hex_mix(col, '#FFFFFF', 0.87)
        tcol = hex_mix(col, '#111827', 0.28)
        draw_rrect(page, x, y, w, h, 1.6 * m.s, fill_hex=fill, stroke_hex=col, stroke_w_mm=0.3 * m.s, stroke_opacity=0.65)
        ty = y + m.PADY2 + m.F2 * 0.86
        for ln in n.lines:
            draw_text_left(page, x + m.PADX2, ty, ln, m.F2, tcol, bold=True)
            ty += m.LH2
    else:
        draw_rrect(page, x, y, w, h, 1.4 * m.s, fill_hex='#FFFFFF', stroke_hex=col, stroke_w_mm=0.26 * m.s, stroke_opacity=0.38)
        bar_x = x if side == 'R' else x + w - 0.8 * m.s
        draw_rrect(page, bar_x, y + 0.8 * m.s, 0.8 * m.s, max(1.0, h - 1.6 * m.s), 0.4 * m.s, fill_hex=col, fill_opacity=0.65)
        ty = y + m.PADY3 + m.F3 * 0.86
        for ln in n.lines:
            draw_text_left(page, x + m.PADX3, ty, ln, m.F3, '#1F2937', bold=False)
            ty += m.LH3



rebuild_terms()
configure_fonts()


# ---------------- 通用分页与规范化数据 ----------------
def normalize_chapter(raw_ch):
    """把用户 JSON 中的章节 dict 规范化为引擎内部结构。"""
    num = raw_ch.get('num', 1)
    name = raw_ch.get('name') or raw_ch.get('title') or f'第{num}章'
    qs = []
    for q in raw_ch.get('questions', []):
        if isinstance(q, dict):
            topic = q['topic'].strip()
            pts = []
            for p in q.get('points', []):
                if isinstance(p, dict):
                    lbl = p['label'].strip()
                    lvs = [str(x).strip() for x in p.get('leaves', []) if str(x).strip()]
                else:
                    lbl, lvs = str(p[0]).strip(), [str(x).strip() for x in p[1]]
                pts.append((lbl, lvs))
            qs.append((topic, pts))
        else:
            qs.append(q)
    return {
        'num': num,
        'name': name,
        'root_title': raw_ch.get('root_title'),
        'root_lines': raw_ch.get('root_lines'),
        'questions': qs,
    }


def split_chapter_pages(ch):
    """整章放得下就 1 页（稀疏自动放大）；放不下则动态规划均衡拆为 2 页或多页。"""
    qs = ch['questions']
    n = len(qs)
    root_lines = ch.get('root_lines')
    if n == 0:
        return []

    def pack_page_info(sub_qs, start_idx, s_info):
        m, info = s_info[1], s_info[2]
        return (ch['num'], ch['name'], '', sub_qs, m, info[0], info[1], root_lines)

    single = largest_fit_scale(qs, 0, s_lo=0.94, s_hi=1.20, tw3_factor=88.0)
    if single is not None:
        s, m, info = single
        if max(info[2], info[3]) < 0.58 * MAX_SIDE_H and n <= 5:
            bigger = largest_fit_scale(qs, 0, s_lo=s, s_hi=1.55, tw3_factor=56.0)
            if bigger is not None and (bigger[0] > s + 0.01 or max(bigger[2][2], bigger[2][3]) > max(info[2], info[3])):
                s, m, info = bigger
        return [(ch['num'], ch['name'], '', qs, m, info[0], info[1], root_lines)]

    @functools.lru_cache(maxsize=None)
    def range_best(i, j):
        r = largest_fit_scale(qs[i:j], i, s_lo=0.88, s_hi=1.18)
        if r is None:
            r = largest_fit_scale(qs[i:j], i, s_lo=0.80, s_hi=0.88)
        return r

    best_plan = None
    max_p = min(n, max(2, math.ceil(n / 3)))
    for P in range(2, max_p + 1):
        INF = -1.0
        dp = [[INF] * (n + 1) for _ in range(P + 1)]
        prev_k = [[-1] * (n + 1) for _ in range(P + 1)]
        dp[0][0] = 99.0
        for p in range(1, P + 1):
            for j in range(1, n + 1):
                best_v, bk = INF, -1
                for k in range(p - 1, j):
                    if dp[p - 1][k] < 0 or (j - k) > 12:
                        continue
                    r = range_best(k, j)
                    if r is None:
                        continue
                    v = min(dp[p - 1][k], r[0])
                    if v > best_v:
                        best_v, bk = v, k
                dp[p][j] = best_v
                prev_k[p][j] = bk
        if dp[P][n] >= 0.88:
            cuts = []
            cur = n
            for p in range(P, 0, -1):
                cuts.append(cur)
                cur = prev_k[p][cur]
            cuts.reverse()
            best_plan = (P, cuts)
            break

    if best_plan is None:
        P = max(2, math.ceil(n / 6))
        step = math.ceil(n / P)
        cuts = list(range(step, n, step))[:P - 1] + [n]
        P = len(cuts)
        best_plan = (P, cuts)

    P, cuts = best_plan
    out = []
    prev_c = 0
    for idx, c_end in enumerate(cuts):
        sub_qs = qs[prev_c:c_end]
        r = range_best(prev_c, c_end)
        if r is not None:
            m, info = r[1], r[2]
        else:
            m = Metrics(0.85)
            _, _, info = best_partition(sub_qs, prev_c, m)
        part_label = ('上' if idx == 0 else '下') if P == 2 else f'第{idx + 1}部分'
        out.append((ch['num'], ch['name'], part_label, sub_qs, m, info[0], info[1], root_lines))
        prev_c = c_end
    return out


# ---------------- PyMuPDF 页面渲染 ----------------
CFG = {
    'title': '课后简答必背思维导图',
    'subtitle': '三层结构：题目主题 → 核心大点 → 紧跟的具体含义　｜　A3 横版打印（420×297mm），缩放选“实际大小 / 100%”',
    'count_note': '',
    'total_questions': 0,
    'footer': '阅读顺序：左侧分支自上而下 → 右侧分支自上而下　｜　内容忠于原始资料 · 要点精炼可背　｜　A3 横版打印（100% 实际大小）',
}


def render_page(page, info, page_no, total_pages):
    page.insert_font(fontname='MSYH', fontfile=str(FONT_PATH_REG))
    page.insert_font(fontname='MSYHB', fontfile=str(FONT_PATH_BOLD))
    draw_rrect(page, 0, 0, PW_MM, PH_MM, 0, fill_hex='#FFFFFF')

    ch_num, ch_name, part, sub_qs, m, l_roots, r_roots, root_lines = info
    spread_sparse_side(l_roots, 'L', CX - ROOT_W / 2)
    spread_sparse_side(r_roots, 'R', CX + ROOT_W / 2)
    part_str = f'（{part}）' if part else ''

    draw_text_left(page, 9, 12.2, CFG['title'], 5.2, '#1E3A8A', bold=True)
    draw_text_right(page, 411, 12.2, f'第 {ch_num} 章　{ch_name}{part_str}', 4.8, '#1E3A8A', bold=True)
    draw_line(page, 8, 16.2, 412, 16.2, '#CBD5E1', 0.4)
    draw_text_left(page, 9, 20.3, CFG['subtitle'], 3.0, '#64748B')
    cnt_note = CFG['count_note'] or f'共 {CFG["total_questions"]} 题'
    draw_text_right(page, 411, 20.3, f'{cnt_note}　第 {page_no} / {total_pages} 页', 3.0, '#64748B')

    root_left_edge = CX - ROOT_W / 2
    root_right_edge = CX + ROOT_W / 2
    root_cy = (Y_TOP + Y_BOT) / 2.0

    # 画连接线（同色三次贝塞尔曲线）
    for side, roots in (('L', l_roots), ('R', r_roots)):
        for r in roots:
            if side == 'R':
                px, py = root_right_edge, root_cy
                cx2, cy2 = r.x, r.y_center
                dx = max(2.0, (cx2 - px) * 0.5)
                draw_bezier(page, px, py, px + dx, py, cx2 - dx, cy2, cx2, cy2, r.color, 1.05 * m.s, 0.9)
            else:
                px, py = root_left_edge, root_cy
                cx2, cy2 = r.x + r.w, r.y_center
                dx = max(2.0, (px - cx2) * 0.5)
                draw_bezier(page, px, py, px - dx, py, cx2 + dx, cy2, cx2, cy2, r.color, 1.05 * m.s, 0.9)

            def draw_children(p):
                for c in p.children:
                    if side == 'R':
                        px2, py2 = p.x + p.w, p.y_center
                        cx3, cy3 = c.x, c.y_center
                        dxx = max(2.0, (cx3 - px2) * 0.52)
                        draw_bezier(page, px2, py2, px2 + dxx, py2, cx3 - dxx, cy3, cx3, cy3, c.color, (0.62 if c.depth == 2 else 0.45) * m.s, 0.85)
                    else:
                        px2, py2 = p.x, p.y_center
                        cx3, cy3 = c.x + c.w, c.y_center
                        dxx = max(2.0, (px2 - cx3) * 0.52)
                        draw_bezier(page, px2, py2, px2 - dxx, py2, cx3 + dxx, cy3, cx3, cy3, c.color, (0.62 if c.depth == 2 else 0.45) * m.s, 0.85)
                    draw_children(c)
            draw_children(r)

    # 画方框
    for side, roots in (('L', l_roots), ('R', r_roots)):
        def draw_boxes(n):
            render_node_box(page, n, side)
            for c in n.children:
                draw_boxes(c)
        for r in roots:
            draw_boxes(r)

    # 中心根节点（最上层）
    root_h = 38.0
    root_y = root_cy - root_h / 2.0
    draw_rrect(page, root_left_edge, root_y, ROOT_W, root_h, 4.0, fill_hex='#1E3A8A', stroke_hex='#3B82F6', stroke_w_mm=0.6)
    draw_text_center(page, CX, root_y + 9.6, f'第 {ch_num} 章', 7.0, '#FFFFFF', bold=True)
    if root_lines:
        name_lines = root_lines
    else:
        name_lines = wrap_text(ch_name, ROOT_W - 4, 4.4, bold=True)
    ty = root_y + 17.2
    for ln in name_lines:
        draw_text_center(page, CX, ty, ln, 4.4, '#DBEAFE', bold=True)
        ty += 6.2
    draw_text_center(page, CX, root_y + root_h - 4.0, f'{len(sub_qs)} 题{part_str}', 3.4, '#BFDBFE')

    if l_roots:
        draw_text_left(page, 9, 25.1, '左侧分支（自上而下）', 3.1, '#64748B', bold=True)
    if r_roots:
        draw_text_right(page, 411, 25.1, '右侧分支（自上而下）', 3.1, '#64748B', bold=True)

    draw_line(page, 8, 289, 412, 289, '#E2E8F0', 0.35)
    draw_text_center(page, 210, 293.6, CFG['footer'], 2.95, '#64748B')


# ---------------- 严格自动审计 ----------------
def audit_glyphs(chapters):
    reg_extra = [
        CFG['title'], CFG['subtitle'], CFG['footer'],
        CFG['count_note'] or f'共 {CFG["total_questions"]} 题',
        '左侧分支（自上而下）', '右侧分支（自上而下）',
    ]
    all_reg, all_bold = list(reg_extra), list(reg_extra)
    for ch in chapters:
        for topic, pts in ch['questions']:
            all_bold.append(topic)
            if ch.get('root_lines'):
                all_bold.extend(ch['root_lines'])
            for pl, lvs in pts:
                all_bold.append(pl)
                all_reg.extend(lvs)
    reg_miss, bold_miss = set(), set()
    for s in all_reg:
        for t, _ in parse_sub_sup(s):
            for c in t:
                if F_REG.has_glyph(ord(c)) == 0:
                    reg_miss.add(c)
    for s in all_bold:
        for t, _ in parse_sub_sup(s):
            for c in t:
                if F_BOLD.has_glyph(ord(c)) == 0:
                    bold_miss.add(c)
    print('MISSING GLYPHS in regular font:', sorted(reg_miss) if reg_miss else 'NONE')
    print('MISSING GLYPHS in bold font:', sorted(bold_miss) if bold_miss else 'NONE')
    return len(reg_miss) + len(bold_miss)


def audit_clean_text(chapters):
    bad = []

    def check(st, where):
        if re.search(r'_{2,}', st) or '未填' in st:
            bad.append((where, '含连续空下划线或“未填”字样', st))
        for t, mode in parse_sub_sup(st):
            if mode == 'n' and ('_' in t or '^' in t):
                bad.append((where, '含未解析的 _ 或 ^（多字符下标请用 _{...} 花括号）', st))

    for ch in chapters:
        check(ch['name'], '章名')
        for topic, pts in ch['questions']:
            check(topic, topic[:12])
            for pl, lvs in pts:
                check(pl, topic[:12])
                for lv in lvs:
                    check(lv, topic[:12])
    if bad:
        for item in bad[:20]:
            print('CLEAN CHECK FAIL:', item)
        raise SystemExit('文本洁净度自检未通过：请把下划线留白改成真实文字，或规范使用下标语法！')
    print('CLEAN CHECK OK：0 空横线 / 0 未填标记 / 0 残留下划线字符')


def audit_geometry(info, page_no):
    ch_num, ch_name, part, sub_qs, m, l_roots, r_roots, root_lines = info
    boxes = []
    text_issues = []

    def collect(n):
        boxes.append((n.x, n.y, n.x + n.w, n.y + n.h, n.text, n.depth))
        fs = (m.F1, m.F2, m.F3)[n.depth - 1]
        pad = (m.PADX1, m.PADX2, m.PADX3)[n.depth - 1]
        for ln in n.lines:
            w_mm = text_w_mm(ln, fs, bold=(n.depth in (1, 2)))
            if w_mm > n.w - pad + 0.15:
                text_issues.append((page_no, n.depth, '超框', ln, round(w_mm, 2), round(n.w - pad, 2)))
            st = ln.strip()
            if st and (st[0] in '—–-_~' or st[-1] in '—–-_~'):
                text_issues.append((page_no, n.depth, '首尾含横杠', ln, round(w_mm, 2), round(n.w - pad, 2)))
        for c in n.children:
            collect(c)

    for r in l_roots + r_roots:
        collect(r)

    root_box = (CX - ROOT_W / 2, (Y_TOP + Y_BOT) / 2 - 19.0, CX + ROOT_W / 2, (Y_TOP + Y_BOT) / 2 + 19.0)
    all_boxes = boxes + [(root_box[0], root_box[1], root_box[2], root_box[3], 'ROOT', 0)]
    issues = []
    for b in all_boxes:
        if b[0] < 5.0 or b[2] > 415.0 or b[1] < 26.5 or b[3] > 287.0:
            issues.append(f'越界: {b[4][:12]} ({b[0]:.1f},{b[1]:.1f})-({b[2]:.1f},{b[3]:.1f})')
    for i in range(len(all_boxes)):
        a = all_boxes[i]
        for j in range(i + 1, len(all_boxes)):
            b = all_boxes[j]
            ox = min(a[2], b[2]) - max(a[0], b[0])
            oy = min(a[3], b[3]) - max(a[1], b[1])
            if ox > 0.3 and oy > 0.3:
                issues.append(f'重叠: {a[4][:10]} 与 {b[4][:10]} (ox={ox:.2f}, oy={oy:.2f})')
    if issues or text_issues:
        print(f'[几何告警 第{page_no}页] 框问题={len(issues)} 文字超框/横杠={len(text_issues)}')
        for s in issues[:6]:
            print('  ', s)
        for s in text_issues[:6]:
            print('   文字问题:', s)
    else:
        print(f'[几何OK 第{page_no}页] 共 {len(boxes)} 个分支框 + 根框，0 重叠 / 0 越界 / 0 文字超框 / 0 首尾横杠')
    return len(issues) + len(text_issues)


def safe_filename(s):
    return re.sub(r'[\\/:*?"<>|]+', '_', s).strip()


def build_from_dict(data, out_dir, font_path=None, bold_font_path=None, pdf_name=None):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    configure_fonts(font_path, bold_font_path)

    meta = data.get('meta', {})
    raw_chapters = data.get('chapters', [])
    if isinstance(data, list):
        raw_chapters = data
        meta = {}
    chapters = [normalize_chapter(c) for c in raw_chapters]

    rebuild_terms(meta.get('terms'))

    total_q = sum(len(c['questions']) for c in chapters)
    CFG['title'] = meta.get('title', '课后简答必背思维导图')
    CFG['subtitle'] = meta.get(
        'subtitle',
        '三层结构：题目主题 → 核心大点 → 紧跟的具体含义　｜　A3 横版打印（420×297mm），缩放选“实际大小 / 100%”',
    )
    CFG['count_note'] = meta.get('count_note', '')
    CFG['total_questions'] = total_q
    CFG['footer'] = meta.get(
        'footer',
        '阅读顺序：左侧分支自上而下 → 右侧分支自上而下　｜　内容忠于原始资料 · 要点精炼可背　｜　A3 横版打印（100% 实际大小）',
    )

    # 1. 字形与文本洁净审计
    miss_cnt = audit_glyphs(chapters)
    audit_clean_text(chapters)

    # 2. 分页布局
    pages_info = []
    for ch in chapters:
        ps = split_chapter_pages(ch)
        pages_info.extend(ps)
        part_note = f"（{ps[0][2]}…）" if len(ps) > 1 and ps[0][2] else ''
        print(f"第{ch['num']}章 {ch['name']}: {len(ch['questions'])} 题 -> {len(ps)} 张 A3 {part_note}")
        for p in ps:
            part_str = f'({p[2]})' if p[2] else ''
            print(f"   页{part_str}: 左 {len(p[5])} 题 / 右 {len(p[6])} 题, 字号缩放 s={p[4].s:.2f}")

    # 3. 绘制矢量 PDF
    doc = fitz.open()
    total_geom_issues = 0
    for i, info in enumerate(pages_info):
        page = doc.new_page(width=PW_PT, height=PH_PT)
        render_page(page, info, i + 1, len(pages_info))
        total_geom_issues += audit_geometry(info, i + 1)

    print('subsetting fonts...')
    doc.subset_fonts(verbose=False)
    file_stem = safe_filename(meta.get('file_stem') or CFG['title'].split('·')[-1].strip() or '思维导图')
    pdf_path = Path(pdf_name) if pdf_name else (out_dir / f'{file_stem}（A3横版打印）.pdf')
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(pdf_path), garbage=4, deflate=True)
    print('PDF saved:', pdf_path, 'bytes =', pdf_path.stat().st_size)

    # 4. 导出 PNG 预览图并做文本层回读审计
    png_dir = out_dir / f'{file_stem}_分页图'
    png_dir.mkdir(parents=True, exist_ok=True)
    png_paths = []
    for i, page in enumerate(doc):
        pix = page.get_pixmap(matrix=fitz.Matrix(2.1, 2.1), alpha=False)
        info = pages_info[i]
        part_tag = f'_{info[2]}' if info[2] else ''
        p = png_dir / safe_filename(f'第{i + 1:02d}页_第{info[0]}章{part_tag}_思维导图.png')
        pix.save(str(p))
        png_paths.append(str(p))

    full_text = ''.join(pg.get_text() for pg in doc)
    us = full_text.count('_')
    caret = full_text.count('^')
    long_us = len(re.findall(r'_{2,}', full_text))
    print(f'PDF text-layer check: pages={doc.page_count}, underscore={us}, caret={caret}, long_underscore={long_us}')
    print(f'PNG preview dir: {png_dir} ({len(png_paths)} 张)')

    ok = (miss_cnt == 0 and total_geom_issues == 0 and us == 0 and caret == 0 and long_us == 0 and doc.page_count == len(pages_info))
    if ok:
        print('FINAL STATUS: ALL CHECKS PASSED')
    else:
        print(f'FINAL STATUS: ISSUES DETECTED (missing_glyphs={miss_cnt}, geometry_issues={total_geom_issues}, underscore={us}, caret={caret})')
        print('请按 SKILL.md 第四节“自检报告排错表”精简长句或调整数据后重跑，直到显示 ALL CHECKS PASSED。')

    return {
        'pdf_path': str(pdf_path),
        'png_dir': str(png_dir),
        'png_paths': png_paths,
        'page_count': doc.page_count,
        'all_passed': ok,
    }


def main():
    parser = argparse.ArgumentParser(description='生成 A3 横版三层背诵思维导图（矢量 PDF + 分页 PNG）')
    parser.add_argument('--data', required=True, help='输入 JSON 数据文件路径（格式见 SKILL.md 与 examples/sample_chapter.json）')
    parser.add_argument('--out-dir', required=True, help='输出目录（PDF 和分页 PNG 子文件夹都保存在这里）')
    parser.add_argument('--font', default=None, help='可选：手动指定常规中文字体路径（.ttf/.ttc/.otf），默认自动探测')
    parser.add_argument('--bold-font', default=None, help='可选：手动指定粗体中文字体路径，默认同常规或自动探测')
    parser.add_argument('--pdf-name', default=None, help='可选：指定输出 PDF 的完整路径')
    args = parser.parse_args()

    with open(args.data, 'r', encoding='utf-8-sig') as f:
        data = json.load(f)
    build_from_dict(data, args.out_dir, args.font, args.bold_font, args.pdf_name)


if __name__ == '__main__':
    main()
