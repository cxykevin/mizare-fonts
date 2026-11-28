# 生成方法

Mizare Serif 由两个 OFL 可变字体合成：Source Serif 4（拉丁）+ Noto Serif SC（汉字）。
本文记录完整流程、坐标换算、容差与已知取舍，便于复现或改造。

字体文件不入库（`.gitignore` 忽略 `*.ttf`），需要按本文自行生成。

## 0. 环境

- Python 3.9+（开发用 3.14）
- `fonttools`（开发用 4.x）、`pillow`（仅栅格诊断需要）

```bash
python3 -m pip install fonttools pillow
```

`tools/` 下的脚本把路径全部按**仓库根**解析（`ROOT = Path(__file__).resolve().parent.parent`），
所以可以在任意目录运行，生成的 TTF 写在仓库根：

```bash
python3 tools/merge_mizare.py            # 输出 MizareSerif[wght].ttf
python3 tools/merge_mizare.py -o out.ttf # 或指定输出名
```

## 1. 准备源文件

两个文件都放到仓库根：

| 文件名 | 来源 | 说明 |
|---|---|---|
| `SourceSerif4[opsz,wght].ttf` | https://github.com/adobe-fonts/source-serif/releases | 只用 `wght` 与 `opsz` |
| `NotoSerifSC[wght].ttf` | https://github.com/notofonts/noto-cjk/releases | 全字集 CJK |

`SourceSerif4-Italic[opsz,wght].ttf` 可选，仅 `tools/inspect_fonts.py` 探查时读取。

## 2. 步骤一：`tools/han_shift.py`

**目的**：把 Noto Serif SC 里汉字（CJK 表意字，含扩展区）的字重响应整体上移 100 档，
使"名义 500"看起来等于原字体 600 的粗细，从而在合并后与 Source Serif 的同一字重对上。

**前提**（脚本里已验证）：每个汉字只有 1 个 `gvar` tuple、peak = 1.0，
所以渲染值在设计坐标上是一条直线 `s(d) = o + (1-o)·d`。脚本重新解出这条直线，
令 `s(d(500)) = d(600)`、`s(1) = 1`，即：

- 汉字 @500 == 原字体 @600（钉住点）
- 汉字 @900 == 原字体 @900（Black 端不超外插）
- 其余名义字重沿同一条直线走（所以 @400 并不等于原字体 @500，属预期）

165 个汉字的部分点增量在源文件里是隐式（IUP）存储的，脚本用 `iup_delta` 先展开，
保证每个点都参与重算。输出 `NotoSerifSC-Han100[wght].ttf`（原文件不动）。
`tools/verify_han100.py` 负责验收这一步。

## 3. 步骤二：`tools/merge_mizare.py`

### 3.1 cmap

以拉丁的 cmap 为基（918 条），把汉字里拉丁没有的码位并入，共 **31,301** 条
（918 + 30,383）。拉丁优先：`U+0020`、`U+00A0` 等两族都有的码位保留拉丁字形。

### 3.2 字形与命名

拉丁 1,463 + 汉字 29,887 = **31,350** 字形。与拉丁重名的汉字字形加 `.h1` 后缀
（如 `bullet`、`hyphen` 在两侧都有）。

### 3.3 gvar 重参数化

合并后只有一个 `wght` 轴，设计坐标（归一化后）：

| 名义字重 | 拉丁（Source） | 汉字（Han100） | 合并后 u |
|---|---|---|---|
| 200 | −1.00000 | 0.00000 | −1.00000 |
| 400 | 0.00000 | 0.21003 | 0.00000 |
| 500 | 0.16500 | 0.35997 | 0.18980 |
| 900 | 1.00000 | 1.00000 | 1.00000 |

- **拉丁**：保留原 tuple，按上表把每个 tuple 的轴区间映射到合并坐标；6 个支撑区域，
  锚点 `−1.000 −0.548 0.000 0.190 0.380 0.658 1.000`。
- **汉字**：Han100 的基形在 w=200，而合并后的基形必须是 w=400。做法是把
  `0.21 × Δ` 折进基形（基形轮廓 + 该值，整数取整），剩下的 `Δ − 折叠量` 存成 tuple。
  于是 u=0 时正好落在 Han100 的 w=400 上，u=±1 时回到两端。

合计 **31,041** 个字形带变体数据（拉丁 1,441 + 汉字 29,600）。

### 3.4 hmtx / vmtx

- 汉字基形被移动后，`hmtx` 的 advance 必须一起移动 `fold[pp2].x − fold[pp1].x`
  （advance 存在 phantom point 里，不是存在 hmtx 里）。
- 拉丁字形统一 `vmtx` 垂直度量：advance 1000，垂直原点按裁剪高度推算；汉字沿用 Han100。

### 3.5 fvar / avar / STAT / name

- `fvar`：单轴 `wght` 200–900，**默认 400**；7 个命名实例
  （Thin 200 / Light 300 / Regular 400 / Medium 500 / Semibold 600 / Bold 700 / Black 900）。
- `STAT`：7 个轴值，400 带 ELIDABLE 标记，省略回退名 = Regular。
- `name`：family `Mizare Serif`，subfamily `Regular`，PS 名 `MizareSerif-Regular`；
  版权行同时署名上游两族；不含 `Source` / `Noto` 保留名。
- `OS/2`：`usWeightClass` 400、`fsSelection` REGULAR、`macStyle` 0；
  `usWinAscent/Descent` 取全字集实测裁剪边界 1331 / 562；
  `sTypo` 与 `hhea` 取拉丁侧 1036 / −335 / 0。

最终 22 张表，38.8 MiB。

## 4. 步骤三：`tools/verify_mizare.py`

逐字重把合并结果与源字体对拍（轮廓点 + advance），并做栅格对照。

| 检查项 | 判据 |
|---|---|
| Latin vs Source @opsz 20，8 个字重 | 每字重最大偏差 ≤ 0.5 单位（实测 0.501） |
| Han vs Han100，8 个字重 | w=200 时全部一致；其余 ≤ 0.5 单位（实测 0.498） |
| 位移未被放大 | `merged@500` 与 `noto@600` 的差 ≤ 输入自身 `han100@500` vs `noto@600` |
| 裁剪 | 最重实例的 yMax/yMin 等于 winAscent/Descent |
| 栅格 | ink 质量差 ≤0.05%（密集 CJK 单例 ~1%）；混合文本 ink 随字重单调增长 |
| 文件 | 逐表校验和 + 整文件校验和 |

`>1.0` 单位的偏差计为 mismatch，正常输出应为 `outline mismatches: 0`。

## 5. 诊断脚本

| 脚本 | 用途 |
|---|---|
| `inspect_fonts.py` | 打印各源字体的表、字形数、轴、avar 片段 |
| `verify_han100.py` | 单独验收 Han100：等腰曲线、等效字重表 |
| `render_check.py` | FreeType 栅格：ink 质量与 ink bbox（不比逐像素） |

## 6. 两个必须守住的约束

这两条都不会在"只比轮廓点"的检查里暴露，但会让成品在某个字重上悄悄错掉：

1. **advance 在 phantom point 里**。折叠基形（或任何移动基形的操作）必须同步修改
   `hmtx[name][0]`，否则基实例仍然用旧 advance。汉字侧曾因此在 `hyphen` 上差 10 单位。
2. **`numberOfContours == 0` 的字形也有字宽响应**。`space`、`uni2002`–`uni200A`、`U+3000`
   的整个字重响应都在 phantom point 上（Source 的空格 248 → 206），跳过它们会把
   每个词间空格冻结在默认宽度（w=900 时每处偏宽 27 单位）。

## 7. 已知取舍

- **不保留 `opsz`**：拉丁固定取 opsz 20；需要光学尺寸时可另建带 `opsz` 轴的版本。
- **无斜体**：Source Serif 4 Italic 未纳入，`ital` 轴需要另做配对。
- **体积**：CJK 全字集导致 38.8 MiB；如需网页使用，建议再裁子集并转 WOFF2。
- **舍入**：每个点最多 0.5 单位的整数舍入误差，来自 gvar 增量只能存整数。
