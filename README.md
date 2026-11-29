# Mizare Fonts

一个文件搞定的中英混排可变字体。**汉字与拉丁共用一个 `wght` 轴**，任一字重下中英文
的视觉重量都对齐，行内混排不需要挂第二个字族。

| 产品 | 产物 | 轴 | 拉丁 | 汉字 |
|---|---|---|---|---|
| **Mizare Serif** | `MizareSerif[wght].ttf` | `wght` 200–900，默认 400 | Source Serif 4（`opsz` 固定 20） | Noto Serif SC，字重响应上移 100 |
| **Mizare Sans** | `MizareSans[wght].ttf` | `wght` 300–700，默认 400，17 档 | Inter（`opsz` 固定 14） | Noto Sans SC |

## 下载

**Mizare Serif v1.0.0** · 31,350 字形 · 38.8 MiB

**[⬇ mizare-serif.ttf](https://github.com/cxykevin/mizare-fonts/releases/download/v1.0.0/mizare-serif.ttf)**

- `wght` 200–900 · 默认 400
- SHA-256：`f235be64aa41aed80b869441dc48d21b0e858fd46544311ffd303980cf92b10a`

**Mizare Sans v1.0.0** · 32,667 字形 · 26.4 MiB

**[⬇ mizare-sans.ttf](https://github.com/cxykevin/mizare-fonts/releases/download/sans-v1.0.0/mizare-sans.ttf)**

- `wght` 300–700 · 默认 400 · 17 个命名实例（25 一档，Light 300 → Bold 700）
- SHA-256：`ec2c5fceb458df22d494866b21156b7dcb7b76e19d891c4d353625a32e54747f`

两个产品各自发版，所以链接固定到 tag 而不是 `latest`。

## 为什么需要它

把中文塞进西文排版时，通常要同时挂两个族，于是有三个问题：

1. **字重不同步**：源字体 400 与 CJK 源字体的 400 视觉重量差约一档
   （Serif 侧 Source Serif 4 与 Noto Serif SC；Sans 侧 Inter 与 Noto Sans SC）；
2. **默认值不对**：Noto Serif SC 的 `fvar` 默认值是 200、Noto Sans SC 是 100，
   不显式写 `font-weight` 就会渲染成极细（这也是很多人第一次用 Noto 觉得"发虚"的原因）；
3. **两个文件**：两次加载、两套行高、两套 name，行内混排还要手动挑字族。

两者都合成一个文件：默认 400，中英同字重同重量，行高与拉丁侧一致。

## 精度

### Mizare Sans

| 对照 | 最大偏差 |
|---|---|
| Latin vs Inter @400（67 个字母数字、2090 个点） | 0.50 单位 = 0.050% em |
| 字宽 vs Inter | 0.49 单位 |
| Han vs Noto Sans SC，17 个字重 × 11 个探针字 | 0 单位（逐点） |
| Han 的 advance / lsb，30,890 字 | 全部一致 |

汉字侧在 300/400/700 三个锚点取的是源字体**真实实例**的轮廓，两端差值直接写成 gvar
区域，因此 u = ±1 精确落在 Noto 的 300 和 700 上，中轴插值误差为 0。

### Mizare Serif

| 对照 | 最大偏差 |
|---|---|
| Latin vs Source Serif 4 @opsz 20 | 0.501 单位 |
| Han vs Han100 | w=200 时 61/61 完全一致；其余字重 ≤0.498 单位 |
| 栅格 ink 质量 | ≤0.05%（密集 CJK 单例 ~1%，来自半单位舍入） |

详见 `BUILD.md` 的「验收」。

## 已知取舍

- **网格**：可变字体只能有一个设计网格。Sans 沿用了汉字侧的 1000 网格，Inter 原本是
  2048，所以拉丁逐点有 ≤0.5 单位的取整差（0.05% em，96px 下 <0.05px）。要精确为 0
  需整个字体改用 2048 网格，那样汉字反过来承担 0.024% em 的取整。
- **`opsz` 固定**：Sans 的 Latin 固定在 Inter 的 Text 切（14）。浏览器与系统会按字号
  把真 Inter 自动切到 Display 切（32），两者在大字号下观感不同（逐点差最大 6.8% em、
  字宽最多差 14%）；正文尺寸下 Inter 也是 14，二者一致。

## 生成

字体文件不入库（见 `.gitignore`），按 `BUILD.md` 自行生成：

```bash
python3 -m pip install fonttools pillow
# 源字体放到对应位置，见 BUILD.md 第 1 节 / tools/ 里的路径常量

# Mizare Serif
python3 tools/han_shift.py       # Noto Serif SC -> NotoSerifSC-Han100
python3 tools/merge_mizare.py    # 合并 -> MizareSerif[wght].ttf
python3 tools/verify_mizare.py   # 验收：逐字重对拍源字体

# Mizare Sans
python3 tools/merge_sans.py      # 合并 -> MizareSans[wght].ttf（约 4 分钟）
python3 tools/verify_sans.py     # 验收：17 个字重逐点对拍源字体
```

`tools/verify_sans.py` 接受一个可选的字体路径，档位表直接取自 `merge_sans.WEIGHTS`，
不会和构建脚本不同步。

## 目录

```
tools/          生成与验收脚本（路径按仓库根解析，可在任意目录运行）
BUILD.md        生成方法：源文件、算法、坐标、容差、已知取舍
LICENSE         SIL Open Font License 1.1
```

## 许可

SIL Open Font License 1.1，全文见 `LICENSE`。

- Mizare Serif 是 Source Serif 4（© Adobe）与 Noto Serif SC（© Adobe / Google）的修改版本；
- Mizare Sans 是 Inter（© The Inter Project Authors）与 Noto Sans SC（© Adobe / Google）的修改版本。

上游保留字体名 `Source`、`Noto` 均未被使用，产品命名为 `Mizare Serif` / `Mizare Sans`。
