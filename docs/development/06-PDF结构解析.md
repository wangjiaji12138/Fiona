# 6. PDF 结构解析：阅读顺序、章节、表格候选与原文坐标

更新日期：2026-10-18。实际验证环境：Linux / Bash，Conda `fiona`，Python 3.14.8，PyMuPDF 1.28.2。本功能已实现无需模型的结构候选解析；复杂表格、公式恢复与 OCR 仍未实现。整体状态查 [README](../../README.md)。

**质量说明：当前启发式结构后端尚未通过真实论文结构验收。** 第 8.5 节记录了 ASTGCN 的标题误拆、图内标签串流和表格误检/漏检；测试通过与字符完整不代表结构正确。参考仓库如何处理这些问题及建议调整，见[固定版本源码调研](../reviews/2026-10-18-PDF解析参考仓库源码调研.md)。

**本专题的学习方式：** 遵循[全项目学习路线](../../项目开发文档.md#11-学习导向的开发流程)，从原 PDF 的 `span → line → block` 出发，观察一页的中间数据，学习区域划分、合并、排序与章节组织，再理解这些函数怎样接入解析脚本和后续切块。当前实现中的错误用于追踪具体处理步骤；本次已围绕 ASTGCN 的多行标题完成一小步修复，观察与实现步骤见第 5.6 节，再继续展开图文归属和表格。参考组件用于比较思路及说明可复用的职责，具体选择结合本步要掌握的内容决定。

## 1. 本次解决什么问题

基础解析把一页压成字符串。双栏论文可能左右交错；章节标题和正文混在同一 PDF 块内；表格方法名、数据集、指标和数值可能失去对应关系。后续切块若只按字符长度切，很容易把这些错误固化为可检索证据。

本次在解析阶段保存更多可核对的信息，让后续模块能选中一段文字并定位其物理页和矩形，也能发现哪些表格尚不能可靠使用。

|项目|输入、产物与验收方式|
|---|---|
|输入|`configs/pdf_files.json` 的文档映射与 `data/raw/registered/` 内已登记 PDF|
|输出|每份 PDF 一份 JSONL，每行仍是一页，额外包含有序文字块、章节候选、表格候选、栅格图片位置与提示|
|正式输出位置|`data/parsed/<doc_id>.jsonl`；本教程优先使用临时目录|
|完成标志|脚本可运行；物理页序连续；块可回到原页；基础模式可复现；失败不遗留半份输出；真实失败项有记录|
|边界|水平文字的常见单栏、双栏电子 PDF；不执行 OCR，不识别图像语义，不保证任意布局或表格可直接问答|

链路位置是“登记 → **结构解析与核对** → 切块 → 检索 → 回答”。本次没有实现切块、索引或补齐作者/版本元数据；来源清单保持原样。

## 2. 理解结构候选与方案取舍

### 2.1 页面、行、块和章节

PDF 保存的是字形及绘制位置。一个视觉段落不一定恰好对应一个原生块；章节编号和标题甚至会被保存为两条同行文字。本实现读取 PyMuPDF 的 `dict` 层级，得到块、行、字体片段和坐标，再按规则重组。

- **行**保存文字及其矩形，是位置核对的较细粒度单位。
- **块**合并同一原生块内连续、同类且同栏的文字行；标题与正文分开。
- **章节路径**按阅读顺序遇到的标题继承到后续块，跨页延续，空文字页不清空。
- **候选**意味着需要核对。浮动图表在页面上的位置可能与正文提及顺序不同，继承到的章节不能作为语义归属的认证。

结构字段和状态的唯一规范见[项目开发文档第 6.4 节](../../项目开发文档.md#64-页面解析与批量输出约定)。本教程侧重实现原因、操作和结果解读。

### 2.2 为什么先复用 PyMuPDF

当前环境已经安装 PyMuPDF，具备文字坐标、字体信息、图片位置和表格检测接口。本阶段不增加依赖、不下载模型、不调用外部 API，先建立可重复的结构基线。Docling 保留为复杂布局的后续候选，本次未安装或验证它。

这一取舍的成本是：标题识别依赖字体与规则；阅读顺序只覆盖常见布局；原生表格检测可能漏检或合并多行、多级列头。因此不能把“表格检测到了”当成“实验事实已经正确恢复”。

### 2.3 为什么保留原文字与表格两种表达

`text` 由有序 `blocks` 的文字连接而成；检测到表格后，原文字仍保留。`tables` 另存检测器提供的二维单元格及位置。这样检测失败时仍能回到原始文字排查。

两者有重叠，下游不能将全部 `blocks.text` 与全部 `tables.rows` 简单相加。后续切块应先核对表格，再选择使用单元格表示，并按文字行坐标处理表外内容；一个 `block_id` 关联表格不代表其全部文字都属于表内。

## 3. 准备环境、输入与隔离目录

**操作位置：服务器 Bash，项目根目录。** 首次安装见[环境搭建教程](01-环境搭建.md)，登记流程见[统一登记教程](04-统一登记与来源清单.md)。

```bash
cd /data2/wangjiaji/Fiona
conda activate fiona
python -c "import sys, fiona, pymupdf; print(sys.executable); print(sys.version); print(fiona.__file__); print(pymupdf.__version__)"
python scripts/parse_pdf.py --help
```

解释器应属于 `fiona` 环境，项目模块应来自本仓库的 `src/fiona/`。当前验证版本为 Python 3.14.8、PyMuPDF 1.28.2；依赖声明与锁文件没有变化，无需重新安装。

先创建独立目录。后面命令在同一个终端使用该变量：

```bash
FIONA_STRUCTURE_CHECK_DIR="$(mktemp -d /tmp/fiona-structure.XXXXXX)"
export FIONA_STRUCTURE_CHECK_DIR
printf '%s\n' "$FIONA_STRUCTURE_CHECK_DIR"
```

保存打印出的路径；新开终端后需重新设置变量。目录内再次运行同模式、同文档会替换同名 JSONL。省略 `--output-dir` 时会写入正式 `data/parsed/`，重跑将替换对应正式结果，核对阶段请保留该参数。

检查代表文档已登记：

```bash
python - <<'PY'
import json
from pathlib import Path
mapping = json.loads(Path('configs/pdf_files.json').read_text())
for doc_id, relative_path in mapping.items():
    if any(name in doc_id for name in ('PDFormer', 'STAEformer', 'Attention Is All You Need')):
        source = Path('data/raw') / relative_path
        print(doc_id, source.is_file(), source)
PY
```

本教程使用现有配置中的规范化 ID。若输入缺失，先完成登记，不能通过修改解析脚本猜测路径。旧 IDE 标签中的含空格连字符名称可能已被迁移，实际以当前配置为准。

## 4. 文件与关键调用关系

|文件|职责与主要入口|
|---|---|
|[structure.py](../../src/fiona/parsing/structure.py)|`iter_structured_pages()` 管理文档与页面生命周期；`StructuredPdfPage` 保存结构结果|
|[pdf.py](../../src/fiona/parsing/pdf.py)|复用 `PdfPage`、打开文件与空白规范化逻辑；原 `iter_pages / extract_pages / extract_text` 行为保持基础模式|
|[parse_pdf.py](../../scripts/parse_pdf.py)|解析 `--mode / --table-strategy`，选择迭代器，写 JSONL、临时替换和批处理汇总|
|[test_pdf_structure.py](../../tests/test_pdf_structure.py)|生成布局真值明确的合成 PDF，回归双栏、章节、表格、空页、图片、旋转与失败保护|
|[项目开发文档](../../项目开发文档.md#64-页面解析与批量输出约定)|统一维护输出契约、状态、字段与能力限制|

调用顺序为：`main → parse_pdf → iter_structured_pages → 提取行/识别布局/检测表格/排序块/继承章节/关联图表 → 页面记录 → 原子替换`。所有结构算法放在 `src/fiona/parsing/`，脚本只负责调度和落盘。

## 5. 逐步拆解实现

### 5.1 提取行与估计正文基准字号

**目的：** 保留文字位置，并让标题判断有可参照的正文样式。

**编辑位置：** `structure.py` 的 `_lines()`。

调用 `get_text('dict')`，关闭图片字节提取，逐个读取文字块中的行和 spans。每行保存规范化文字、bbox、主要字号、是否大部分为粗体、方向和原生块编号。字号采用字符数加权计数，避免一个小上标主导整行。

正文基准优先取较长、主要是字母、非粗体的水平字体片段；没有合适片段才退回全部字号计数。真实 STAEformer 的实验页包含大量小号表格文字，若直接选全部字符中最多的字号，会误把正文判断成标题。

同行章节编号和名称若在同一原生块中、字体与几何关系满足规则，会合并，例如 `3.1` 与 `Encoder and Decoder Stacks`。只添加分隔空格，不补写原文。

**成功标志：** 后面的字符检查保持非空白字符总量一致；章节编号与名称一起进入章节候选。

### 5.2 识别双栏并设置阅读顺序

**目的：** 常见双栏页先读左栏，再读右栏，保留通栏内容的位置。

**编辑位置：** `_gutter()`、`_blocks()` 与 `_reading_order()`。

只在页面中部两侧都存在足够多的长水平行、栏间有间隙且纵向有重叠时启用双栏。没有充分几何支持时按单栏处理。短公式和图内标签不独立决定栏间隙。

同一原生块按行拆分后，根据类型和栏位置合并。通栏标题、通栏图注将页面分成若干纵向区域，每区先左后右。检测到的通栏表格也作为整体排序，避免左栏正文插入表格左右半部之间。

这里没有学习型布局模型。三栏、侧栏、旋转文字、浮动图和漏检通栏表仍可能造成顺序问题；每页始终保留结构启发式核对提示。页边和脚注文字保留，不按“看起来不重要”自动删除。

**成功标志：** 双栏合成测试中左栏最后一行位于右栏第一行之前；通栏表格最后一行位于两栏正文之前。真实 PDF 还需目视核对。

### 5.3 区分标题、图注和正文并继承章节

**目的：** 为后续按章节切块提供候选上下文。

**编辑位置：** `_kind()` 和 `iter_structured_pages()`。

标题识别综合章节编号、常见章节名、正文基准字号、粗体比例和文本长度。纯数字、粗体表格数值、单字母图标签不作为章节。首个已知正文标题之前的作者等文字不写入章节路径。图注要求 `Figure 1:`、`Table 2:` 这类前缀及标点；正文中的 `Fig. 2 shows ...` 不当作图注。

数字编号决定层级；未编号标题依赖字号估计层级。章节路径随页面阅读顺序更新，空页只产生空记录，不清空上下文。规则不理解浮动图表语义，也不会凭标题推断表格对应的数据集、任务或设置。

**成功标志：** PDFormer 的 `Methods → Data Embedding Layer`、STAEformer 的 `3 METHODOLOGY → 3.1 Embedding Layer` 可以从输出中看到；数值 `18.321` 不进入章节路径。

### 5.4 保存表格候选与位置映射

**目的：** 在仍可回到原文的前提下保留检测器给出的行列关系。

**编辑位置：** `_tables()` 与 `_link_tables()`。

默认 `find_tables(strategy='lines')`；只保留至少两行两列的候选。将检测器对象立即转成普通 Python 数据，因为表格对象依赖仍然打开的页面。保存行列、单元格矩形、检测表头及其是否位于表外的信息。

单元格字符串只做空白清洗，内部换行保留，`null`、空串、`N/A` 和 `-` 分别保留。没有为数据集、指标或单位自动补字段，也不把合并单元格机械拆成“已确认”的方法行。

同页表注按横向重叠和纵向距离关联；文字行中心位于表内的块记录在 `block_ids`。关联是几何候选，未知表注为 `null`。全部表格标记 `needs_review=true`。

**成功标志：** 合成规则表准确保留表头、N/A、破折号与单元格位置；PDFormer 的真实复杂表格保留合并内容并提示核对，不宣称恢复为逐方法逐指标事实。

### 5.5 图片、公式提示与失败保护

**目的：** 保留不确定性，避免悄悄丢失检测失败信息。

图片通过 `get_image_info()` 保存栅格图片位置和像素尺寸，不保存图像字节，不进行 OCR。矢量图可能没有图片记录；图注可保留，但图注矩形不是整幅图的边界。

公式字体或特定数学符号触发提示，保留原始文字、编号和周边行，不生成 LaTeX。公式检测未触发也不能证明没有公式。

打开失败、加密文件和文字解析异常会使该文件失败；其他文档继续。表格或图片检测异常则保留文字并写入对应失败提示，需检查 `warnings`。JSONL 先写同目录临时文件，处理完成后替换目标，异常时清理临时文件。

沿用的例外行为是：全部页无文字仍保存空页记录并返回失败，可能替换旧输出。因此验证始终使用临时目录。

### 5.6 学习小步：从原始文字行合并完整标题（结构规则版本 2）

这一节是动手阅读的入口。只围绕 ASTGCN 的两行标题，走一遍“观察原始数据 → 设计小函数 → 接入现有模块 → 查看结果”的开发过程。完成后应能解释：为什么 PDF 原生块不能直接代表章节、如何用样式和坐标组织文字、代码应该接在哪一层，以及怎样保留合并前的位置。

#### 5.6.1 先看原始输入，理解 span、line 和 block

**位置：项目根目录，Bash 终端。** 使用已有 Conda 环境；以下命令只读取原 PDF。

```bash
conda activate fiona
python - <<'PY'
import json
from pathlib import Path
import pymupdf
mapping = json.loads(Path('configs/pdf_files.json').read_text())
doc_id = 'AAAI-2019-Attention Based Spatial-Temporal Graph Convolutional Networks for Traffic Flow Forecasting'
targets = {'Attention Based Spatial-Temporal Graph', 'Convolutional Networks',
           'Fig. 3 presents the overall framework of the ASTGCN'}
with pymupdf.open(Path('data/raw') / mapping[doc_id]) as doc:
    raw = doc[2].get_text('dict', flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
    for block_index, block in enumerate(raw['blocks']):
        if block['type'] != 0:
            continue
        for line in block['lines']:
            text = ''.join(span['text'] for span in line['spans'])
            if text in targets:
                print('block:', block_index, 'text:', text)
                print('bbox:', [round(v, 3) for v in line['bbox']])
                print('spans:', [(s['font'], round(s['size'], 3), s['flags'])
                                 for s in line['spans'] if s['text'].strip()])
PY
```

这里的三个层级分别表示：

- `span`：具有一组字体属性的文字片段。一行中混入不同字体时，可能有多个 span。
- `line`：PDF 提取器组织出的文字行，包含 spans 和行矩形。
- `block`：提取器组织的原生块，包含若干行；它与我们要建立的章节或段落不是一一对应关系。

本次真实输出的标题部分如下：

|内容|原生块编号|字体|原始字号|行 bbox|
|---|---:|---|---:|---|
|Attention Based Spatial-Temporal Graph|26|NimbusRomNo9L-Medi|11.955|[333.193, 54.787, 544.310, 66.742]|
|Convolutional Networks|27|NimbusRomNo9L-Medi|11.955|[376.841, 68.734, 500.661, 80.689]|

第二行标题与后面的正文同属原生块 27，正文的字号约 9.963、字体为 NimbusRomNo9L-Regu。可见只按原生块合并，会既漏掉完整标题，又可能吞入正文。

#### 5.6.2 从观测推导合并条件

bbox 的四个数字为左、上、右、下，单位是 PDF point。计算两行的水平中心及行间距：

```text
第一行中心 = (333.193 + 544.310) / 2 ≈ 438.752
第二行中心 = (376.841 + 500.661) / 2 ≈ 438.751
行间距     = 68.734 - 66.742 = 1.992
```

两行同字体、同字号、同栏、中心对齐且距离很近，这些是合并候选的依据。还要防止把 `1 Methods` 和 `2 Results` 等独立章节合在一起，因此编号和已知独立章节名应优先阻止合并。

本次规则采用：阅读顺序相邻的两个 `heading`，栏号与层级相同，主字体与粗体状态一致、字号差不超过 0.3 pt；第二行整体向下，字形框间距在 `[-0.25 × 字号, 0.6 × 字号]` 之间，左边缘或水平中心差不超过 `0.5 × 字号`；下一行没有新章节编号或已知独立章节名。

这些是可以解释和调整的启发式参数，不是 PDF 标准。负的间距下限是因为某些字体的字形外框会轻微重叠，即使两行基线已经分开。规则仍无法仅靠几何关系区分所有紧邻、同样式且未编号的独立标题；遇到这类页面，继续记录原数据再研究区域表示。

#### 5.6.3 代码放在哪里，为什么这样拆

**编辑位置：** [structure.py](../../src/fiona/parsing/structure.py)。这属于解析过程中的文字组织，不属于命令行参数处理，因此不把算法写进 `scripts/parse_pdf.py`。

|函数|本步职责|
|---|---|
|`_lines()`|额外记录每行按字符数加权的主要字体；原有主要字号、粗体状态与坐标继续保留|
|`_blocks()`|先产生标题候选和正文块，保留内部 `_style`，暂不要求原生块等于语义块|
|`_heading_continues()`|只判断相邻两块能否作为一个标题，不写文件，不更新章节|
|`_merge_heading_blocks()`|遍历有序块、调用判断函数，将满足条件的标题文字和位置组合起来|
|`iter_structured_pages()`|先完成块排序与标题合并，再给块编号并继承章节路径|

合并时只改变三项：`text` 用空格连接；`bbox` 取所有行矩形的包围框；`lines` 保留两行的原文字和坐标。内部 `_style` 在序列化前删除，不改变下游页面记录的字段结构。

接入点必须在章节继承之前。对应调用关系为：

```text
parse_pdf.py
  → iter_structured_pages()
    → _lines()：取文字行和样式
    → _blocks()：生成候选块
    → _reading_order()：排序
    → _merge_heading_blocks()：合并标题
    → 分配 block_id、继承 section_path
  → 写 JSONL
```

如果先按两行分别更新章节路径，再在输出末尾拼接标题，就会留下已经写错的正文上下文。处理步骤的先后也是搭模块时需要主动设计的内容。

脚本只从解析模块导入 `STRUCTURE_VERSION`，把规则版本 2 写入输出，避免算法与脚本各维护一个版本数字。格式 `schema_version` 仍是 2；它与算法规则版本是两件事。

#### 5.6.4 直接观察合并前后，不依赖旧版本代码

**位置：项目根目录、已激活的 `fiona` 环境。** 此程序在同一次读取中展示两个中间阶段，不保存或修改 PDF，也不覆盖解析文件。

```bash
python - <<'PY'
import json
from pathlib import Path
import pymupdf
from fiona.parsing.structure import (
    _lines, _gutter, _blocks, _reading_order, _merge_heading_blocks,
)
mapping = json.loads(Path('configs/pdf_files.json').read_text())
doc_id = 'AAAI-2019-Attention Based Spatial-Temporal Graph Convolutional Networks for Traffic Flow Forecasting'
with pymupdf.open(Path('data/raw') / mapping[doc_id]) as doc:
    page = doc[2]
    lines, body_size = _lines(page)
    gutter = _gutter(lines, page.cropbox.width)
    blocks = _blocks(lines, body_size, 3, page.cropbox.width, page.cropbox.height, gutter)
    ordered = _reading_order(blocks, gutter, [])
    print('合并前：')
    for block in ordered:
        if block['type'] == 'heading' and block['bbox'][0] > 310:
            print(block['text'], '原始行数:', len(block['lines']))
    merged = _merge_heading_blocks(ordered)
    print('合并后：')
    for block in merged:
        if block['type'] == 'heading' and block['bbox'][0] > 310:
            print(block['text'], '原始行数:', len(block['lines']), 'bbox:', block['bbox'])
PY
```

这里传入空的表格候选是为了单独观察文字组织阶段；完整解析仍按原流程检测表格。内部函数用于本节理解中间步骤，下游代码仍使用 `iter_structured_pages()` 或脚本入口。

本次实际输出的关键变化是：

```text
合并前：
Attention Based Spatial-Temporal Graph 原始行数: 1
Convolutional Networks 原始行数: 1
合并后：
Attention Based Spatial-Temporal Graph Convolutional Networks 原始行数: 2
bbox: [333.193, 54.787, 544.31, 80.689]
```

#### 5.6.5 将这一小步接回脚本，查看章节路径

先创建隔离目录，再运行原有入口。重跑会替换该临时目录里的同名 JSONL；正式 `data/parsed/` 中的旧产物保留。

```bash
FIONA_HEADING_CHECK_DIR="$(mktemp -d /tmp/fiona-heading-learning.XXXXXX)"
export FIONA_HEADING_CHECK_DIR
python scripts/parse_pdf.py \
  --doc-id 'AAAI-2019-Attention Based Spatial-Temporal Graph Convolutional Networks for Traffic Flow Forecasting' \
  --output-dir "$FIONA_HEADING_CHECK_DIR"

python - <<'PY'
import json
import os
from pathlib import Path
file = next(Path(os.environ['FIONA_HEADING_CHECK_DIR']).glob('AAAI-2019-*.jsonl'))
page = json.loads(file.read_text().splitlines()[2])
print('规则版本:', page['parser']['structure_version'])
for block in page['blocks']:
    if block['text'].startswith(('Attention Based Spatial-Temporal Graph', 'Fig. 3 presents')):
        print(block['block_id'], block['type'])
        print('section_path:', block['section_path'])
        print('原始行数:', len(block['lines']))
PY
```

本次实际结果：标题为 `p0003_b0034`，有两条原始行；后面的说明正文为 `p0003_b0035`，其章节路径是 `["Attention Based Spatial-Temporal Graph Convolutional Networks"]`。第 4、5 页相关块也继承完整标题。块合并后页内顺序编号会变化，不能继续用旧块 ID 充当永久原文标识。

#### 5.6.6 用检查解释行为与边界

[结构测试](../../tests/test_pdf_structure.py) 新增两组例子：一组直接记录上述真实标题行的字体和矩形，重现跨原生块合并；另一组生成小 PDF，检查标题和正文是否分开、完整章节是否继承，以及紧邻的编号章节、常见独立章节和距离较大的标题是否保持分开。

```bash
conda run -n fiona python -m unittest discover -s tests -v
```

本次运行与检查记录：

- 日期为 2026-10-18，解释器为 Conda `fiona` 的 Python 3.14.8，PyMuPDF 1.28.2，无新增依赖。
- 用 ASTGCN 和 STAEformer 两个已登记 ID，通过脚本分别输出到 `/tmp/fiona-heading-learning-20261018/before` 与 `after`；`before` 在修改前运行，`after` 在修改后运行。每次命令都传两个完整 ID，并用 `--output-dir` 指定对应目录。
- ASTGCN 第 3 页由两个标题块变成一个，正文及后续页面继承完整标题。STAEformer 的有序文字块和章节路径与修改前逐项相同。
- 两篇共 13 页的物理页码和非空白字符计数保持一致。这个检查用于发现合并过程中丢字或重复文字，不证明其他结构都正确。
- 执行上述测试命令，最终 39 项通过，其中本步新增 2 项；本步没有重新处理全部 44 篇论文。

当前仍保留 ASTGCN 第 3 页的假表格和第 7 页 Table 1 漏检，图内标签问题也未处理。它们是下一步研究区域归属与排序的数据。先确认这一小步的输入、函数和输出能解释清楚，再继续展开。

## 6. 输入输出与重要参数

### 6.1 两种模式

|参数|何时使用与影响|
|---|---|
|`--mode structured`|默认；写结构版本 2 页面，附阅读顺序、位置、表格和限制提示|
|`--mode basic`|复现旧整页文本与四个主要字段，不做结构识别|
|`--table-strategy lines`|默认；使用页面绘图线检测表格|
|`--table-strategy lines_strict`|忽略部分无边框矩形绘图的干扰，仍需检查漏检|
|`--table-strategy text`|按文字对齐检测，可能误认正文和错误分列，应放到单独临时目录对照|
|`--doc-id`|选择已登记文档，可传多个；完整标题加引号|
|`--keyword`|只打印匹配页及最多三页片段，仍写入全部页面|
|`--output-dir`|指定输出目录；同名重跑会替换该目录中的同名 JSONL|

`--mode basic --table-strategy ...` 会报参数错误，避免无效参数被静默忽略。模式变化不影响来源清单与原 PDF。

### 6.2 如何读结构记录

以下为格式示意，坐标、ID 与文字均是解释字段的占位样例，并非真实论文摘录：

```json
{
  "doc_id": "paper_example_v1",
  "page_number": 4,
  "text": "2 Methods\n\nOriginal method context.",
  "status": "extracted",
  "schema_version": 2,
  "parser": {"mode": "structured", "engine": "pymupdf", "engine_version": "1.28.2", "structure_version": 2, "table_strategy": "lines"},
  "width": 600.0,
  "height": 800.0,
  "rotation": 0,
  "layout": "two_column",
  "blocks": [
    {"block_id": "p0004_b0001", "order": 1, "type": "heading", "text": "2 Methods", "bbox": [40, 60, 160, 75], "column": 0, "heading_level": 1, "lines": [{"text": "2 Methods", "bbox": [40, 60, 160, 75]}], "section_title": "2 Methods", "section_path": ["2 Methods"]},
    {"block_id": "p0004_b0002", "order": 2, "type": "paragraph", "text": "Original method context.", "bbox": [40, 90, 270, 105], "column": 0, "heading_level": null, "lines": [{"text": "Original method context.", "bbox": [40, 90, 270, 105]}], "section_title": "2 Methods", "section_path": ["2 Methods"]}
  ],
  "tables": [],
  "images": [],
  "warnings": ["structure_heuristic_review_required"]
}
```

`page_number` 始终是从 1 开始的物理页序。bbox 使用未旋转页面坐标，以 PDF point 表示，不是截图像素；页面预览若缩放或旋转，需要相应的坐标变换。章节候选未知时 `section_title=null`、`section_path=[]`。空文字页仍保存记录，状态为 `empty` 并附原因和提示。

表格完整字段和提示含义以[统一契约](../../项目开发文档.md#641-结构模式页面格式schema_version2)为准。表格小数没有被转成浮点数，单位、百分比符号、缺失值均保留原字符串；解析结果没有自动计算改善率或判断方法排名。

## 7. 完整运行与查看结果

### 7.1 用同一论文对照结构与基础模式

**操作位置：项目根目录，使用第 3 节的终端与变量。**

```bash
python scripts/parse_pdf.py \
  --doc-id 'AAAI-2023-PDFormer-Propagation Delay-Aware Dynamic Long-Range Transformer for Traffic Flow Prediction' \
  --output-dir "$FIONA_STRUCTURE_CHECK_DIR/structured"

python scripts/parse_pdf.py --mode basic \
  --doc-id 'AAAI-2023-PDFormer-Propagation Delay-Aware Dynamic Long-Range Transformer for Traffic Flow Prediction' \
  --output-dir "$FIONA_STRUCTURE_CHECK_DIR/basic"
```

两个目录各有一份 9 行 JSONL。结构模式会输出块、表格、图片与含提示的页数；这里的表格和图片都是检测记录数，并非人工确认的图表数量。每页均有启发式提示，因此“含提示页数等于总页数”属于设计行为，不是所有页面解析失败。

查看第 2 页顺序、章节和第 5 页表格：

```bash
python - <<'PY'
import json
import os
from pathlib import Path
root = Path(os.environ['FIONA_STRUCTURE_CHECK_DIR'])
file = next((root / 'structured').glob('*PDFormer*.jsonl'))
pages = [json.loads(line) for line in file.read_text().splitlines()]
for block in pages[1]['blocks']:
    print(block['block_id'], block['type'], block['section_path'], block['text'][:100])
print('第 5 页提示：', pages[4]['warnings'])
for table in pages[4]['tables']:
    print('表格位置：', table['bbox'])
    print('检测表头：', table['header'])
    print('最后一个候选行：', table['rows'][-1])
PY
```

预期可看到 `PRELIMINARIES`、`Notations and Definitions`、`Methods` 等章节候选。第 5 页 Table 2 的最后一个候选行包含 PDFormer，但每个数据集单元格仍把三个指标留在同一字符串中，不能直接按单元格理解成一个指标。

### 7.2 多论文验证

```bash
python scripts/parse_pdf.py \
  --doc-id \
  'AAAI-2023-PDFormer-Propagation Delay-Aware Dynamic Long-Range Transformer for Traffic Flow Prediction' \
  'CIKM-2023-STAEformer-Spatio-Temporal Adaptive Embedding Makes Vanilla Transformer SOTA for Traffic Forecasting' \
  'NIPS-2017-Attention Is All You Need' \
  --output-dir "$FIONA_STRUCTURE_CHECK_DIR/structured"
```

这会重写临时目录中同名 PDFormer 结果，并新增另外两份，不影响正式数据。可以先用 `--mode basic` 查看旧行为，再按真实失败位置评估结构模式。

若要试验文字对齐策略，将输出隔离：

```bash
python scripts/parse_pdf.py --table-strategy text \
  --doc-id 'AAAI-2023-PDFormer-Propagation Delay-Aware Dynamic Long-Range Transformer for Traffic Flow Prediction' \
  --output-dir "$FIONA_STRUCTURE_CHECK_DIR/text-strategy"
```

这是可用的试验命令；本次没有对其完整结果做逐页验收，不能因候选数量增多就选择它作为默认策略。

## 8. 验证方法与本次记录

### 8.1 自动回归

```bash
conda run -n fiona python -m unittest discover -s tests -v
```

结构测试使用内存中生成的 PDF，避免依赖用户的整套原始资料。覆盖双栏顺序、通栏表格、跨空页章节继承、标题编号、粗体数值误判、正文提及图编号、N/A 和破折号、栅格图片空文字页、旋转坐标、检测器失败、文件失败保护及基础模式兼容。

### 8.2 真实页面的完整性检查

先完成第 7.2 节，再执行以下程序。它验证解析没有遗漏或重复原生提取中的非空白字符，并检查页序、块 ID 和表格维度；不判断文字顺序、公式或实验语义是否正确。

```bash
python - <<'PY'
import json
import os
from collections import Counter
from pathlib import Path
import pymupdf
root = Path(os.environ['FIONA_STRUCTURE_CHECK_DIR'])
mapping = json.loads(Path('configs/pdf_files.json').read_text())
chars = lambda text: Counter(c for c in text if not c.isspace())
for file in sorted((root / 'structured').glob('*.jsonl')):
    pages = [json.loads(line) for line in file.read_text().splitlines()]
    with pymupdf.open(Path('data/raw') / mapping[file.stem]) as doc:
        assert len(pages) == len(doc)
        for number, (record, page) in enumerate(zip(pages, doc), 1):
            assert record['page_number'] == number
            assert record['text'] == '\n\n'.join(b['text'] for b in record['blocks'])
            raw = page.get_text('dict', flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
            original = ''.join(s['text'] for b in raw['blocks'] if b['type'] == 0
                               for line in b['lines'] for s in line['spans'])
            assert chars(original) == chars(record['text']), (file.name, number)
            assert len({b['block_id'] for b in record['blocks']}) == len(record['blocks'])
            for table in record['tables']:
                assert len(table['rows']) == table['row_count']
                assert all(len(row) == table['column_count'] for row in table['rows'])
                assert table['needs_review'] is True
    print(file.stem, len(pages), 'pages: integrity checks passed')
PY
```

### 8.3 目视核对步骤

在 PDF 查看器打开物理第 2、5 页的 PDFormer 和第 3 页的 STAEformer；不要按印刷页码替换页号。先按视觉阅读顺序找标题与正文，再对照 `blocks` 的顺序、行矩形和章节路径。表格分别找方法行、数据集列、指标行、单位、数值和脚注，记录漏检及合并情况。

也可以在终端渲染目标页，以下只生成临时预览：

```bash
python - <<'PY'
import json
import os
from pathlib import Path
import pymupdf
root = Path(os.environ['FIONA_STRUCTURE_CHECK_DIR'])
mapping = json.loads(Path('configs/pdf_files.json').read_text())
doc_id = next(key for key in mapping if 'PDFormer' in key)
with pymupdf.open(Path('data/raw') / mapping[doc_id]) as doc:
    for number in (2, 5):
        target = root / f'pdformer-p{number}.png'
        doc[number - 1].get_pixmap(matrix=pymupdf.Matrix(1.15, 1.15)).save(target)
        print(target)
PY
```

缩放后的 PNG 只能辅助核对；引用区域仍使用原 PDF 坐标。

### 8.4 2026-10-18 实际验证记录

|项目|实际记录|
|---|---|
|执行位置与环境|`/data2/wangjiaji/Fiona`，Conda `fiona`，Python 3.14.8，PyMuPDF 1.28.2|
|自动测试|执行第 8.1 节命令，37 项全部通过，其中结构解析新增 9 项；测试中人为注入的失败会打印失败信息，但断言验证旧输出保留并通过|
|真实运行|执行第 7.2 节的三个 ID，实际输出目录 `/tmp/fiona-structure-20261018/structured`；3 份成功、0 份失败|
|完整性|对三个输出执行与第 8.2 节相同的页序、非空白字符计数、块 ID 与表格维度检查，29 页通过|
|基础对照|PDFormer 另运行 `--mode basic`，输出到 `/tmp/fiona-structure-20261018/basic`，9 页文字逐页与原 `iter_pages()` 一致。第 2 页基础排序将右栏 Notations 放在左栏 PRELIMINARIES 之前；结构模式顺序与目视先左后右一致|
|参数与依赖|`--mode basic --table-strategy lines` 验证返回 2；`conda run -n fiona python -m pip check` 返回 `No broken requirements found.`|
|文档检查|直接执行第 8.2 节示例，三个文件全部通过；四段 Python 示例语法检查通过；相对链接、章节锚点、代码围栏与 `git diff --check` 通过|
|实际目视范围|渲染并查看 PDFormer 物理第 2、5 页、STAEformer 物理第 3 页；对照章节位置、两栏阅读方向和表格候选形状|
|数据保护|原始 PDF、来源清单、配置与正式解析产物未修改；预览和验证产物均写入临时目录|
|未验证范围|其余 41 份论文未全量重解析；未逐页人工验收三篇全部内容；未完成全部表格单元格、公式语义及实验条件验收；无 OCR 或 Docling 运行结果|

最终结构模式计数如下；只是检测产物统计：

|输入|物理页|文字块|表格候选|栅格图片记录|
|---|---:|---:|---:|---:|
|PDFormer|9|321|4|10|
|STAEformer|5|263|3|8|
|Attention Is All You Need|15|540|6|3|

实际核对发现：

1. PDFormer 第 2 页的 `PRELIMINARIES` 在左栏下方，`Notations and Definitions` 在右栏。结构输出先左后右；`Methods` 与 `Data Embedding Layer` 分开保存，正文中的 `Fig. 2 shows ...` 保留为正文。
2. PDFormer 第 5 页左侧 Table 1 没有被默认线条策略恢复成表格，右侧 Table 2 被检测为 6 行 4 列，多个方法行和同一数据集的三个指标仍合并。最后一行保留 `PDFormer` 及三个字符串 `18.321 12.103 29.965`、`19.832 8.529 32.870`、`13.583 9.046 23.505`；不能把它们当作三个单独指标值。输出包含漏检表注和表格核对提示。
3. STAEformer 第 3 页目视有 Table 1～4，默认检测得到三个候选，漏掉 Table 2；通栏 Table 1 也被合并成粗粒度 3 行 2 列。通栏排序保留这一表区的文字整体，但表内方法、指标和预测时长关系仍需后续恢复。
4. PDFormer 第 5 页浮动 Table 2 的章节路径可能继承 `Experiments / Baselines`，只反映几何阅读流，不作为表格事实条件。公式保留原文字及附近位置，未做数学表达式正确性认证。

这些记录是后续结构增强的输入；本次没有声称表格质量达标或整体问答准确率提高。

### 8.5 ASTGCN 实例：当前产物中可以直接确认的划分错误

2026-10-18 应用户要求，直接读取当前 `data/parsed/AAAI-2019-Attention Based Spatial-Temporal Graph Convolutional Networks for Traffic Flow Forecasting.jsonl`，对照已登记原 PDF 的物理第 3、7 页。没有重跑或覆盖正式解析结果，也没有据本次核对修改解析规则。记录中的解析器为 PyMuPDF 1.28.2、结构规则版本 1、表格策略 `lines`。这些是版本 1 旧产物的核对记录；后续版本 2 的标题修复见第 5.6 节，正式旧文件没有被覆盖，其他已知问题仍保留。

物理第 3 页对应 JSONL 第 3 行、印刷页码 924。用块 ID 可直接复查：

|位置|当前结果|原文核对|
|---|---|---|
|`p0003_b0003 / b0004 / b0005`|Preliminaries → Traffic Networks → 定义正文|这三处的标题与段落归属正确；不代表公式已核对通过|
|`p0003_b0034 / b0035`|两行标题分别成为两个一级章节|错误：原文两行合起来是一个标题 `Attention Based Spatial-Temporal Graph Convolutional Networks`|
|`p0003_b0036`|框架说明正文仅继承 `["Convolutional Networks"]`|错误：完整章节标题前半部分丢失，后续第 4、5 页仍有块继承该截断标题|
|`p0003_b0006`|右栏图内的 `GCN+Conv` 排到左栏定义正文之后，继承 Traffic Networks|错误：图内标签混入左栏阅读流，并附着到错误上下文|
|`p0003_t001`|检测为 2 行 4 列，bbox 为 `[29.793,43.498,442.059,484.332]`|误检：该区域包含正文与示意图，并无这样一张表；候选单元格中混入正文和图注|

物理第 7 页对应 JSONL 第 7 行、印刷页码 928。原文左上 Table 1 有方法行、PeMSD4/PeMSD8 数据集列及 RMSE/MAE 指标，当前记录却为 `tables=[]`。原文字保留在 `blocks` 中，但二维表格结构漏检。

复查方式：在编辑器打开上述 JSONL 的对应行并格式化显示，搜索完整块 ID；同时在 PDF 查看器打开物理第 3 或第 7 页，核对标题是否完整、图中文字是否插入正文、候选表格是否真实存在。本次还在临时目录生成了原页与编号标注预览，仅用于展示，没有修改原 PDF。

这两个页面说明，页数、字符数量与测试通过不能替代结构正确性验收。当前优先修复连续多行标题的合并、异常表格候选对排序的影响、图内标签隔离，再用真实 Table 1 检查表格漏检；不能据两个页面估计全文或全部语料的错误率。

## 9. 失败、重试与恢复

|现象|检查方式与原因|处理与成功标志|
|---|---|---|
|未知文档 ID|查看当前配置；旧文件名可能已经规范化|使用配置中的完整 ID，加引号重跑；参数错误应返回 2|
|无法导入模块|检查 `sys.executable` 与模块路径|使用 `conda run -n fiona`，按环境教程安装已有工程；不要创建新环境绕过|
|没有表格或表格合并|打开原页，对照 `tables`、表注和提示|在隔离目录对照策略；仍有错则记录位置，暂不把此表转为实验事实|
|只有图片、文字为空|检查 `status=empty` 和图片记录|核对是否需要 OCR；当前不自动补字，也不将缺失值转成零|
|表格或图片检测报错但脚本返回 0|检查 `warnings` 中的 `*_detection_failed`|文字仍可用不代表结构完整，保存失败位置与原因后重试；不能忽略提示直接验收表格|
|双栏或章节误判|查看原页、`layout / column / section_path`|使用基础模式对照并记录失败页；多栏或浮动内容需要后续规则/布局模型增强|
|公式乱码|核对原式、变量说明与 `lines` 坐标|保留原文位置和失败记录，不凭上下文补公式；公式提示不是修复结果|
|处理过程中失败|检查文件级错误、目标旧输出与临时文件|可捕获失败应保留旧输出、清理临时文件；修正输入后对同临时目录重跑|
|全文件为空且返回 1|查看生成的逐页空记录|这是沿用行为，仍可能替换目标文件；先在临时目录确认，不用正式输出做试验|
|出现 `Consider using ...` 提示|PyMuPDF 的布局包建议|无需据此安装新包；本功能没有依赖 `pymupdf_layout`|

验证目录可留作对照，重跑会替换其对应同名文件。正式目录只有在核对完成、需要更新正式产物时才指定。发生规则变更后，下游块和索引需要重建；当前还没有下游产物迁移流程，不手工混合不同结构版本的块。

## 10. 自查与学习衔接

- [x] 入口、两种模式、关键边界与错误保护有自动验证。
- [x] 三篇代表文档完成临时运行和页面完整性检查。
- [x] 抽查位置、真实失败项和未验证范围已记录。
- [x] 技术契约、基础解析教程、README 与本教程保持对应。
- [ ] 复杂表格逐行逐指标恢复与实验条件验收仍待完成。

读完本教程应能区分“文字提取成功”“结构候选可定位”和“事实证据可使用”，理解为什么需要保留物理页、坐标、缺失值与检测限制。下一阶段按[切块约定](../../项目开发文档.md#65-首版切块约定待实现)接入已经核对的文字区域；表格先处理本节记录的失败项，不能按字符长度直接截断并丢失条件。项目下一步统一查 [README](../../README.md#下一步结构核对与切块)。

## 11. 实际参考资料

2026-10-18 查阅官方文档，代码实际验证于 PyMuPDF 1.28.2：

- [PyMuPDF Page API](https://pymupdf.readthedocs.io/en/latest/page.html)：`find_tables` 策略、表头、图片位置与旋转坐标约定。
- [TextPage API](https://pymupdf.readthedocs.io/en/latest/textpage.html)：文字字典的块、行、字体片段结构。
- [文字提取说明](https://pymupdf.readthedocs.io/en/latest/app1.html)：`dict` 输出与关闭图片字节提取的 flag 用法。

外部 API 文档用于确认接口；本项目具体契约、规则、操作与已知失败项以上述代码和验证记录为准。
