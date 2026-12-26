# Fiona（曌）

面向时空预测研究的文献 RAG Agent。已实现外部 PDF 目录扫描与增量登记，使用临时目录通过测试。已完成三篇 PDF 的双解析器试验，选定 MinerU Standard。Docling 仅留存。正式批量解析与元数据回写待实现。检索和问答待开发。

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
