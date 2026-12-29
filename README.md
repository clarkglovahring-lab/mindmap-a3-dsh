# A3 三层背诵思维导图 Skill（DeepSeek Harness）

把课后简答题、背诵笔记、教材/PPT 考点整理成 **A3 横版（420×297mm）三层矢量思维导图** 的公开技能包，可被 DeepSeek Harness（DSH）自动加载：

- **三层信息结构**：中央章名根框 → 一级「题号 + 精炼主题」→ 二级「核心采分大点」→ 紧跟其后的三级「具体可背含义」，骨架与细节一目了然；
- **中轴左右发散 + 一题一色**：深蓝色中央根框向左右两侧均衡发散，18 色高区分度色板循环，L1 实色白粗字、L2 浅彩粗字、L3 白底深灰字配同色侧边条，同色三次贝塞尔曲线连接；
- **自动分页与防重叠**：题少自动放大字号撑满 A3 版面，题多按真实块高度动态规划均衡拆成（上）（下）或多页；自动择优左右分栏切点，输出前自动跑缺字、空横线、重叠、越界、文字超框检查；
- **真上下标与专业词保护**：支持 `H_L`、`v_{SG}`、`m^2` 真上下标绘制，不裸露 `_` 或 `^`；通过 `meta.terms` 注入学科术语锁块，减少长词被拦腰拆断；
- **忠于资料不瞎编**：`SKILL.md` 明确规定答案要点必须来自用户给定资料、严格按指定范围删减或限定板块、无填空自测需求时清零空横线、保留 `—` 连接号。

> 独立、非官方社区整理。仓库**不包含**任何课程教材、PPT、真题、个人笔记原件、真实截图或生成的 PDF/PNG 成品，只含方法文档、通用绘图脚本与虚构通识示例。

## 技能包内容

```text
skill/exam-mindmap-a3/
  SKILL.md                       # 技能入口：内容铁律、JSON 规范、自检闭环与无沙箱兜底方案
  scripts/
    build_mindmap.py             # 通用绘图引擎：JSON -> A3 矢量 PDF + 分页 PNG + 全套自动审计
  examples/
    sample_chapter.json          # 纯虚构的「高效学习与记忆策略」示例数据（开箱可跑）
scripts/check_public_release.py  # 本公开仓库发布前检查（禁止二进制文件与个人信息）
install.ps1                      # 安装到 DSH 用户技能目录
```

## 已验证环境

| 项目 | 实测 |
|---|---|
| 系统 | Windows（PowerShell 7 调用）；脚本本身跨 Windows / Linux / macOS，自动探测中文字体 |
| Python | 3.12（3.10+ 均可） |
| 依赖 | `PyMuPDF`（实测 1.28，负责矢量绘图与 PDF 字体子集嵌入） |
| 字体 | 自动探测微软雅黑 / 黑体（Windows）、Noto Sans CJK / 文泉驿（Linux）、PingFang（macOS），也支持 `--font` / `--bold-font` 手动指定 |

## 安装

```powershell
git clone https://github.com/clarkglovahring-lab/mindmap-a3-dsh.git
cd mindmap-a3-dsh
python -m pip install pymupdf
.\install.ps1
```

默认复制到 DSH 用户技能目录 `$HOME\.dsh\skills\exam-mindmap-a3`；已存在时用 `-Force` 覆盖，或用 `-TargetRoot` 指定目录：

```powershell
.\install.ps1 -TargetRoot 'D:\skills'
```

刷新或新开会话后，提到「思维导图」「背诵导图」「A3 打印导图」「把简答题整理成导图」即可触发；也可以直接说 `使用 exam-mindmap-a3 技能`。

## 脚本速用

```powershell
# 直接用自带的虚构通识示例跑通一遍（输出到仓库外的 ./output 目录，已被 .gitignore 忽略）
py -3 skill\exam-mindmap-a3\scripts\build_mindmap.py `
    --data skill\exam-mindmap-a3\examples\sample_chapter.json `
    --out-dir .\output
```

跑完最后一行输出 `FINAL STATUS: ALL CHECKS PASSED` 即为合格，`./output` 下会生成：

- `示例_高效学习与记忆策略思维导图（A3横版打印）.pdf`（A3 横版矢量打印件，打印时缩放选「实际大小 / 100%」）
- `示例_高效学习与记忆策略思维导图_分页图/`（分页 PNG 预览图）

在自己项目的真实使用中，只需让 AI 按 `SKILL.md` 第 2 步把你的资料整理成同结构的 JSON 再调用本脚本即可，不需要改脚本代码。

## 安全与隐私

- **纯本地离线运行**：`build_mindmap.py` 只在你电脑本地读写文件、调用本机字体绘图，没有任何网络请求、遥测或上传。
- **公开仓库卫生**：本仓库不含 PDF / PNG / Office / zip 等二进制文件，不含任何真实复习题目或个人信息。运行下面命令可复查：

  ```powershell
  python scripts/check_public_release.py
  # 可选：额外指定你自己的敏感词（如本机用户名、学校名）检查
  python scripts/check_public_release.py --terms "你的用户名,你的学校名"
  ```

## License

MIT，见 [LICENSE](LICENSE)。
