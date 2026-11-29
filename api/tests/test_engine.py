import io
import json
import os
import re
import shutil
from unittest import TestCase, skipUnless
from unittest.mock import patch
from types import SimpleNamespace
from zipfile import ZipFile

from folio.engine import analyze, export_resume, parse_document, parse_text, revise


RESUME = """Casey Das
casey@example.test

Summary
I design tools for internal teams. I build accessible interfaces.

Experience
Designer, Example Studio
- Designed onboarding for internal staff on a regular basis.
- Built a Postgres reporting pipeline in order to publish revenue summaries for 12 teams.

Skills
Figma, Postgres, Accessibility

Education
B.Sc. Computer Science
"""

JOB = """Required skills: PostgreSQL, Docker
Qualifications: Bachelor's degree
Responsibilities: Build a reporting pipeline to publish revenue summaries.
Nice to have: Figma
"""


def category(report, identifier):
    return next(item for item in report['categories'] if item['id'] == identifier)


class ScoringTests(TestCase):
    def test_deterministic_scoring_and_evidence(self):
        parsed = parse_text(RESUME)
        report = analyze(parsed, JOB)
        self.assertEqual(report, analyze(parsed, JOB))
        self.assertEqual(report['label'], 'Estimated compatibility')
        self.assertEqual(report['missing_skills'], ['Docker'])
        self.assertEqual(report['preferred_skills'], ['Figma'])
        self.assertEqual(category(report, 'required_skills')['score'], 50)
        self.assertEqual(category(report, 'qualifications')['score'], 100)
        self.assertIn('Postgres reporting pipeline', report['matched_skills'][0]['evidence'])
        self.assertEqual(report['matched_skills'][0]['method'], 'synonym')

    def test_inapplicable_categories_are_normalized(self):
        report = analyze(parse_text(RESUME), weights={'formatting': 25, 'quality': 75})
        self.assertEqual(report['label'], 'Resume health')
        self.assertIsNone(category(report, 'required_skills')['score'])
        self.assertEqual(report['score'], round((25 * category(report, 'formatting')['score'] + 75 * category(report, 'quality')['score']) / 100))
        with self.assertRaises(ValueError):
            analyze(parse_text(RESUME), weights={'formatting': float('nan')})

    def test_repeating_terms_does_not_raise_score(self):
        repeated = RESUME.replace('Figma, Postgres, Accessibility', 'Figma, Postgres, Accessibility\n' + ('Postgres\n' * 80))
        original = analyze(parse_text(RESUME), JOB)
        stuffed = analyze(parse_text(repeated), JOB)
        self.assertLessEqual(stuffed['score'], original['score'])
        self.assertEqual(category(stuffed, 'required_skills'), category(original, 'required_skills'))

    def test_negation_and_inline_preferred_requirements(self):
        text = 'Mona\nSkills\nNo experience with Python, Docker or Terraform. SQL and CSS.'
        report = analyze(parse_text(text), 'Python, SQL, and Docker required. CSS preferred.')
        self.assertEqual(report['missing_skills'], ['Python', 'Docker'])
        self.assertEqual(report['preferred_skills'], ['CSS'])
        self.assertFalse(any(hit['skill'] == 'Terraform' for hit in report['matched_skills']))

    def test_semantic_evidence_has_no_eligibility_credit(self):
        with patch('folio.engine._semantic_candidates', return_value=([{'skill': 'Docker', 'method': 'semantic', 'evidence': 'Built a local tool.'}], None)):
            report = analyze(parse_text(RESUME), JOB)
        self.assertEqual(report['missing_skills'], ['Docker'])
        self.assertEqual(category(report, 'required_skills')['score'], 50)
        self.assertEqual(report['semantic_candidates'][0]['skill'], 'Docker')

    def test_planned_certification_does_not_satisfy_requirement(self):
        parsed = parse_text('Casey Das\nCertifications\nPMP (in progress)')
        report = analyze(parsed, 'Required qualifications: PMP')
        self.assertEqual(report['qualifications'], {'matched': [], 'missing': ['PMP']})
        self.assertEqual(category(report, 'qualifications')['score'], 0)


class RevisionTests(TestCase):
    def test_edits_remain_evidence_bound_in_all_modes(self):
        original = parse_text(RESUME)
        for mode in ('light', 'tailored', 'reposition', 'custom'):
            with self.subTest(mode=mode):
                result = revise(original, JOB, mode, ['experience'] if mode == 'custom' else None)
                self.assertTrue(result['changes'])
                self.assertIn('12 teams', result['text'])
                self.assertIn('B.Sc. Computer Science', result['text'])
                self.assertNotIn('Docker', result['text'])
                self.assertIn('Docker', result['questions'][0])
                for change in result['changes']:
                    self.assertIn(change['before'], original['text'])
                    self.assertTrue(change['explanation'])
                if mode == 'custom':
                    self.assertEqual({change['section'] for change in result['changes']}, {'experience'})
        self.assertIn('in order to', original['text'])

    def test_untrusted_provider_cannot_write_a_claim(self):
        with patch.dict(os.environ, {'FOLIO_LLM_PROVIDER': 'openai-compatible'}), patch('folio.engine_revisions._provider') as provider:
            provider.return_value.choose.return_value = ['Added a Docker certification in 2024']
            result = revise(parse_text(RESUME), JOB, 'tailored')
            metadata = provider.return_value.choose.call_args.args[0]
        self.assertEqual(result['provider'], 'local')
        self.assertNotIn('certification', result['text'])
        self.assertNotIn('casey@example.test', json.dumps(metadata))
        self.assertNotIn('Casey Das', json.dumps(metadata))
        self.assertNotIn('12 teams', json.dumps(metadata))

    def test_provider_can_choose_a_verified_alternative(self):
        original = parse_text(RESUME)
        with patch.dict(os.environ, {'FOLIO_LLM_PROVIDER': 'openai-compatible'}), patch('folio.engine_revisions._provider') as provider:
            provider.return_value.choose.side_effect = lambda metadata: [metadata['options'][0]['id']]
            result = revise(original, JOB, 'tailored')
        self.assertEqual(result['provider'], 'openai-compatible')
        self.assertLess(result['text'].index('Designed onboarding'), result['text'].index('Built a Postgres'))
        self.assertNotIn('in order to', result['text'])


class DocumentTests(TestCase):
    def test_invalid_payloads_and_signatures(self):
        for payload, filename in [(b'', 'resume.pdf'), (b'not a PDF', 'resume.pdf'), (b'PK\x03\x04broken', 'resume.docx'), (b'%PDF-1.7', 'resume.docx')]:
            with self.subTest(filename=filename), self.assertRaises(ValueError):
                parse_document(payload, filename)
        with self.assertRaises(ValueError):
            parse_text('\x00\u200b')
        with self.assertRaises(ValueError):
            export_resume(RESUME, 'html')

    def test_valid_docx_and_pdf_export_reparse(self):
        result = revise(parse_text(RESUME), JOB, 'tailored')
        for format, signature in [('pdf', b'%PDF-'), ('docx', b'PK\x03\x04')]:
            with self.subTest(format=format):
                encoded = export_resume(result['text'].replace('Casey Das', 'Casey Dás'), format)
                self.assertTrue(encoded.startswith(signature))
                parsed = parse_document(encoded, f'resume.{format}')
                self.assertEqual(parsed['source'], format)
                self.assertIn('Casey Dás', parsed['text'])
                self.assertIn('12 teams', ' '.join(parsed['text'].split()))
                original = analyze(parse_document(export_resume(RESUME, format), f'original.{format}'), JOB)
                optimized = analyze(parsed, JOB)
                self.assertEqual(original['missing_skills'], optimized['missing_skills'])
                self.assertEqual(optimized['missing_skills'], ['Docker'])
                self.assertIn(optimized['score'] - original['score'], range(-100, 101))

    def test_docx_archive_checks_precede_word_parsing(self):
        data = io.BytesIO()
        with ZipFile(data, 'w') as archive:
            for path in ('[Content_Types].xml', '_rels/.rels', 'word/document.xml', 'word/vbaProject.bin'):
                archive.writestr(path, b'not a valid XML part')
        with self.assertRaisesRegex(ValueError, 'without macros'):
            parse_document(data.getvalue(), 'resume.docx')

    def test_scanned_pdf_fallback_is_flagged(self):
        import pymupdf

        with pymupdf.open() as document:
            document.new_page()
            data = document.tobytes()
        with patch('folio.engine_documents._ocr', return_value='Casey Das\nExperience\nCreated accessible dashboards.') as ocr:
            parsed = parse_document(data, 'scan.pdf')
        self.assertTrue(parsed['ocr'])
        self.assertRegex(' '.join(parsed['warnings']), 'optical character recognition')
        ocr.assert_called_once()
        with patch('folio.engine_documents._ocr', return_value=''), self.assertRaisesRegex(ValueError, 'No readable PDF text'):
            parse_document(data, 'scan.pdf')

    @skipUnless(shutil.which(os.environ.get('FOLIO_TESSERACT_CMD', 'tesseract')) or os.environ.get('TESSDATA_PREFIX'),
                'Tesseract CLI or configured language data is required')
    def test_real_tesseract_recovers_readable_scan(self):
        import pymupdf

        with pymupdf.open() as source, pymupdf.open() as document:
            page = source.new_page()
            page.insert_text((50, 80), 'Casey Das - Software Engineer', fontsize=24)
            page.insert_text((50, 125), 'Experience: Built accessible reporting tools', fontsize=18)
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(2, 2))
            scan = document.new_page()
            scan.insert_image(scan.rect, pixmap=pixmap)
            data = document.tobytes()
        parsed = parse_document(data, 'scan.pdf')
        self.assertTrue(parsed['ocr'])
        self.assertRegex(parsed['text'], re.compile('software engineer', re.I))


class ParsingQueueTests(TestCase):
    def test_worker_returns_encrypted_parsed_document(self):
        from cryptography.fernet import Fernet

        from folio.parser import queued_document

        key = Fernet.generate_key()
        cipher = Fernet(key)
        document = export_resume(RESUME, 'docx')
        encrypted = cipher.encrypt(document).decode('ascii')
        with patch.dict(os.environ, {'FOLIO_QUEUE_KEY': key.decode('ascii')}):
            returned = queued_document(encrypted, 'document.docx')

        self.assertNotIn('Casey Das', returned)
        decoded = json.loads(cipher.decrypt(returned.encode('ascii')))
        self.assertEqual(decoded, parse_document(document, 'document.docx'))

    def test_enqueue_sends_only_ciphertext_and_generic_filename(self):
        from cryptography.fernet import Fernet
        from rq.results import Result
        from rq.serializers import JSONSerializer

        from folio.parser import parse_document as queue_parse_document

        key = Fernet.generate_key()
        cipher = Fernet(key)
        document = export_resume(RESUME, 'docx')
        parsed = parse_document(document, 'document.docx')
        encrypted_result = cipher.encrypt(json.dumps(parsed).encode()).decode('ascii')
        env = {'FOLIO_QUEUE_KEY': key.decode('ascii'), 'FOLIO_PARSE_QUEUE': '1', 'REDIS_URL': 'redis://localhost:6379/0'}
        with patch.dict(os.environ, env), patch('redis.Redis.from_url'), patch('rq.Queue') as queue:
            job = queue.return_value.enqueue.return_value
            job.latest_result.return_value = SimpleNamespace(type=Result.Type.SUCCESSFUL, return_value=encrypted_result)
            returned = queue_parse_document(document, 'Casey Das.docx')

        self.assertEqual(returned, parsed)
        self.assertIs(queue.call_args.kwargs['serializer'], JSONSerializer)
        self.assertEqual(queue.return_value.enqueue.call_args.args[2], 'document.docx')
        self.assertEqual(cipher.decrypt(queue.return_value.enqueue.call_args.args[1].encode('ascii')), document)
        self.assertNotIn('Casey Das', repr(queue.return_value.enqueue.call_args))
