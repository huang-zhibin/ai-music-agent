import io
import json
import tempfile
import unittest
from pathlib import Path

from music_agent.admission import AdmissionService, admission_schema
from music_agent.catalog import Catalog


def fake_analysis(path):
    return {
        "audio": {
            "filename": path.name,
            "duration_seconds": 183.4,
            "bpm": 112.0,
            "beat_confidence": 0.7,
        },
        "candidate_metadata": {
            "has_vocal": True,
            "voice_probability": 0.96,
            "vocal_timbre": "女声",
            "vocal_timbre_confidence": 0.91,
            "genres": [{"label": "Pop", "score": 0.72}],
            "moods_themes": [
                {"label": "happy", "score": 0.61},
                {"label": "party", "score": 0.32},
            ],
            "instruments": [],
        },
        "review_required": True,
    }


class FakeClassifier:
    def classify(self, context, config):
        self.context = context
        self.config = config
        return {
            "title": "晨光测试曲",
            "artist": "AI女声一号",
            "type": "欢乐",
            "language": "普通话",
            "genres": ["流行", "原声"],
            "moods": ["欢乐", "轻快"],
            "scenes": ["早晨", "通勤"],
            "tempo": "中速",
            "vocal_gender": "女声",
            "vocal_style": "清亮",
            "topics": ["晨光"],
            "lyric_keywords": ["早安"],
            "energy": 72,
            "valence": 86,
        }


class FailingClassifier:
    def classify(self, context, config):
        raise AssertionError("直接上传接口不应调用元数据模型")


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.catalog = Catalog.load(
            custom_path=str(root / "custom.json"),
            runtime_audio_root=str(root / "audio"),
        )
        self.classifier = FakeClassifier()
        self.service = AdmissionService(
            self.catalog,
            root=root / "admissions",
            analyzer=fake_analysis,
            classifier=self.classifier,
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_two_stage_batch_review_validation_and_atomic_admission(self):
        batch = self.service.create_batch(
            [
                ("first.mp3", io.BytesIO(b"fake-audio-one")),
                ("second.wav", io.BytesIO(b"fake-audio-two")),
            ],
            initial_metadata=[
                {"lyrics": "早安，晨光", "generation_engine": "Suno"},
                {"lyrics": "早安，第二首", "generation_engine": "Suno"},
            ],
            use_ai=True,
            model_config={
                "endpoint": "https://model.example/v1/chat/completions",
                "model": "fake",
                "api_key": "secret-test-admission-key",
                "timeout": 10,
            },
        )
        batch = self.service.wait_until_reviewable(batch["batch_id"])
        self.assertEqual(batch["status"], "review_required")
        self.assertEqual(len(batch["tracks"]), 2)
        self.assertEqual(batch["tracks"][0]["candidate"]["language"], "普通话")
        self.assertEqual(batch["tracks"][0]["candidate"]["vocal_gender"], "女声")
        self.assertNotIn("stored_name", batch["tracks"][0])
        self.assertNotIn("secret-test-admission-key", json.dumps(batch, ensure_ascii=False))
        self.assertIsNone(self.catalog.get(batch["tracks"][0]["candidate"]["id"]))

        ids = []
        for index, track in enumerate(batch["tracks"], 1):
            song_id = "reviewed-upload-%03d" % index
            ids.append(song_id)
            self.service.update_track(
                batch["batch_id"],
                track["track_id"],
                {
                    "id": song_id,
                    "creator": "测试 AI 音乐项目",
                    "source_provider": "Suno",
                    "generation_engine": "Suno",
                },
            )
        validated = self.service.validate_batch(batch["batch_id"])
        self.assertEqual(validated["status"], "validated")
        self.assertTrue(all(track["validation"]["valid"] for track in validated["tracks"]))
        self.assertTrue(all(self.catalog.get(song_id) is None for song_id in ids))

        admitted = self.service.confirm_batch(
            batch["batch_id"],
            None,
            {
                "ai_original": True,
                "metadata_reviewed": True,
                "rights_confirmed": True,
                "usage_scope": "noncommercial",
            },
        )
        self.assertEqual(admitted["status"], "admitted")
        for song_id in ids:
            song = self.catalog.get(song_id)
            self.assertIsNotNone(song)
            self.assertTrue(self.catalog.audio_path_for(song).is_file())

    def test_confirmation_is_blocked_when_audio_analysis_failed(self):
        root = Path(self.temp.name)
        failing = AdmissionService(
            self.catalog,
            root=root / "failed-admissions",
            analyzer=lambda path: (_ for _ in ()).throw(RuntimeError("decode failed")),
        )
        metadata = {
            "id": "failed-analysis-001",
            "title": "失败分析",
            "type": "民谣",
            "creator": "测试项目",
            "generation_engine": "Suno",
            "language": "普通话",
            "genres": ["民谣"],
            "moods": ["温暖"],
            "scenes": ["通勤"],
            "tempo": "中速",
            "vocal_gender": "女声",
            "vocal_style": "自然",
            "duration_seconds": 180,
            "source_provider": "Suno",
        }
        batch = failing.create_batch(
            [("broken.mp3", io.BytesIO(b"not-audio"))],
            initial_metadata=[metadata],
            use_ai=False,
        )
        batch = failing.wait_until_reviewable(batch["batch_id"])
        with self.assertRaisesRegex(ValueError, "未通过音频可解码性"):
            failing.confirm_batch(
                batch["batch_id"],
                None,
                {
                    "ai_original": True,
                    "metadata_reviewed": True,
                    "rights_confirmed": True,
                    "usage_scope": "noncommercial",
                },
            )

    def test_schema_covers_every_recommendation_dimension_and_human_boundaries(self):
        schema = admission_schema()
        self.assertEqual(schema["limits"]["analysis_concurrency"], 1)
        self.assertEqual(schema["core_review_fields"], ["title", "type", "language", "vocal_gender"])
        self.assertIn("generation_engine", schema["optional_tag_fields"])
        self.assertIn("duration_seconds", schema["system_generated_fields"])
        for field in (
            "artists", "types", "languages", "genres", "moods", "scenes",
            "tempos", "vocal_genders", "vocal_styles", "eras", "regions",
            "topics", "lyric_keywords",
        ):
            self.assertIn(field, schema["function_dimensions"])
        self.assertIn("rights_confirmed", schema["human_confirmation_fields"])

    def test_minimal_upload_accepts_core_fields_and_normalizes_english_candidates(self):
        root = Path(self.temp.name)
        minimal = AdmissionService(
            self.catalog,
            root=root / "minimal-admissions",
            analyzer=lambda path: {"audio": {"duration_seconds": 146.2}},
        )
        batch = minimal.create_batch(
            [("The Light You Left Behind.mp3", io.BytesIO(b"fake-audio"))],
            initial_metadata=[{
                "title": "The Light You Left Behind",
                "type": "sad",
                "language": "English",
                "vocal_gender": "male",
            }],
            use_ai=False,
        )
        batch = minimal.wait_until_reviewable(batch["batch_id"])
        candidate = batch["tracks"][0]["candidate"]
        self.assertEqual(candidate["type"], "伤感")
        self.assertEqual(candidate["language"], "英语")
        self.assertEqual(candidate["vocal_gender"], "男声")
        self.assertEqual(candidate["genres"], [])
        self.assertEqual(candidate["generation_engine"], "")

        validated = minimal.validate_batch(batch["batch_id"])
        self.assertTrue(validated["tracks"][0]["validation"]["valid"])
        admitted = minimal.confirm_batch(
            batch["batch_id"],
            None,
            {
                "ai_original": True,
                "metadata_reviewed": True,
                "rights_confirmed": True,
                "usage_scope": "noncommercial",
            },
        )
        song = admitted["tracks"][0]["song"]
        self.assertEqual(song["generation_engine"], "未记录")
        self.assertEqual(song["source_provider"], "用户上传")
        self.assertEqual(song["artist"], "AI虚拟歌手")

    def test_direct_upload_uses_file_plus_metadata_without_model(self):
        root = Path(self.temp.name)
        direct = AdmissionService(
            self.catalog,
            root=root / "direct-admissions",
            classifier=FailingClassifier(),
            duration_probe=lambda path: 201.4,
            start_worker=False,
        )
        song = direct.admit_upload(
            "sad-english-song.mp3",
            io.BytesIO(b"ID3-direct-upload-test"),
            {
                "title": "The Light You Left Behind",
                "type": "sad",
                "language": "English",
                "vocal_gender": "male",
                "ai_original": True,
                "rights_confirmed": True,
            },
        )
        self.assertEqual(song.type, "伤感")
        self.assertEqual(song.language, "英语")
        self.assertEqual(song.vocal_gender, "男声")
        self.assertEqual(song.duration_seconds, 201)
        self.assertEqual(song.usage_scope, "noncommercial")
        self.assertTrue(self.catalog.audio_path_for(song).is_file())


if __name__ == "__main__":
    unittest.main()
