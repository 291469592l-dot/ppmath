# HKDSE Maths (2012–2025) 题型演变交互看板 & 原版 PDF 自动裁切拼接引擎

一套专为 **HKDSE 数学必修部分（Compulsory Part）** 备课与冲星打造的可视化交互工具：  
在线浏览 **2012–2025 共 14 年** 题型演变趋势、考评局（HKEAA）官方考生表现报告（CP）易错点与 78 道「杀手 MC」；在本地配合自备原版真题 PDF，可**一键勾选、排序并自动裁切拼接出可打印 A4 高清讲义 PDF**。

> 🌐 **在线交互看板（开启 GitHub Pages 后可用）**：  
> https://291469592l-dot.github.io/ppmath/

---

## ✨ 核心功能

1. **14 年题型演变交互看板 (`index.html`)**
   - 覆盖 2012–2025 年全部 **267 道 Paper 1 长问答** 与 **78 道 Paper 2 官方低答对率「杀手 MC」**；
   - 按 15 大核心专题统计近年（2020–2025）与早期（2012–2019）分值权重对比、压轴题（Section B）演变热力图；
   - 每道题均整理了 HKEAA 考生表现报告（CP）评级与高频失分陷阱；
   - 支持自由勾选题目、**▲ / ▼** 调整讲义顺序、一键载入冲星推荐题单、导出纯文本题单。

2. **原版 PDF 自动裁切拼接引擎 (`HKDSE_PDF_讲义生成器.py`)**
   - **纯本地运行**（`127.0.0.1:8765`），零云端上传；
   - **覆盖率**：Paper 1 逐题裁切 **267/267（100%）**、看板杀手 MC **78/78（100%）**、官方 Marking Scheme **251/267（94%，2022–2025 100%）**；
   - **自动去答题横线与边栏字**：裁切 Paper 1 时自动剥离原卷横线与 `"Answers written in the margins..."` 边栏文字，可选择「精简留白框」「紧凑排版」或「保留原卷答题线」；
   - **旋转扫描件自动纠偏**：采用 250 DPI 正立高精渲染，彻底修复历年带 `/Rotate` 旋转标记的扫描卷；
   - **字体子集化压缩**：自动对内嵌中文字体做子集化，11 页高清讲义仅 **~2 MB**，方便打印与微信直发；
   - **完整讲义排版**：支持自定义讲义标题、自动封面与目录、官方 Marking Scheme 附录、HKEAA CP 避坑提示框。

---

## 🚀 快速开始（本地启用 PDF 一键裁切）

> 💡 如果你只想浏览 14 年题型演变、查考频与 CP 错因，直接打开网页或本地双击 `index.html` 即可，无需安装任何环境。

### 1. 克隆仓库

```bash
git clone https://github.com/291469592l-dot/ppmath.git
cd ppmath
```

### 2. 放入您合法获取的原版真题 PDF（BYO-PDF）

由于版权原因，本仓库**不包含任何考评局原版真题 PDF**。请将您自备的历年 PDF 按年份文件夹放在项目根目录中（支持 `2025/2025 P1.pdf` 或 `2025/P1.pdf` 两种命名）：

```text
ppmath/
├── index.html
├── HKDSE_PDF_讲义生成器.py
├── hkdse_pdf_crop_index.json
├── 启动_HKDSE备课看板与PDF生成器.bat
├── 2025/
│   ├── 2025 P1.pdf   (或 P1.pdf)
│   ├── 2025 P2.pdf   (或 P2.pdf)
│   └── 2025 MS.pdf   (或 MS.pdf)
├── 2024/
│   └── ...
└── 2012/
    └── ...
```

### 3. 一键启动

- **Windows**：直接双击 `启动_HKDSE备课看板与PDF生成器.bat`  
  - 若已安装 [`uv`](https://docs.astral.sh/uv/)，会自动零配置拉起 `pymupdf` 并打开浏览器；
  - 若使用标准 Python，先执行 `pip install -r requirements-local.txt`，再双击 `.bat` 即可。
- **macOS / Linux**：
  ```bash
  chmod +x start_mac_linux.sh
  ./start_mac_linux.sh
  ```

启动后浏览器会自动打开 `http://127.0.0.1:8765/`，右上角显示 **`🟢 PDF 裁切引擎已就绪`**，即可勾选题目并一键导出 PDF 讲义（自动下载并同步保存到 `生成讲义/` 文件夹）。

---

## 📂 项目结构

| 文件 | 说明 |
| :--- | :--- |
| `index.html` | HKDSE 2012–2025 题型演变交互看板（同时作为 GitHub Pages 首页） |
| `HKDSE_PDF_讲义生成器.py` | PyMuPDF 高清裁切拼接引擎 & 本地 HTTP 服务 |
| `hkdse_pdf_crop_index.json` | 14 年 Paper 1 / Paper 2 / MS 归一化坐标索引（纯坐标数据，不含题图） |
| `启动_HKDSE备课看板与PDF生成器.bat` | Windows 一键启动脚本（优先 `uv`，自动回退 `py`/`python`） |
| `start_mac_linux.sh` | macOS / Linux 一键启动脚本 |
| `requirements-local.txt` | 本地 PDF 引擎的 Python 依赖（仅需 `pymupdf`） |

---

## ⚖️ 版权与免责声明 (Copyright Notice)

- 本仓库仅包含原创交互界面代码、PDF 裁切排版脚本、人工整理的教学分析摘要与归一化坐标元数据，**不包含任何香港考试及评核局（HKEAA）受版权保护的原版试卷、评分参考或考生表现报告 PDF 文件**。
- 使用者需自行通过合法途径获取 HKDSE 历届试题，并仅限于个人学习或合规教学备课用途。
- 本项目源代码采用 [MIT License](LICENSE) 开源。
