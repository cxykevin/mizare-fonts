# Mizare Serif

一个文件搞定的中英混排衬线体：**汉字与拉丁共用一个 `wght` 轴（200–900，默认 400）**，
任一字重下中英文的视觉重量都对齐。

- 拉丁：Source Serif 4（`opsz` 固定在 20）
- 汉字：Noto Serif SC，字重响应整体上移 100（见 `BUILD.md`）
- 产物：`MizareSerif[wght].ttf` —— 31,350 字形 / 22 张表 / 38.8 MiB

## 下载

预编译版本在 Release 里，文件名 `mizare-serif.ttf`（38.8 MiB）：

**[⬇ mizare-serif.ttf](https://github.com/cxykevin/mizare-fonts/releases/latest/download/mizare-serif.ttf)**

- v1.0.0 · `wght` 200–900 · 默认 400
- SHA-256：`f235be64aa41aed80b869441dc48d21b0e858fd46544311ffd303980cf92b10a`

## 为什么需要它

把中文塞进西文排版时，通常要同时挂两个族，于是有三个问题：

1. **字重不同步**：Source Serif 的 400 与 Noto Serif SC 的 400 视觉重量差约一档；
2. **默认值不对**：Noto Serif SC 的 `fvar` 默认值是 200，不显式写 `font-weight`
   就会渲染成极细（这也是很多人第一次用 Noto 觉得"发虚"的原因）；
3. **两个文件**：两次加载、两套行高、两套 name，行内混排还要手动挑字族。

Mizare Serif 合成一个文件：默认 400，中英同字重同重量，行高与拉丁侧一致。

## 精度

每个字重下，字形与对应源字体逐点一致，只差整数舍入（**≤0.5 单位**）：

| 对照 | 最大偏差 |
|---|---|
| Latin vs Source Serif 4 @opsz 20 | 0.501 单位 |
| Han vs Han100 | w=200 时 61/61 完全一致；其余字重 ≤0.498 单位 |
| 栅格 ink 质量 | ≤0.05%（密集 CJK 单例 ~1%，来自半单位舍入） |

详见 `BUILD.md` 的「验收」。

## 生成

字体文件不入库（见 `.gitignore`），按 `BUILD.md` 自行生成：

```bash
python3 -m pip install fonttools pillow
# 先把两个源字体放到仓库根，见 BUILD.md 第 1 节

python3 tools/han_shift.py       # Noto Serif SC -> NotoSerifSC-Han100
python3 tools/merge_mizare.py    # 合并 -> MizareSerif[wght].ttf
python3 tools/verify_mizare.py   # 验收：逐字重对拍源字体
```

## 目录

```
tools/          生成与验收脚本（路径按仓库根解析，可在任意目录运行）
BUILD.md        生成方法：源文件、算法、坐标、容差、已知取舍
LICENSE         SIL Open Font License 1.1
```

## 许可

SIL Open Font License 1.1，全文见 `LICENSE`。

Mizare Serif 是 Source Serif 4（© Adobe）与 Noto Serif SC（© Adobe / Google）的
修改版本；上游保留字体名 `Source`、`Noto` 未被使用，本族命名为 `Mizare Serif`。
