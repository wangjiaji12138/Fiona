# Fiona（曌）

面向时空预测研究的文献 RAG Agent。已实现外部 PDF 目录扫描与增量登记，使用临时目录通过测试。已完成三篇 PDF 的双解析器试验，选定 MinerU Standard。Docling 仅留存。已支持增量解析、原文定位和元数据回写。检索和问答待开发。

使用 Python 3.11 或更高版本。在已有的 Conda 环境中，从项目根目录运行以下命令。

```bash
conda activate fiona
python -m pip install -e .
python -I -c "import fiona; print(fiona.__file__)"
python -m pip check
```

导入路径应指向本仓库的 `src/fiona/__init__.py`。

## 文献登记

默认读取 [配置文件](configs/settings.toml) 指定的 `/data2/wangjiaji/papers/`。运行登记命令会在有新增记录时创建或更新 `data/papers.json`，原始 PDF 保持原位。请勿同时运行多个写入进程。

```bash
python scripts/ingest_papers.py
```

只想运行隔离测试时使用 `python -m unittest discover -s tests -v`。测试使用临时目录，不访问个人文献库。

## 正式 PDF 解析

在 fiona 环境中安装 `python -m pip install -e '.[parsing]'`，按[模型准备说明](docs/development/02-PDF解析对照试验.md)准备本地 MinerU 权重。以下两条解析命令分别用于单篇和全部待解析文献。

```bash
export HF_HUB_OFFLINE=1 OMP_NUM_THREADS=8 OPENBLAS_NUM_THREADS=2 MKL_NUM_THREADS=8
python scripts/parse_papers.py --doc-id Traditional-ST-2019-AAAI-ASTGCN
python scripts/parse_papers.py
```

正式解析默认由 MinerU 自动选择设备，不绑定卡号。可设置 `MINERU_MODEL_ONNX_DEVICE=cpu` 强制使用 CPU。可重复传入 `--doc-id`，也可用 `--config` 指定 TOML。只处理 registered，每篇成功后独立更新登记表。请勿同时运行登记与解析进程。产物及定位索引见[开发文档第 2 节](开发文档.md#23-解析产物)。

退出码 0 表示全部成功或跳过，1 表示启动失败，2 表示部分或全部文献失败。检查 `data/parsed/errors.log` 后重跑同一命令。若上次进程中断留下与 registered 记录同名的正式目录，先核对并移走残留目录，程序会保护已有结果。

## PDF 解析试验

在安装好试验依赖和权重的环境中，以下 MinerU 脚本处理三篇样本，仅写入试验目录，不修改文献登记状态。已有输出不会被覆盖。复跑时可用 `--output` 指定新目录。

```bash
python scripts/trial_mineru.py
```

本机首轮结果的导航文件位于 `data/parser_trials/README.md`。原始 PDF、试验产物及模型权重均不随源码提交。

## 文档

- [开发文档](开发文档.md) 记录项目基础、技术选择和待讨论事项。
- [00 项目基础与环境搭建](docs/development/00-项目基础与环境搭建.md) 说明目录、依赖、验证和排错。
- [01 文献数据接入](docs/development/01-文献数据接入.md) 说明配置分组、扫描与登记、隔离运行和错误处理。
- [02 PDF 解析对照试验](docs/development/02-PDF解析对照试验.md) 说明两套框架的环境、权重、样本、导出和重试方式。

## 3.1 文档清洗

在 fiona 环境运行 `python scripts/clean_papers.py` 处理全部 `parsed` 论文。可重复指定 `--doc-id`，支持 `--config`。每篇成功后替换 `data/processed/<doc_id>/cleaned.json`，失败时保留上次结果。登记状态和解析文件保持不变。

按阅读顺序读取 `blocks`，用 `page_idx` 和 `block_idx` 回查原块。图片路径相对于 `data/parsed/<doc_id>/`。默认只选 `role=evidence` 作为后续证据候选，包含脚注。署名区、致谢和参考文献等标为 `metadata`，页眉、页脚、页码标为 `layout`。保留原始章节路径和定位复核标记。首页署名区缺少明确摘要起点时，将超过 400 字符的长段视为疑似正文，和非 arXiv 侧栏一样标记 `needs_review` 并记录 `review_reason`。此阶段尚未还原参考文献条目或切块。

## 3.2 参考文献

先运行 3.1 清洗。本机 GROBID 0.8.2 CRF 和配套 Java 17 安装在 `~/grobid/`，同一台机器上的项目可共用 `127.0.0.1:8070`。若服务尚未启动，在任意目录另开终端运行以下命令，保持该终端打开。

```bash
grobid
```

启动命令位于 `~/.local/bin/grobid`，仅为该进程设置 JAVA_HOME。使用 `curl -fsS http://127.0.0.1:8070/api/isalive` 检查服务，返回 `true` 即可使用。所有项目用完后，在启动终端按 Ctrl+C 停止服务。

在其他机器上也可通过 Docker 启动同版本服务。

```bash
docker run --rm -p 127.0.0.1:8070:8070 lfoppiano/grobid:0.8.2-crf
```

服务就绪后，在 fiona 环境运行 `python scripts/process_references.py`。支持重复指定 `--doc-id` 和自定义 `--config`。脚本只向本机发送引用文本，关闭外部书目补全。默认增量处理 parsed 论文，保持登记状态不变。

每篇结果写入 `data/processed/<doc_id>/references.json`。按位置对应 `references` 与 `sources`，`reviews.position` 从 0 起算。来源默认是原始块，start/end 为块内左闭右开字符范围。原文同页方括号编号恰好缺一条时，尝试用 pypdf 回查。补回项的 source 为 pdf_text，字符范围相对该页 extract_text() 的结果。跳号仍保留复核记录。

全程使用本地程序和 GROBID，不调用大语言模型。缺题名保留 null，异常按原因计数并保留来源，不逐条人工修订。控制台只输出本次处理的汇总和最多三个失败示例。

根据 cleaned.json 内容摘要和处理规则版本跳过已成功的文献。缺题名不会触发重复请求，接口失败的文献下次重试。更新 GROBID 模型或原始 PDF 文本层后，可用 `--force` 重算指定范围。修改解析规则时递增 `PIPELINE_VERSION`。
