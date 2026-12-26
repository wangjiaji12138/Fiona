# 02 PDF 解析对照试验

## 1. 范围与输入

本次只运行两个本地解析器，保留原生结构供人工对照。先打开试验目录 `data/parser_trials/` 中各论文的 `document.md`，再用同目录下的 `document.json` 检查结构和来源。试验目录属于本地数据，不随 Git 分发。对照维度见[开发文档](../../开发文档.md#22-对照试验与选型依据)。对照后已选定 MinerU Standard。下文保留两套脚本的试验记录，Docling 不参与正式解析。

| 方向 | 登记标识 | 物理页数 |
|---|---|---:|
| Traditional-ST | Traditional-ST-2019-AAAI-ASTGCN | 8 |
| Others | Others-2017-NeurIPS-Attention-Is-All-You-Need | 15 |
| ST-LLM | ST-LLM-2024-KDD-UrbanGPT | 11 |

选择这组样本是为了同时覆盖传统时空预测、通用注意力机制和时空大模型。两个脚本共用同一组完整标识，从 [PaperRepository](../../src/fiona/ingestion/repository.py) 读取文件路径。原始 PDF、登记状态和元数据均保持不变。这里不执行正式解析任务调度、切块或索引。

## 2. 文件与调用关系

- [trial.py](../../src/fiona/parsing/trial.py) 负责选择样本、读取登记记录、调用解析函数、计时和输出检查。每次先写入该文献目录下的临时目录，成功才移到解析器子目录。若目标已存在，拒绝覆盖。
- [trial_mineru.py](../../scripts/trial_mineru.py) 调用 MinerU Standard，使用自动文字识别模式。由框架将图片保存到本地，并把 Middle JSON 和 Markdown 分别命名为 `document.json` 和 `document.md`。额外保留 `structured_content.json`，便于查看另一种内容表示。
- [trial_docling.py](../../scripts/trial_docling.py) 使用 Docling 的 PDF 转换器，配置 Heron 版面识别、TableFormer Accurate 表格结构及 CodeFormulaV2 公式增强。使用 PDF 原生文字，关闭 OCR。图片以外部文件形式引用，进程内复用转换器。

两边的 `document.json` 保留各自原生格式。MinerU 读取 pages 和 page_idx，索引从 0 开始。Docling 阅读顺序从 body 进入，正文、表格、图片等对象的 prov 提供来源。对照物理页时注意页码起点和坐标系差异。此阶段不做二次文本清洗，也不对表格数值或公式进行改写。

## 3. 环境与权重

在仓库根目录使用已有 Conda 环境。当前机器复跑可直接跳到第 4 节。新机器先按[项目基础教程](00-项目基础与环境搭建.md)安装 Fiona。试验依赖单列在 [pyproject.toml](../../pyproject.toml) 的 parser-trials 可选组中。模型体积较大，只保存在用户目录。

```bash
conda activate fiona
python -c 'import sys; print(sys.executable, sys.version)'
python -m pip install --index-url https://download.pytorch.org/whl/cpu 'torch==2.16.0+cpu' 'torchvision==0.29.2+cpu'
python -m pip install -e '.[parser-trials]'
python -m pip check
```

解析器使用以下本地资源。复现时注意保留仓库内文件的相对位置，尤其是 TableFormer 的子目录。

| 目录 | 权重来源 |
|---|---|
| `~/.mineru/models/MinerU-4.5_models_onnx/` | [MinerU ONNX 小模型](https://huggingface.co/opendatalab/MinerU-4.5_models_onnx)，包含版面、OCR、公式与表格相关文件 |
| `~/.mineru/models/MinerU2.5-Pro-2605-1.2B-GGUF/` | [MinerU GGUF](https://huggingface.co/jinzhenj/MinerU2.5-Pro-2605-1.2B-GGUF)，Q8_0 主模型与 mmproj |
| `~/.cache/fiona/docling/docling-project--docling-layout-heron/` | [Heron](https://huggingface.co/docling-project/docling-layout-heron) |
| `~/.cache/fiona/docling/docling-project--docling-models/` | [Docling Models v2.3.0](https://huggingface.co/docling-project/docling-models/tree/v2.3.0)，保留 model_artifacts/tableformer/accurate |
| `~/.cache/fiona/docling/docling-project--CodeFormulaV2/` | [CodeFormulaV2](https://huggingface.co/docling-project/CodeFormulaV2)，包括模型、分词器与预处理配置 |

新机器可按以下步骤准备权重。这是与本次缓存布局一致的复现方式。首次下载需要联网，本次实际使用 ModelScope 和 Hugging Face 下载并核对权重，解析时采用本地模式。MinerU 缺少仓库完成清单时，即使两个 GGUF 文件已在磁盘上也会拒绝离线执行。可用下面的第二条下载命令检查并补齐。

```bash
MINERU_MODEL_SOURCE=modelscope mineru-kit models download MinerU-4.5_models_onnx
MINERU_MODEL_SOURCE=modelscope mineru-kit models download MinerU2.5-Pro-2605-1.2B-GGUF
python - <<'PY'
from pathlib import Path
from huggingface_hub import snapshot_download

root = Path.home() / ".cache/fiona/docling"
for name, revision, patterns in [
    ("docling-layout-heron", "8f39ad3c0b4c58e9c2d2c84a38465abf757272d8", ["*.json", "*.safetensors"]),
    ("docling-models", "fc0f2d45e2218ea24bce5045f58a389aed16dc23", ["model_artifacts/tableformer/accurate/*"]),
    ("CodeFormulaV2", "ecedbe111d15c2dc60bfd4a823cbe80127b58af4", ["*.json", "*.safetensors"]),
]:
    snapshot_download("docling-project/" + name, revision=revision,
                      local_dir=root / ("docling-project--" + name),
                      allow_patterns=patterns)
PY
```

## 4. 运行与重试

从仓库根目录执行。首次生成结果可以省略 `--output`，默认写入 `data/parser_trials/<doc_id>/<解析器名>/`。为了不覆盖首轮产物，下面示例使用新目录。

```bash
conda activate fiona
export HF_HUB_OFFLINE=1 CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=8 OPENBLAS_NUM_THREADS=2 MKL_NUM_THREADS=8
run_dir=$(mktemp -d "$PWD/data/review-XXXXXX")
python scripts/trial_mineru.py --output "$run_dir"
python scripts/trial_docling.py --output "$run_dir"
```

需要重试单篇时，加上 `--doc-id Traditional-ST-2019-AAAI-ASTGCN`，可重复指定。路径或登记标识缺失时核对 `data/papers.json` 中的原始路径。模型加载失败时先检查第 3 节的目录和版本。单篇抛出异常时会打印堆栈并尝试下一篇，进程退出码 1 表示存在未完成任务。

每个子目录含 `trial.json`，记录标识、版本、配置、页数和耗时。耗时包含解析与导出，首篇还可能包含首次加载模型的时间。不能直接当成标准性能测试。打开 Markdown 时应保留相邻的 `images/`，否则相对图片链接无法显示。

## 5. 运行记录与限制

2026-12-26，在现有 Conda `fiona` 环境中安装并运行 Python 3.14.8、MinerU 4.5.4、Docling 2.159.2、PyTorch 2.16.0+cpu。网络下载较慢，实际使用临时 uv 工具、镜像及校验后的本地轮子完成安装。第 3 节是可复现的安装建议，未另建空环境重装。依赖快照通过 `python -m pip list --format=freeze --exclude-editable --exclude pip` 生成，避免包含临时安装文件的路径。

设置第 4 节的运行环境变量后，两套脚本分别执行 `python -u scripts/trial_mineru.py` 和 `python -u scripts/trial_docling.py`。两者有并行运行时段，均在 CPU 上执行，未测 GPU 峰值显存。首次运行 MinerU 时补齐了本地模型完成清单。Docling 加载 CodeFormulaV2 时 Transformers 提示嵌入层和输出层的权重值不同，按框架默认行为保留两套权重，未自行修改模型。

| 样本 | MinerU 页数 / 耗时 | Docling 页数 / 耗时 |
|---|---|---|
| ASTGCN | 8 / 62.02 秒 | 8 / 149.86 秒 |
| Attention Is All You Need | 15 / 67.30 秒 | 15 / 70.67 秒 |
| UrbanGPT | 11 / 59.96 秒 | 11 / 68.79 秒 |

Docling 首轮导出时使用了绝对图片路径，临时目录改名后链接失效。已将三份结果的 Markdown 和 JSON 图片路径改为相对路径，并将脚本的 `artifacts_dir` 设为 `Path("images")`。用 ASTGCN 的原生文档复测了导出步骤。后续运行通过 `check_export()` 拦截临时目录引用、图片丢失和页数不一致。

实际检查了六份 JSON 和 Markdown、各自的图片文件与链接，以及本地导航页的链接。两套输出页数均与原始 PDF 的物理页数一致。执行前后 `data/papers.json` 校验值相同。`python -m pip check` 通过，`python -m unittest discover -s tests -q` 共九项通过，包含[导出检查测试](../../tests/test_parser_trials.py)。这些检查不涉及正文与原文的一致性，未对解析质量评分或指定主解析器。
