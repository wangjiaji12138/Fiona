"""本地 Docling PDF 解析试验。"""

from functools import cache
from pathlib import Path

from fiona.parsing.trial import run_trial

ARTIFACTS = Path.home() / ".cache/fiona/docling"


@cache
def converter():
    from docling.datamodel.accelerator_options import AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(
        artifacts_path=ARTIFACTS,
        accelerator_options=AcceleratorOptions(device="cpu", num_threads=8),
        do_ocr=False,
        do_table_structure=True,
        do_formula_enrichment=True,
        generate_picture_images=True,
        images_scale=2.0,
    )
    return DocumentConverter(format_options={
        InputFormat.PDF: PdfFormatOption(pipeline_options=options)
    })


def parse(path: Path, out: Path) -> int:
    from docling.datamodel.base_models import ConversionStatus
    from docling_core.types.doc import ImageRefMode

    result = converter().convert(path)
    if result.status != ConversionStatus.SUCCESS:
        raise RuntimeError(f"{result.status}: {result.errors}")
    doc = result.document
    options = dict(artifacts_dir=Path("images"), image_mode=ImageRefMode.REFERENCED)
    doc.save_as_json(out / "document.json", ensure_ascii=False, **options)
    doc.save_as_markdown(out / "document.md", **options)
    return len(doc.pages)


if __name__ == "__main__":
    raise SystemExit(run_trial("docling", parse, {
        "device": "cpu", "ocr": "off", "formula": "CodeFormulaV2",
        "layout": "Heron", "tables": "TableFormer Accurate",
    }))
