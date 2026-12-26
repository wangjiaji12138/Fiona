# Fiona（曌）

面向时空预测研究的文献 RAG Agent。当前已搭建可安装的 Python 包，下一步是 PDF 登记与来源管理。解析、检索和问答尚未实现。

在已有的 Conda 环境中，从项目根目录运行以下命令。

```bash
conda activate fiona
python -m pip install -e .
python -I -c "import fiona; print(fiona.__file__)"
python -m pip check
```

导入路径应指向本仓库的 `src/fiona/__init__.py`。

- [开发文档](开发文档.md) 记录项目基础、技术选择和待讨论事项。
- [00 项目基础与环境搭建](docs/development/00-项目基础与环境搭建.md) 说明目录、依赖、验证和排错。
