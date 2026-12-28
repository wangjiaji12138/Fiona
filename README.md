# Fiona（曌）

> **日常启动与重启** 请看 [使用说明](使用说明.md)。本机在项目根目录执行 `./scripts/fiona.sh restart` 即可启动或重启问答服务，执行 `./scripts/fiona.sh status` 查看状态。

面向时空数据研究的论文助手。支持外部 PDF 目录扫描、增量登记、MinerU 解析、原文定位、清洗、参考文献处理、论文切块、向量化、MySQL 和 Qdrant 入库及混合检索。

使用 Python 3.11 或更高版本。在已有的 Conda 环境中，从项目根目录运行以下命令。

```bash
conda activate fiona
python -m pip install -e '.[storage]'
python -I -c "import fiona; print(fiona.__file__)"
python -m pip check
```

导入路径应指向本仓库的 `src/fiona/__init__.py`。

## DeepSeek Flash

在 `fiona` 环境中运行 `python -m pip install -e '.[deepseek]'`。接口读取环境变量 `DEEPSEEK_API_KEY`，不自动加载 `.env`。若当前终端尚未设置密钥，在 Bash 中执行以下命令并粘贴密钥，输入时不会回显。

```bash
read -rs -p "DeepSeek API Key: " DEEPSEEK_API_KEY
echo
export DEEPSEEK_API_KEY
```

运行 `python scripts/check_deepseek.py` 会向 DeepSeek 发送一条固定短消息，产生少量 API 用量。脚本显示模型名、Token 用量和回复，不读取论文。现有本地检索流程无需密钥。

## 文献问答与原文核查

日常使用请按[使用说明](使用说明.md)启动。以下为开发时手动前台运行的方法，若后台服务已启动，请先执行 `./scripts/fiona.sh stop` 释放端口。请先按上节设置密钥。问答会将问题、候选原文、阅读笔记与草稿发送给 DeepSeek，并产生 API 用量。原始 PDF 留在本机。

```bash
conda activate fiona
python -m pip install -e '.[storage,embedding,workflow,viewer]'
scripts/storage.sh status
python scripts/serve.py
```

打开 [本机问答页](http://127.0.0.1:8080/)，首次提问会加载本地模型。点击回答里的编号可以看到原文、章节和高亮的来源块，点击页码打开 PDF。页面底部可以展开执行过程与阅读笔记。服务仅供本机使用，没有用户鉴权。按 Ctrl+C 退出。程序也可以向 `POST /ask?output=json` 提交 `{"question":"AST-DGCN 如何构图？"}`，请求类型为 `application/json`。

也可以单独运行一次，不需要启动网页服务。

```bash
mkdir -p logs
python scripts/ask.py "2025 年的 AST-DGCN 是如何构建动态邻接矩阵的？" \
  --html logs/result.html > logs/result.json
```

两个入口均可用 `--device cuda:0` 指定本机模型设备。问答默认精排 10 条，智能体可在 1 至 50 条间调整。原检索脚本仍默认返回 4 条。命令行支持 `--steps 5`（单分支工具次数）、`--rounds 3`（含初稿在内最多三个回答版本）、`--revisions 2`（修订次数，与总轮次同时生效）和 `--budget 240000`（整次任务的 API Token 预算）。预算采用保守预留。受限结果的 `answer` 为空，原因见 `reason`。

导出的 HTML 内嵌相关 PDF 页预览。JSON 包含本地路径、原文、引用位置和调度记录。请按论文使用权限保管这两份文件。详见[开发文档第 8 至 10 节](开发文档.md)。

## 本机数据库

本机已初始化专用数据库。服务以当前用户的临时 systemd 单元运行，退出全部会话或重启后可能需要重新启动。以下命令从项目根目录执行。

```bash
scripts/storage.sh start
scripts/storage.sh status
scripts/storage.sh sql -e 'SELECT state, COUNT(*) FROM papers GROUP BY state'
# 每次完成新增论文的向量化后运行
python scripts/store_papers.py
# 无需使用时可运行 scripts/storage.sh stop
```

MySQL 使用本地套接字，表结构见 [schema.sql](configs/schema.sql)。默认登记配置指向 `data/private/client.cnf`，原始 `data/papers.json` 仅作迁移快照。隔离测试仍可在独立配置中指定 JSON 登记文件。Qdrant 仅监听 127.0.0.1:6333，密钥保存在 `data/private/qdrant.env`。请勿提交或分享 `data/private/`。数据库文件分别位于 `data/mysql/` 和 `data/qdrant/`。

入库按篇处理。MySQL 保存正文、结构及来源，图片路径相对于 `data/parsed/<doc_id>/`。Qdrant 的 `paper_chunks` 保存 2560 维余弦向量和基于正文的 BM25 稀疏向量。仅在两边写入完成后将论文标为 `indexed`。两库没有跨库事务，查询时应核对登记状态和索引指纹。失败后排除原因再运行入库脚本。普通运行跳过指纹未变的已索引文献，修复丢失的索引点时加 `--force`。避免与切块、向量化同时运行。

## 文献登记

默认读取 [配置文件](configs/settings.toml) 指定的 `/data2/wangjiaji/papers/`。运行登记命令会在有新增记录时更新 MySQL 的 `papers` 表，原始 PDF 保持原位。请勿同时运行多个写入进程。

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

## 3.3 论文切块

使用已有的 cleaned.json 和 references.json，检查二者的版本与内容摘要。无需启动 GROBID 或加载模型权重。新环境可用 `python -m pip install -e '.[chunking]'` 安装依赖，分词器默认读取 `models/Qwen3-Embedding-4B`，也可用 `--tokenizer` 指定本地目录。

```bash
conda activate fiona
python scripts/chunk_papers.py \
  --doc-id Traditional-ST-2019-AAAI-ASTGCN \
  --doc-id Traditional-ST-2018-ICLR-DCRNN \
  --doc-id Others-2017-NeurIPS-Attention-Is-All-You-Need

# 样本检查后处理余下论文
python scripts/chunk_papers.py
```

每篇输出 `data/processed/<doc_id>/document.json`，写入成功后登记为 `chunked`。默认跳过已有结果的 chunked 论文，重算时加 `--force`，可与 `--doc-id` 合用。支持 `--config`。退出码 1 表示启动失败，2 表示部分论文处理失败。请勿与其他写登记表的命令并发运行。

- `sections` 按 section_id 索引。已切块原文只保存在 chunks 的 content 中。blocks 的 chunk_ranges 与 chunks 的 source_blocks 均记录字段名、原字段范围 start/end 和块内范围 chunk_start/chunk_end，按 Unicode 字符从零起算，左闭右开。图片通过 image_chunks 和 image_source 回查。
- `objects` 标注公式、代码、表格的块内范围。表格分片的 shared_prefix 引用首片的题注和表头。无可用文字、题注缺失或归属不明、无法安全拆分的超长对象在 blocks 的 chunk_reviews 中标注。超限对象保留原文，暂不向量化。参考文献来源和复核记录仍从 references.json 查阅。
- 动态输入只使用直接邻块，同节每侧最多 64 个正文 Token，跨节使用章节名。初切预留分隔符和特殊 Token 的空间，拼接后按实际分词计数，必要时再切正文或缩短窗口。含特殊 Token 在内最多 512 个 Token。

在 Python 中查看指定块实际送入向量模型的文本（下标从 0 开始）。

```python
import json
from pathlib import Path
from fiona.chunking.context import count, embedding_text, load_tokenizer

doc = json.loads(Path("data/processed/Traditional-ST-2019-AAAI-ASTGCN/document.json").read_bytes())
tokenizer = load_tokenizer()
text = embedding_text(doc, 0, tokenizer)
print(count(tokenizer, text, special=True), text)
```

### 仅重试超长对象

```bash
python scripts/chunk_papers.py --retry-oversized
```

仅选择已有 document.json 且包含 `oversized_object` 的 chunked 论文，逐篇从原有清洗和参考文献结果重新生成完整文档。可重复传入 `--doc-id` 缩小范围。重算会改变后续 chunk_id 和邻接关系。统计为本次重算论文的所有标记，原有题注和无文本标记也会计入。

普通表格优先整行分组。表头或单行过长时，按单元格边界及单元格内部的标点、空白进一步切分。分片的 `table_fragment` 通过相对首片的下标和字符范围引用题注、行名及表头。动态输入按预算补充提示，过长的提示用省略号标示，原文字段不截断。代码和公式优先按逻辑段或推导行切分，超长单行再按语句、运算符等边界细分。仍无可用边界的对象继续保留 `oversized_object`。

`suspected_repetition` 表示长代码或公式中出现连续重复片段，可能来自上游解析异常。该标记可通过 blocks 的 chunk_ranges 定位，原文保留且参与切块。标记不代表已校正内容。

## 4. 向量化

在 Python 3.11 及以上环境使用 `python -m pip install -e '.[embedding]'` 安装可选依赖。默认从切块使用的本地 Qwen3-Embedding-4B 目录加载分词器和模型权重，优先使用 CUDA。只有 CPU 版 PyTorch 时会使用 CPU，推理较慢。

```bash
python scripts/embed_papers.py --doc-id Traditional-ST-2019-AAAI-ASTGCN
python scripts/embed_papers.py --batch-size 16
```

支持重复指定 `--doc-id`，可用 `--config`、`--model`、`--device cuda:0` 指定配置、模型目录和设备。每篇独立写入 `data/processed/<doc_id>/embeddings.npz`。第 i 行 `vectors` 对应 `chunk_ids[i]` 和 document.json 的 `chunks[i]`。向量是 2560 维 float32 单位向量，点积即余弦相似度。登记状态保持 `chunked`，此步骤不建立索引。

重复运行时检查文档摘要、模型签名、块标识和向量有效性。模型签名包含流程版本、模型目录、权重及 JSON 文件的大小和修改时间。更换推理环境或修改动态上下文逻辑后，可用 `--force` 强制重算。切块更新后请重新运行向量化，再使用输出。单篇失败会保留原有文件，退出码 2 表示存在失败，1 表示启动失败。避免与切块任务同时写入同一篇论文。

在 Python 中查看一篇论文里与问题最相似的原文块。查询端自动添加任务指令。

```python
import json
from pathlib import Path

import numpy as np
from fiona.embedding import Encoder

folder = Path("data/processed/Traditional-ST-2019-AAAI-ASTGCN")
doc = json.loads((folder / "document.json").read_bytes())
query = Encoder().query("How does ASTGCN capture temporal dependencies?")
with np.load(folder / "embeddings.npz", allow_pickle=False) as data:
    scores = data["vectors"] @ query
    i = int(scores.argmax())
    assert data["chunk_ids"][i] == doc["chunks"][i]["chunk_id"]
    print(data["chunk_ids"][i], scores[i], doc["chunks"][i]["content"])
```

### 本机 GPU 与模型路径

本机 `fiona` 环境使用 Python 3.14、PyTorch 2.14.1+cu126 和 torchvision 0.29.1+cu126，依赖见 `requirements.lock.txt`。模型入口统一在 `models/`，路径常量见 `src/fiona/models.py`。该目录不提交 Git。当前机器的前两个入口为目录软链接，保留原权重和向量签名。迁移时需要重新创建链接或准备本地权重，Embedding 的真实路径或文件时间变化后需重新向量化并入库。

| 项目入口 | 本机权重位置 |
|---|---|
| `models/Qwen3-8B` | `/data2/wangjiaji/Mini Post-Training Lab/models/base/Qwen3-8B` |
| `models/Qwen3-Embedding-4B` | `~/.cache/fiona/embedding/Qwen3-Embedding-4B` |
| `models/Qwen3-Reranker-4B` | 直接下载到该目录，用于精排 |

```bash
conda activate fiona
hf download Qwen/Qwen3-Reranker-4B --local-dir models/Qwen3-Reranker-4B
```

## 6. 混合检索（6.1–6.6）

启动本机数据库后在项目根目录执行。示例使用物理 GPU 4，进程内编号为 0。

```bash
conda activate fiona
scripts/storage.sh start
CUDA_VISIBLE_DEVICES=4 python scripts/search_papers.py '2023年以后有哪些时空预测模型使用了自适应邻接矩阵？' --device cuda:0
```

1. Qwen3-8B 关闭思考模式，使用 XGrammar 按 JSON Schema 约束解码，输出英文问题、关键词和显式过滤条件。已有环境可运行 `python -m pip install -e '.[embedding]'` 安装依赖。计划校验失败时重试一次，仍失败则停止。
2. 复用 `Encoder.query()` 编码英文问题。BM25 只接收关键词。两路默认各取 50 条，可用 `--limit` 调整。
3. 两路共享 Qdrant 前置过滤。支持年份或年份范围、会议、领域、论文 ID 和证据类型的组合。
4. 按从 1 开始的排名对两路的 `1/(60+排名)` 求和，缺席的路贡献为 0。默认保留 20 条候选，可用 `--top-k` 调整。
5. 批量回查 MySQL，跳过未完成索引、模型签名或指纹不匹配的候选，按融合顺序递补。JSON 包含查询计划、两路排名、融合分数、论文标题、章节路径、正文及来源标识。有效候选不足时按实际数量返回。
6. Qwen3-Reranker-4B 将英文问题与每条候选的论文标题、章节路径、正文一起评分。默认每批 4 条，按 yes 和 no 两个 token 归一化后的 yes 分数降序返回 Top 4。同分沿用融合顺序，允许同一论文占多个位置。分数用于相对排序，不代表事实正确率。

`--rerank-k` 控制最终条数，`--top-k` 控制精排前的候选数。使用 `--no-rerank` 可跳过精排并查看全部融合候选。精排输出中的 `scores.rrf_rank` 从 1 开始，表示回查校验后的候选排名，`scores.rerank_score` 为精排分数。

## 固定题集检索评估

在项目根目录、fiona 环境和本机数据库运行时执行。只使用本地向量和精排模型，无需 DeepSeek 密钥。

```bash
mkdir -p logs
CUDA_VISIBLE_DEVICES=4 python scripts/evaluate_retrieval.py --device cuda:0 > logs/retrieval-baseline.json
```

默认读取 [三道方法题](configs/retrieval_cases.json)，可用 `--cases` 指定同格式 JSON。每题固定英文查询、关键词和过滤条件。标注中的指纹需与当前索引一致，页码和预期答案供人工核查。报告记录 MySQL 已索引论文的版本摘要、模型信息以及各阶段的 Chunk 编号。失效召回点保留名次，编号显示为 null。

`summary` 按题取平均。Recall 为命中的不同目标数除以标注目标数，Hit 表示至少命中一个目标。论文按 doc_id 去重，证据按论文和 Chunk 编号共同判断。逐题查看 `cases[].scores` 中的 first_rank，未命中为 null。比较 rrf@4 和 rerank@4 可以看到同一批候选在精排前后的变化。该评估不覆盖自动翻译、答案生成或引用正确性。
