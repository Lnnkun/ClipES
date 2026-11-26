"""Import flow checks using temporary files and fake transcription/index services."""

import csv
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

import api
from clipes import ingest
from clipes.search import timestamped_url


class FakeModel:
    def encode(self, texts, **_kwargs):
        return np.zeros((len(texts), 4), dtype=float)


class FakeCollection:
    def __init__(self):
        self.items = {"v01_0000"}

    def add(self, ids, **_kwargs):
        self.items.update(ids)

    def delete(self, ids):
        self.items.difference_update(ids)

    def count(self):
        return len(self.items)


class ImportFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        videos = root / "videos.csv"
        with videos.open("w", encoding="utf-8-sig", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=ingest.VIDEOS_FIELDS)
            writer.writeheader()
            writer.writerow({"id": "v01", "channel": "Old", "title": "Old video",
                             "url": "https://www.youtube.com/watch?v=OLD",
                             "duration_min": "1"})
        chunks = root / "chunks.jsonl"
        chunks.write_text(json.dumps({"chunk_id": "v01_0000"}) + "\n")
        transcripts = root / "transcripts"
        transcripts.mkdir()
        uploads = root / "uploads"
        uploads.mkdir()
        self.collection = FakeCollection()
        paths = {
            "api.LOCAL_VIDEOS_CSV": root / "videos.local.csv",
            "api.CHUNKS_PATH": chunks,
            "api.TRANSCRIPTS_DIR": transcripts,
            "api.UPLOADS_DIR": uploads,
            "api.UPLOAD_HASHES": root / "upload_hashes.json",
            "clipes.ingest.VIDEOS_CSV": videos,
            "clipes.ingest.LOCAL_VIDEOS_CSV": root / "videos.local.csv",
            "clipes.ingest.TRANSCRIPTS_DIR": transcripts,
        }
        for target, path in paths.items():
            patcher = patch(target, path)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.transcribe = patch(
            "api.transcribe_mod.transcribe",
            return_value=[{"start": 0, "end": 25, "text": "Primera frase."},
                          {"start": 25, "end": 50, "text": "Segunda frase."}],
        )
        self.transcribe_mock = self.transcribe.start()
        self.addCleanup(self.transcribe.stop)
        self.meta = patch(
            "api.meta_mod.generate_meta",
            return_value=(SimpleNamespace(titles=["Nuevo video"]), 0.0),
        )
        self.meta_mock = self.meta.start()
        self.addCleanup(self.meta.stop)
        model_col = patch("api.get_model_col", return_value=(FakeModel(), self.collection))
        model_col.start()
        self.addCleanup(model_col.stop)
        self.client = TestClient(api.app)
        self.root = root

    def post(self, content=b"video bytes", url="https://youtu.be/NEW?si=tracking"):
        return self.client.post(
            "/ingest/add_video",
            files={"file": ("sample.mp4", content, "video/mp4")},
            data={"channel": "My channel", "topic": "AI", "url": url},
        )

    def test_import_then_duplicate_url_or_file(self):
        seed = (self.root / "videos.csv").read_bytes()
        first = self.post()
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["video_id"], "v02")
        self.assertFalse(first.json()["already_exists"])
        self.assertTrue((self.root / "transcripts/v02.srt").exists())
        self.assertIn("youtube:NEW", ingest.source_identity(first.json().get("url", "")
                         or ingest.load_videos()["v02"]["url"]))
        self.assertIn("v02_0000", self.collection.items)

        by_url = self.post(content=b"other content", url="https://www.youtube.com/watch?v=NEW")
        self.assertEqual(by_url.status_code, 200)
        self.assertTrue(by_url.json()["already_exists"])
        by_file = self.post(content=b"video bytes", url="")
        self.assertEqual(by_file.status_code, 200)
        self.assertTrue(by_file.json()["already_exists"])
        self.assertEqual(self.transcribe_mock.call_count, 1)
        self.assertEqual(len(ingest.load_videos()), 2)
        self.assertEqual((self.root / "videos.csv").read_bytes(), seed)
        with (self.root / "videos.local.csv").open(encoding="utf-8-sig", newline="") as local:
            self.assertEqual([row["id"] for row in csv.DictReader(local)], ["v02"])

    def test_metadata_failure_leaves_no_new_video(self):
        self.meta_mock.side_effect = RuntimeError("temporary API error")
        response = self.post()
        self.assertEqual(response.status_code, 502)
        self.assertEqual(len(ingest.load_videos()), 1)
        self.assertFalse(list((self.root / "transcripts").glob("*.srt")))
        self.assertFalse(list((self.root / "uploads").iterdir()))
        self.assertEqual(self.collection.items, {"v01_0000"})

    def test_old_video_is_found_by_transcript_before_ai_call(self):
        (self.root / "transcripts/v01.srt").write_text(
            "1\n00:00:00,000 --> 00:00:25,000\nPrimera frase.\n\n"
            "2\n00:00:25,000 --> 00:00:50,000\nSegunda frase.\n\n"
        )
        response = self.post(url="")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["already_exists"])
        self.assertEqual(response.json()["video_id"], "v01")
        self.meta_mock.assert_not_called()

    def test_failed_commit_restores_files_and_index(self):
        before_csv = (self.root / "videos.csv").read_bytes()
        local_csv = self.root / "videos.local.csv"
        append = ingest.append_video_row
        append("v00", "Local", "Previously imported", 1)
        before_local_csv = local_csv.read_bytes()
        before_chunks = (self.root / "chunks.jsonl").read_bytes()

        def append_then_fail(*args, **kwargs):
            append(*args, **kwargs)
            raise OSError("disk full")

        with patch("api.ingest_mod.append_video_row", side_effect=append_then_fail):
            response = self.post()
        self.assertEqual(response.status_code, 500)
        self.assertEqual((self.root / "videos.csv").read_bytes(), before_csv)
        self.assertEqual(local_csv.read_bytes(), before_local_csv)
        self.assertEqual((self.root / "chunks.jsonl").read_bytes(), before_chunks)
        self.assertFalse((self.root / "transcripts/v02.srt").exists())
        self.assertEqual(self.collection.items, {"v01_0000"})

    def test_partial_index_failure_removes_new_ids(self):
        def partial_add(_model, collection, chunks):
            collection.add(ids=[chunk["chunk_id"] for chunk in chunks])
            raise OSError("index interrupted")

        with patch("api.index_mod.add_chunks", side_effect=partial_add):
            response = self.post()
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.collection.items, {"v01_0000"})
        self.assertEqual(len(ingest.load_videos()), 1)
        self.assertFalse((self.root / "transcripts/v02.srt").exists())

    def test_source_links_and_validation(self):
        self.assertEqual(
            timestamped_url({"url": "https://youtu.be/NEW?t=2s", "start": 75}),
            "https://youtu.be/NEW?t=75s",
        )
        self.assertEqual(
            timestamped_url({"url": "https://example.com/video", "start": 75}),
            "https://example.com/video",
        )
        response = self.post(url="javascript:alert(1)")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.transcribe_mock.call_count, 0)

    def test_ask_response_contains_clickable_timestamp(self):
        hit = {
            "video_id": "v02", "channel": "My channel", "title": "Nuevo video",
            "url": "https://www.youtube.com/watch?v=NEW&si=tracking",
            "start": 75.0, "score": 0.8, "text": "Respuesta.",
        }
        with patch("api.ask_mod.ask", return_value=("Respuesta.", [hit], 0.1, 0.2)) as ask_mock:
            response = self.client.post("/ask", json={"question": "pregunta"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ask_mock.call_args.kwargs["mode"], "strict")
        self.assertEqual(
            response.json()["citations"][0]["timestamped_url"],
            "https://www.youtube.com/watch?v=NEW&si=tracking&t=75s",
        )

    def test_discussion_mode_is_opt_in(self):
        with patch("api.ask_mod.ask", return_value=("讨论结果", [], 0.1, 0.2)) as ask_mock:
            response = self.client.post(
                "/ask", json={"question": "什么能力重要？", "mode": "discussion"}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ask_mock.call_args.kwargs["mode"], "discussion")
        invalid = self.client.post(
            "/ask", json={"question": "什么能力重要？", "mode": "other"}
        )
        self.assertEqual(invalid.status_code, 422)

    def test_ask_can_limit_evidence_to_one_video(self):
        with patch("api.ask_mod.ask", return_value=("Respuesta.", [], 0.1, 0.2)) as ask_mock:
            response = self.client.post(
                "/ask", json={"question": "¿Qué dice?", "mode": "discussion", "video_id": "v01"}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ask_mock.call_args.kwargs["video_id"], "v01")
        unknown = self.client.post(
            "/ask", json={"question": "¿Qué dice?", "video_id": "v99"}
        )
        self.assertEqual(unknown.status_code, 404)

    def test_ask_expands_next_chunk_and_honors_rollback(self):
        def query_result(*rows):
            return {
                "ids": [[row[0] for row in rows]],
                "documents": [[row[1] for row in rows]],
                "metadatas": [[{
                    "video_id": "v01", "channel": "Old", "title": "Old video",
                    "url": "https://youtu.be/OLD", "start": row[2],
                } for row in rows]],
                "distances": [[row[3] for row in rows]],
            }

        first = ("v01_0000", "Primera frase.", 0, 0.125)
        already_ranked = ("v01_0001", "Segunda frase.", 25, 0.375)
        last = ("v01_0005", "Última frase.", 125, 0.75)
        base = query_result(first, already_ranked, last)
        neighbor = query_result(("v01_0002", "Prueba vecina.", 50, 0.5))
        adjacent = {key: value[0] for key, value in neighbor.items() if key != "distances"}
        adjacent["embeddings"] = [[0.6, 0.8, 0, 0]]
        completion = SimpleNamespace(choices=[SimpleNamespace(
            finish_reason="stop", message=SimpleNamespace(content="Respuesta."))])
        cases = [
            ("1", {}, True, [0, 25, 50, 125]),
            ("0", {}, False, [0, 25, 125]),
            ("1", {"video_id": "v01"}, False, [0, 25, 125]),
        ]
        for enabled, scope, expands, starts in cases:
            with self.subTest(enabled=enabled, scope=scope), patch.dict(
                "os.environ", {"CLIPES_INCLUDE_NEXT_CHUNK": enabled}
            ), patch.object(FakeModel, "encode", return_value=np.array([[1, 0, 0, 0]])), patch.object(
                self.collection, "query", create=True, return_value=base
            ), patch.object(self.collection, "get", create=True, return_value=adjacent) as get, patch(
                "clipes.ask.client.chat.completions.create", return_value=completion
            ) as create:
                response = self.client.post("/ask", json={"question": "Pregunta", **scope})
                self.assertEqual(response.status_code, 200, response.text)
                citations = response.json()["citations"]
                self.assertEqual([citation["start"] for citation in citations], starts)
                prompt = create.call_args.kwargs["messages"][1]["content"]
                self.assertEqual("Prueba vecina." in prompt, expands)
                if expands:
                    self.assertEqual(get.call_args.kwargs["ids"], ["v01_0002", "v01_0006"])
                    self.assertAlmostEqual(citations[2]["score"], 0.6)
                    self.assertEqual(citations[2]["timestamped_url"], "https://youtu.be/OLD?t=50s")
                else:
                    get.assert_not_called()

    def test_scoped_answer_never_returns_truncated_text(self):
        incomplete = SimpleNamespace(choices=[SimpleNamespace(
            finish_reason="length", message=SimpleNamespace(content="Respuesta incompleta"))])
        with patch("clipes.ask.search", return_value=[]), patch(
            "clipes.ask.client.chat.completions.create", return_value=incomplete
        ) as create:
            with self.assertRaisesRegex(RuntimeError, "输出未完成"):
                api.ask_mod.ask(FakeModel(), self.collection, "Pregunta", mode="discussion", video_id="v01")
        self.assertEqual([call.kwargs["max_tokens"] for call in create.call_args_list], [4000, 6000])


if __name__ == "__main__":
    unittest.main()
