"""结构解析回归：合成 PDF 明确布局真值，真实论文另做抽查。"""

import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pymupdf

from fiona.parsing.pdf import PdfExtractionError, iter_pages
from fiona.parsing.structure import _blocks, _merge_heading_blocks, _reading_order, iter_structured_pages

_SPEC = importlib.util.spec_from_file_location("parse_pdf_script", Path(__file__).resolve().parents[1] / "scripts/parse_pdf.py")
parse_script = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(parse_script)


class StructureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def two_column_pdf(self):
        doc = pymupdf.open()
        page = doc.new_page(width=600, height=800)
        page.insert_text((40, 60), '1 Introduction', fontsize=14, fontname='hebo')
        for y, label in [(100, 'first'), (120, 'second'), (140, 'third')]:
            page.insert_text((40, y), f'LEFT {label}: ' + 'body words ' * 3, fontsize=10)
            page.insert_text((325, y), f'RIGHT {label}: ' + 'body words ' * 3, fontsize=10)
        page.insert_text((40, 220), '2 Methods', fontsize=14, fontname='hebo')
        doc.new_page(width=600, height=800)  # 无文字页不得重排页号或清空章节
        page = doc.new_page(width=600, height=800)
        page.insert_text((40, 100), 'Continued method context on physical page three.', fontsize=10)
        data = doc.tobytes()
        doc.close()
        return data

    def test_recorded_astgcn_heading_lines_merge_across_native_blocks(self):
        # 取自真实物理第 3 页；第二行与正文同原生块，第一行另属一块。
        raw = [
            ('Attention Based Spatial-Temporal Graph', [333.193, 54.787, 544.310, 66.742], 12.0, True, 26),
            ('Convolutional Networks', [376.841, 68.734, 500.661, 80.689], 12.0, True, 27),
            ('Fig. 3 presents the overall framework of the ASTGCN', [319.500, 83.633, 558.005, 93.595], 10.0, False, 27),
        ]
        lines = [{'text': text, 'bbox': box, 'size': size, 'bold': bold,
                  'source_block': source, 'direction': [1, 0],
                  'font': 'NimbusRomNo9L-Medi' if bold else 'NimbusRomNo9L-Regu'}
                 for text, box, size, bold, source in raw]
        blocks = _blocks(lines, 10, 3, 612, 792, 306)
        result = _merge_heading_blocks(_reading_order(blocks, 306, []))
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]['text'], 'Attention Based Spatial-Temporal Graph Convolutional Networks')
        self.assertEqual(result[0]['type'], 'heading')
        self.assertEqual(result[0]['bbox'], [333.193, 54.787, 544.310, 80.689])
        self.assertEqual([line['bbox'] for line in result[0]['lines']], [raw[0][1], raw[1][1]])
        self.assertEqual(result[1]['type'], 'paragraph')

    def test_wrapped_heading_section_inheritance_and_independent_heading_boundaries(self):
        doc = pymupdf.open()
        page = doc.new_page(width=600, height=800)
        page.insert_text((40, 60), 'Abstract', fontsize=12, fontname='hebo')
        page.insert_text((100, 100), 'Learning Wrapped', fontsize=12, fontname='hebo')
        page.insert_text((100, 114), 'Heading Continuation', fontsize=12, fontname='hebo')
        page.insert_text((40, 145), 'The body stays separate and keeps the complete section title.', fontsize=10)
        page.insert_text((40, 200), '1 Methods', fontsize=12, fontname='hebo')
        page.insert_text((40, 214), '2 Results', fontsize=12, fontname='hebo')
        page.insert_text((40, 250), 'Introduction', fontsize=12, fontname='hebo')
        page.insert_text((40, 264), 'Related Work', fontsize=12, fontname='hebo')
        page.insert_text((40, 310), 'Separated Heading', fontsize=12, fontname='hebo')
        page.insert_text((40, 340), 'Another Heading', fontsize=12, fontname='hebo')
        data = doc.tobytes()
        doc.close()
        result = list(iter_structured_pages(data))[0]
        headings = [b['text'] for b in result.blocks if b['type'] == 'heading']
        self.assertEqual(headings, ['Abstract', 'Learning Wrapped Heading Continuation', '1 Methods', '2 Results',
                                    'Introduction', 'Related Work', 'Separated Heading', 'Another Heading'])
        paragraph = next(b for b in result.blocks if b['text'].startswith('The body'))
        self.assertEqual(paragraph['section_path'], ['Learning Wrapped Heading Continuation'])
        self.assertTrue(all('_style' not in b for b in result.blocks))

    def test_column_order_sections_empty_page_and_locations(self):
        pages = list(iter_structured_pages(self.two_column_pdf()))
        self.assertEqual([p.page_number for p in pages], [1, 2, 3])
        first = pages[0]
        self.assertEqual(first.layout, 'two_column')
        self.assertLess(first.text.index('LEFT third'), first.text.index('RIGHT first'))
        self.assertEqual(first.text.count('LEFT first'), 1)
        self.assertTrue(pages[1].is_empty)
        self.assertEqual(pages[1].blocks, [])
        self.assertIn('no_text_extracted_ocr_may_be_needed', pages[1].warnings)
        self.assertEqual(pages[2].blocks[0]['section_path'], ['2 Methods'])
        self.assertEqual(len({b['block_id'] for b in first.blocks}), len(first.blocks))
        for page in pages:
            self.assertEqual(page.text, '\n\n'.join(b['text'] for b in page.blocks))
            for block in page.blocks:
                x0, y0, x1, y1 = block['bbox']
                self.assertTrue(0 <= x0 < x1 <= page.width)
                self.assertTrue(0 <= y0 < y1 <= page.height)
                self.assertTrue(block['lines'])

    def test_ruled_table_caption_and_missing_values_preserved(self):
        doc = pymupdf.open()
        page = doc.new_page(width=600, height=800)
        page.insert_text((50, 75), 'Table 1: Error (lower is better).', fontsize=10)
        xs, ys = [50, 200, 350], [100, 130, 160, 190]
        for x in xs:
            page.draw_line((x, ys[0]), (x, ys[-1]))
        for y in ys:
            page.draw_line((xs[0], y), (xs[-1], y))
        for y, cells in [(120, ['Method', 'MAE (%)']), (150, ['Baseline', 'N/A']), (180, ['Ours', '-'])]:
            for x, text in zip([60, 210], cells):
                page.insert_text((x, y), text, fontsize=10)
        data = doc.tobytes()
        doc.close()
        result = list(iter_structured_pages(data))[0]
        table = result.tables[0]
        self.assertEqual(table['rows'], [['Method', 'MAE (%)'], ['Baseline', 'N/A'], ['Ours', '-']])
        self.assertTrue(table['needs_review'])
        caption = next(b for b in result.blocks if b['block_id'] == table['caption_block_id'])
        self.assertEqual(caption['type'], 'caption')
        self.assertTrue(table['block_ids'])
        self.assertEqual(len(table['cell_bboxes']), 3)
        self.assertIn('table_structure_review_required', result.warnings)

    def test_optional_detection_failure_retains_text_and_warns(self):
        with patch('fiona.parsing.structure._tables', side_effect=RuntimeError('detector failure')):
            page = list(iter_structured_pages(self.two_column_pdf()))[0]
        self.assertIn('LEFT first', page.text)
        self.assertEqual(page.tables, [])
        self.assertTrue(any(w.startswith('table_detection_failed:') for w in page.warnings))

    def test_split_heading_and_bold_values_do_not_corrupt_sections(self):
        doc = pymupdf.open()
        page = doc.new_page(width=600, height=800)
        page.insert_text((40, 100), 'Abstract', fontsize=12, fontname='hebo')
        page.insert_text((40, 140), 'A sufficiently long sentence establishes the normal body font size.', fontsize=10)
        page.insert_text((40, 200), '3.1', fontsize=10, fontname='hebo')
        page.insert_text((65, 200), 'Encoder Stacks', fontsize=10, fontname='hebo')
        page.insert_text((40, 240), '18.321', fontsize=10, fontname='hebo')
        page.insert_text((40, 280), 'Fig. 2 shows the framework, which consists of several layers.', fontsize=10)
        page.insert_text((40, 320), 'Table 9: Unrecognized borderless result table.', fontsize=10)
        data = doc.tobytes()
        doc.close()
        result = list(iter_structured_pages(data))[0]
        heading = next(b for b in result.blocks if 'Encoder Stacks' in b['text'])
        self.assertEqual(heading['type'], 'heading')
        self.assertEqual(heading['heading_level'], 2)
        number = next(b for b in result.blocks if '18.321' in b['text'])
        self.assertEqual(number['type'], 'paragraph')
        self.assertNotIn('18.321', number['section_path'])
        reference = next(b for b in result.blocks if 'Fig. 2 shows' in b['text'])
        self.assertEqual(reference['type'], 'paragraph')
        self.assertIn('table_caption_without_detected_table', result.warnings)

    def test_rotation_uses_unrotated_coordinates(self):
        doc = pymupdf.open()
        page = doc.new_page(width=600, height=800)
        page.insert_text((450, 700), 'Position check', fontsize=10)
        page.set_rotation(90)
        data = doc.tobytes()
        doc.close()
        page = list(iter_structured_pages(data))[0]
        self.assertEqual((page.width, page.height, page.rotation), (600, 800, 90))
        self.assertGreater(page.blocks[0]['bbox'][1], 600)
        self.assertIn('rotated_page_review_required', page.warnings)

    def test_image_only_page_is_empty_without_claiming_ocr(self):
        doc = pymupdf.open()
        page = doc.new_page()
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 8, 8), False)
        pixmap.clear_with(128)
        page.insert_image(pymupdf.Rect(50, 50, 250, 250), pixmap=pixmap)
        data = doc.tobytes()
        doc.close()
        page = list(iter_structured_pages(data))[0]
        self.assertTrue(page.is_empty)
        self.assertEqual(len(page.images), 1)
        self.assertIn('image_content_not_ocr_processed', page.warnings)
        self.assertIn('no_text_extracted_ocr_may_be_needed', page.warnings)

    def test_full_width_table_precedes_both_body_columns(self):
        doc = pymupdf.open()
        page = doc.new_page(width=600, height=800)
        for x in [40, 300, 560]:
            page.draw_line((x, 80), (x, 170))
        for y in [80, 110, 140, 170]:
            page.draw_line((40, y), (560, y))
        for y, label in [(100, 'Header'), (130, 'Data'), (160, 'Last')]:
            page.insert_text((50, y), f'{label} left', fontsize=10)
            page.insert_text((310, y), f'{label} right', fontsize=10)
        for y in [220, 240, 260]:
            page.insert_text((40, y), 'LEFT body words repeated several times.', fontsize=10)
            page.insert_text((325, y), 'RIGHT body words repeated several times.', fontsize=10)
        data = doc.tobytes()
        doc.close()
        page = list(iter_structured_pages(data))[0]
        self.assertEqual(page.layout, 'two_column')
        self.assertLess(page.text.index('Last right'), page.text.index('LEFT body'))

    def test_baseline_and_jsonl_contract(self):
        source = self.root / 'input.pdf'
        source.write_bytes(self.two_column_pdf())
        output = self.root / 'result.jsonl'
        self.assertEqual(parse_script.parse_pdf(source, doc_id='paper', output_path=output), 0)
        records = [json.loads(line) for line in output.read_text().splitlines()]
        self.assertEqual(records[1]['status'], 'empty')
        self.assertEqual(records[2]['page_number'], 3)
        self.assertEqual(records[0]['schema_version'], 2)
        self.assertEqual(records[0]['parser']['mode'], 'structured')
        self.assertEqual(parse_script.parse_pdf(source, doc_id='paper', output_path=output, mode='basic'), 0)
        basic = [json.loads(line) for line in output.read_text().splitlines()]
        self.assertEqual(set(basic[0]), {'doc_id', 'page_number', 'text', 'status'})
        self.assertEqual(basic[0]['text'], list(iter_pages(source))[0].text)

    def test_failed_file_keeps_previous_output_and_cleans_temporary_file(self):
        source = self.root / 'input.pdf'
        source.write_bytes(self.two_column_pdf())
        output = self.root / 'result.jsonl'
        output.write_text('previous complete output\n')

        def fail_after_first(*args, **kwargs):
            yield next(iter_structured_pages(source))
            raise PdfExtractionError('page two failed')

        with patch.object(parse_script, 'iter_structured_pages', side_effect=fail_after_first):
            self.assertEqual(parse_script.parse_pdf(source, doc_id='paper', output_path=output), 1)
        self.assertEqual(output.read_text(), 'previous complete output\n')
        self.assertEqual(list(self.root.glob('*.tmp')), [])
        source.write_bytes(b'broken PDF')
        with self.assertRaises(PdfExtractionError):
            list(iter_structured_pages(source))


if __name__ == '__main__':
    unittest.main()
