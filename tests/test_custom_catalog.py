import json
import os
import tempfile
import unittest

from music_agent.catalog import Catalog, CatalogConflictError
from music_agent.ingestion import ingest_local_song


def valid_payload():
    return {
        "id": "custom-unit-001",
        "title": "测试原创歌",
        "type": "民谣",
        "creator": "开发者项目",
        "generation_engine": "Suno",
        "language": "普通话",
        "genres": ["民谣"],
        "moods": ["温暖"],
        "scenes": ["通勤"],
        "tempo": "中慢速",
        "vocal_gender": "男声",
        "vocal_style": "自然男声",
        "duration_seconds": 200,
        "source_provider": "Suno",
        "audio_url": "https://cdn.example.com/audio/custom-unit-001.wav",
        "commercial_use_confirmed": True,
    }


class CustomCatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.custom_path = os.path.join(self.temp_dir.name, "custom_songs.json")

    def test_add_is_persistent_and_atomic_shape_is_valid(self):
        catalog = Catalog.load(custom_path=self.custom_path)
        song = catalog.add_custom_song(valid_payload())
        self.assertEqual(song.license_scope, "custom_confirmed")
        with open(self.custom_path, "r", encoding="utf-8") as file:
            stored = json.load(file)
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["type"], "民谣")
        self.assertEqual(stored[0]["vocal_gender"], "男声")
        self.assertNotIn("era", stored[0])
        self.assertEqual(Catalog.load(custom_path=self.custom_path).get(song.id).title, song.title)

    def test_duplicate_id_is_rejected(self):
        catalog = Catalog.load(custom_path=self.custom_path)
        catalog.add_custom_song(valid_payload())
        with self.assertRaises(CatalogConflictError):
            catalog.add_custom_song(valid_payload())

    def test_bad_audio_url_is_rejected(self):
        payload = valid_payload()
        payload["audio_url"] = "file:///tmp/song.wav"
        with self.assertRaisesRegex(ValueError, "http/https"):
            Catalog.load(custom_path=self.custom_path).add_custom_song(payload)

    def test_noncommercial_url_song_is_supported(self):
        payload = valid_payload()
        payload["id"] = "custom-noncommercial-001"
        payload["usage_scope"] = "noncommercial"
        payload["rights_confirmed"] = True
        payload["commercial_use_confirmed"] = False
        song = Catalog.load(custom_path=self.custom_path).add_custom_song(payload)
        self.assertEqual(song.license_scope, "noncommercial_user_confirmed")
        self.assertFalse(song.commercial_use_confirmed)

    def test_local_ingestion_copies_asset_and_updates_real_catalog(self):
        incoming = os.path.join(self.temp_dir.name, "incoming")
        assets = os.path.join(self.temp_dir.name, "assets")
        real_catalog = os.path.join(self.temp_dir.name, "real_songs.json")
        os.makedirs(incoming)
        with open(os.path.join(incoming, "本地歌.mp3"), "wb") as file:
            file.write(b"ID3-test-audio")
        metadata_path = os.path.join(self.temp_dir.name, "metadata.json")
        payload = valid_payload()
        payload.update(
            {
                "id": "local-ingest-001",
                "audio_file": "本地歌.mp3",
                "usage_scope": "noncommercial",
                "rights_confirmed": True,
                "commercial_use_confirmed": False,
            }
        )
        payload.pop("audio_url")
        with open(metadata_path, "w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False)
        song = ingest_local_song(
            metadata_path,
            incoming_audio_root=incoming,
            audio_root=assets,
            real_catalog_path=real_catalog,
            custom_catalog_path=self.custom_path,
        )
        self.assertEqual(song.local_audio_file, "local-ingest-001.mp3")
        self.assertTrue(os.path.isfile(os.path.join(assets, "local-ingest-001.mp3")))
        loaded = Catalog.load(custom_path=self.custom_path, real_path=real_catalog, audio_root=assets)
        self.assertEqual(loaded.get("local-ingest-001").usage_scope, "noncommercial")

    def test_generation_batch_contains_only_folk_and_happy_tracks(self):
        path = os.path.join(os.path.dirname(__file__), "..", "docs", "generation_batch_v1.json")
        with open(path, "r", encoding="utf-8") as file:
            batch = json.load(file)
        self.assertEqual(len(batch["tracks"]), 2)
        self.assertEqual([track["title"] for track in batch["tracks"]], ["风从旧车站来", "今天有风也有糖"])
        self.assertNotIn("电子舞曲", " ".join(track["category"] for track in batch["tracks"]))

    def test_search_defaults_to_playable_real_catalog(self):
        catalog = Catalog.load(custom_path=self.custom_path)
        default_items = catalog.search(limit=100)
        self.assertEqual(
            {song.title for song in default_items},
            {"风从旧车站来", "今天有风也有糖", "A Pocket Full of Morning"},
        )
        self.assertTrue(all(song.asset_status == "ready" for song in default_items))
        self.assertGreater(len(catalog.search(limit=100, include_demo=True)), len(default_items))
        self.assertEqual(catalog.categories()["song_count"], 3)
        self.assertGreater(catalog.categories()["total_song_count"], 3)


if __name__ == "__main__":
    unittest.main()
